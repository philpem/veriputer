#!/usr/bin/env python3
"""Build a complete simulation ROM whose startup uses ordinary CPU instructions.

The reset vector jumps backwards to a trampoline; the trampoline jumps to the
ROM base. Startup establishes a workspace and empty timer queues before falling
through to the caller's program. No CPU or RAM preload interface is required.
"""

import argparse
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path

from tpasm import assemble, parse_lines
from tp_isa import F, encode_rel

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
