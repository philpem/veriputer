#!/usr/bin/env python3
"""Build ROM and parallel-link images with instruction-driven CPU startup.

The reset vector jumps backwards to a trampoline; the trampoline jumps to the
ROM base. Startup establishes a workspace and empty timer queues before falling
through to the caller's program. Link images use a count-loaded primary and a
second-stage loader to receive a payload into internal RAM. Neither path needs
a CPU or RAM preload interface.
"""

import argparse
from dataclasses import dataclass, field, replace
import hashlib
import json
from pathlib import Path

from tpasm import assemble, parse_lines
from tp_isa import F, encode_rel, decode_next

ROM_BASE = 0x7FFF0000
ROM_SIZE = 65536
ROM_ENTRY = 0x7FFFFFFE
RESET_TRAMPOLINE = 0x7FFFFF00
MEM_START = 0x80000070
DEFAULT_WORKSPACE = 0x80001000


@dataclass(frozen=True)
class RomProgram:
    image: bytes
    entry_pc: int
    startup_pc: int
    payload: bytes
    workspace: int
    labels: dict = field(default_factory=dict)


def _startup(workspace):
    # Leave room below Wptr for the scheduler's saved process context. Wptr
    # may point one byte beyond RAM: normal workspace allocation grows down.
    if (not isinstance(workspace, int) or workspace & 3 or
            not MEM_START + 32 <= workspace <= DEFAULT_WORKSPACE):
        raise ValueError('workspace must be word aligned within internal RAM, '
                         'with 32 bytes above MemStart')
    code, _ = assemble(f'''
        ldc {workspace}
        gajw
        ldc 0x80000000
        ldc 0x80000024
        stnl 0
        ldc 0x80000000
        ldc 0x80000028
        stnl 0
        ldc 0
        ldc 0
        ldc 0
    ''', org=ROM_BASE)
    return code


def rom_payload_entry(workspace=DEFAULT_WORKSPACE):
    """Return the assembly origin for a raw payload with this startup."""
    return ROM_BASE + len(_startup(workspace))


def build_rom_image(payload, workspace=DEFAULT_WORKSPACE):
    """Place raw code assembled at :func:`rom_payload_entry` in a 64 KiB ROM."""
    startup = _startup(workspace)
    payload = bytes(payload)
    entry = ROM_BASE + len(startup)
    if not payload:
        raise ValueError('ROM payload must not be empty')
    if entry + len(payload) > RESET_TRAMPOLINE:
        raise ValueError('ROM payload overlaps reset trampoline')
    image = bytearray(ROM_SIZE)  # Deterministic fill, including unused ROM.
    image[:len(startup)] = startup
    image[len(startup):len(startup) + len(payload)] = payload
    trampoline = encode_rel(F['j'], RESET_TRAMPOLINE, ROM_BASE)
    offset = RESET_TRAMPOLINE - ROM_BASE
    image[offset:offset + len(trampoline)] = trampoline
    # nfix 15; j 0 encodes -256 and lands at RESET_TRAMPOLINE after
    # fetching the final byte at 0x7fffffff.
    image[-2:] = bytes((0x6F, 0x00))
    return RomProgram(bytes(image), entry, ROM_BASE, payload, workspace)


def build_rom_program(source, workspace=DEFAULT_WORKSPACE):
    """Assemble source at its actual ROM address and build the complete image."""
    if any(kind == 'directive' and mnemonic == 'org'
           for _, kind, mnemonic, _, _ in parse_lines(source)):
        raise ValueError('.org is unavailable in a contiguous ROM payload')
    entry = rom_payload_entry(workspace)
    payload, labels = assemble(source, org=entry)
    program = build_rom_image(payload, workspace)
    return RomProgram(program.image, entry, ROM_BASE, payload, workspace, labels)



LINK_LOADER_PC = 0x80000F00
LINK_WORKSPACE = 0x80000FE0
LINK_PAYLOAD_MAX = LINK_LOADER_PC - MEM_START


@dataclass(frozen=True)
class LinkProgram:
    stream: bytes
    primary: bytes
    loader: bytes
    payload: bytes
    entry_pc: int
    workspace: int
    loader_pc: int = LINK_LOADER_PC
    entry_visits: int = 2
    labels: dict = field(default_factory=dict)


def _signed_address(address):
    return address - (1 << 32)


def build_link_image(payload, workspace=DEFAULT_WORKSPACE, *, software_setup=""):
    """Build a count-load bootstrap followed by a loader and RAM payload.

    The running primary receives the second stage at 0x80000f00. That stage
    receives the final payload over the original boot channel, replacing the
    primary at MemStart. The top 256 bytes are reserved during bootstrap for
    stage two, saved process context and its temporary workspace.
    """
    if any(kind == "directive" and mnemonic == "org"
           for _, kind, mnemonic, _, _ in parse_lines(software_setup)):
        raise ValueError(".org is unavailable in link software setup")
    payload = bytes(payload)
    if not 1 <= len(payload) <= LINK_PAYLOAD_MAX:
        raise ValueError(f'link payload must contain 1..{LINK_PAYLOAD_MAX} bytes')
    minimum_workspace = ((MEM_START + len(payload) + 3) & ~3) + 32
    if (not isinstance(workspace, int) or workspace & 3 or
            not minimum_workspace <= workspace <= DEFAULT_WORKSPACE):
        raise ValueError('workspace must be word aligned, at least 32 bytes '
                         'above the payload and at or below 0x80001000')
    loader_pc = _signed_address(LINK_LOADER_PC)
    loader, _ = assemble(f"""
        ldc {MEM_START}
        ldl 0
        ldc {len(payload)}
        in
        {software_setup}
        ldc {workspace}
        gajw
        ldc 0
        ldc 0
        ldc 0
    """, org=loader_pc)
    loader += encode_rel(F['j'], loader_pc + len(loader), _signed_address(MEM_START))
    if len(loader) > 192:
        raise ValueError('second-stage loader exceeds reserved RAM')
    primary, _ = assemble(f"""
        stl 0
        stl 0
        stl 0
        ldl 0
        ldc {LINK_WORKSPACE}
        stnl 0
        ldc {LINK_WORKSPACE}
        gajw
        ldc 0x80000000
        ldc 0x80000024
        stnl 0
        ldc 0x80000000
        ldc 0x80000028
        stnl 0
        ldc {LINK_LOADER_PC}
        ldl 0
        ldc {len(loader)}
        in
        ldc {LINK_LOADER_PC}
        gcall
    """, org=_signed_address(MEM_START))
    if not 2 <= len(primary) <= 255:
        raise ValueError('primary bootstrap exceeds count-load limit')
    stream = bytes((len(primary),)) + primary + loader + payload
    return LinkProgram(stream, primary, loader, payload, MEM_START, workspace)


def build_analyse_link_image(payload, workspace=DEFAULT_WORKSPACE, *, relocatable=False):
    """Count-load straight-line setup and a small relocatable Analyse body.

    Analyse is held through real Reset. Setup contains no descheduling opcode,
    so the first descheduling point remains the body's intended halt boundary.
    """
    if not relocatable:
        raise ValueError('cold Analyse payload requires explicit relocatable=True acknowledgement')
    payload = bytes(payload)
    if not payload:
        raise ValueError('Analyse payload must not be empty')
    setup = _startup(workspace)
    primary = setup + payload
    if not 2 <= len(primary) <= 255:
        raise ValueError('cold Analyse setup/body must fit one count-load')
    return LinkProgram(bytes((len(primary),)) + primary, primary, b'', payload,
                       MEM_START + len(setup), workspace, loader_pc=MEM_START,
                       entry_visits=1)


def build_link_image_at_entry(payload, entry_pc=MEM_START, workspace=DEFAULT_WORKSPACE):
    """Preserve raw bytes at MemStart or the debugger's MemStart+16 entry."""
    if entry_pc not in (MEM_START, MEM_START + 16):
        raise ValueError('link entry must be MemStart or MemStart+16')
    if entry_pc == MEM_START:
        return build_link_image(payload, workspace)
    payload = bytes(payload)
    if not payload:
        raise ValueError('link payload must not be empty')
    vector = encode_rel(F['j'], _signed_address(MEM_START), _signed_address(entry_pc))
    prefix = vector + bytes(entry_pc - MEM_START - len(vector))
    program = build_link_image(prefix + payload, workspace)
    return replace(program, entry_pc=entry_pc, entry_visits=1)


def link_loader_exit_pc(program):
    """Return the authoritative final loader jump's first-prefix address."""
    if not program.loader:
        raise ValueError("cold count-load has no second-stage loader exit")
    offset = 0
    while offset < len(program.loader):
        start = offset
        offset, fn, operand = decode_next(program.loader, offset)
    if fn != F['j'] or (program.loader_pc + offset + operand) & 0xffffffff != MEM_START:
        raise ValueError('link loader must end with a jump to MemStart')
    return program.loader_pc + start


def build_link_program(source, workspace=DEFAULT_WORKSPACE):
    """Assemble a contiguous program for internal fast RAM and link-boot it."""
    if any(kind == 'directive' and mnemonic == 'org'
           for _, kind, mnemonic, _, _ in parse_lines(source)):
        raise ValueError('.org is unavailable in a contiguous link payload')
    # tpasm computes relative branch differences using Python integers. Use
    # signed origins consistently for addresses in the high half of memory.
    payload, labels = assemble(source, org=_signed_address(MEM_START))
    program = build_link_image(payload, workspace)
    return LinkProgram(program.stream, program.primary, program.loader,
                       program.payload, program.entry_pc, program.workspace,
                       labels={name: address & 0xFFFFFFFF
                               for name, address in labels.items()})

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--metadata', type=Path)
    parser.add_argument('--workspace', type=lambda s: int(s, 0),
                        default=DEFAULT_WORKSPACE)
    args = parser.parse_args(argv)
    # Assemble and validate everything before touching an output file.
    program = build_rom_program(args.source.read_text(), args.workspace)
    metadata = dict(rom_base=ROM_BASE, rom_size=ROM_SIZE, reset_pc=ROM_ENTRY,
                    startup_pc=program.startup_pc, entry_pc=program.entry_pc,
                    workspace=program.workspace, labels=program.labels,
                    sha256=hashlib.sha256(program.image).hexdigest())
    args.out.write_bytes(program.image)
    if args.metadata is not None:
        args.metadata.write_text(json.dumps(metadata, indent=2) + '\n')


if __name__ == '__main__':
    main()
