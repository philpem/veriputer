"""ROM image layout and execution through the golden CPU's real reset entry."""

from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from cpu_boot import (ROM_BASE, ROM_SIZE, ROM_ENTRY, RESET_TRAMPOLINE,
                      build_rom_image, build_rom_program, rom_payload_entry, main)
from golden import Machine
from tpasm import AsmError


class TestCpuBootImage(unittest.TestCase):
    def boot(self, program):
        machine = Machine(bootfromrom=True)
        machine.mem.load(ROM_BASE, program.image)
        # Poison the heads: success must come from executing startup stores.
        machine.mem.w32(0x80000024, 0xDEADBEEF)
        machine.mem.w32(0x80000028, 0xCAFEBABE)
        machine.reset()
        for _ in range(64):
            if machine.Iptr == program.entry_pc:
                return machine
            machine.step()
        self.fail('startup did not reach payload')

    def test_vector_and_startup_execute(self):
        program = build_rom_program('body: ldc 42\nstl 0\nspin: j spin',
                                    workspace=0x80000F00)
        self.assertEqual(len(program.image), ROM_SIZE)
        self.assertEqual(program.image[-2:], b'\x6f\x00')
        # Decode the reset instruction independently of the assembler.
        operand = 0
        for byte in program.image[-2:]:
            fn, nibble = byte >> 4, byte & 15
            operand |= nibble
            if fn == 6:
                operand = (~operand << 4) & 0xFFFFFFFF
            else:
                self.assertEqual(fn, 0)
        self.assertEqual((ROM_ENTRY + 2 + operand) & 0xFFFFFFFF,
                         RESET_TRAMPOLINE)
        machine = self.boot(program)
        self.assertEqual((machine.A, machine.B, machine.C), (0, 0, 0))
        self.assertEqual(machine.Wptr, 0x80000F00)
        self.assertEqual(machine.Priority, 1)
        self.assertEqual(machine.mem.r32(0x80000024), 0x80000000)
        self.assertEqual(machine.mem.r32(0x80000028), 0x80000000)
        self.assertEqual(program.labels['body'], program.entry_pc)
        machine.step()
        machine.step()
        self.assertEqual(machine.mem.r32(program.workspace), 42)

    def test_raw_layout_matches_source_and_fill_is_deterministic(self):
        program = build_rom_program('ldc 7')
        self.assertEqual(program.entry_pc, rom_payload_entry())
        self.assertEqual(build_rom_image(program.payload),
                         type(program)(program.image, program.entry_pc,
                                       program.startup_pc, program.payload,
                                       program.workspace))
        start = program.entry_pc - ROM_BASE + len(program.payload)
        self.assertEqual(program.image[start:RESET_TRAMPOLINE - ROM_BASE],
                         bytes(RESET_TRAMPOLINE - ROM_BASE - start))

    def test_reject_invalid_layout(self):
        with self.assertRaisesRegex(ValueError, '.org'):
            build_rom_program('.org 0x80000070\nhere: j here')
        for workspace in (0, 0x80000070, 0x80000FFF, 0x80001004):
            with self.subTest(workspace=workspace), self.assertRaises(ValueError):
                build_rom_program('ldc 0', workspace)
        for payload in (b'', bytes(ROM_SIZE)):
            with self.subTest(length=len(payload)), self.assertRaises(ValueError):
                build_rom_image(payload)
        capacity = RESET_TRAMPOLINE - rom_payload_entry()
        self.assertEqual(len(build_rom_image(bytes(capacity)).image), ROM_SIZE)
        with self.assertRaises(ValueError):
            build_rom_image(bytes(capacity + 1))

    def test_cli_metadata_and_invalid_source_preserves_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, binary, metadata = (root / name for name in
                                        ('program.asm', 'rom.bin', 'rom.json'))
            source.write_text('entry: ldc 1')
            main(['--source', str(source), '--out', str(binary),
                  '--metadata', str(metadata)])
            self.assertEqual(len(binary.read_bytes()), ROM_SIZE)
            info = json.loads(metadata.read_text())
            self.assertEqual(info['entry_pc'], info['labels']['entry'])
            self.assertEqual(info['reset_pc'], ROM_ENTRY)
            before = binary.read_bytes()
            source.write_text('undefined_instruction')
            with self.assertRaises(AsmError):
                main(['--source', str(source), '--out', str(binary)])
            self.assertEqual(binary.read_bytes(), before)


class TestRomRunnerCli(unittest.TestCase):
    def test_typed_cache_miss_crosses_cli_boundary(self):
        from scripts import run_rom
        root = Path(__file__).resolve().parents[1]
        missing = run_rom.verilator_cache.CacheMiss('a' * 64, root)
        output = io.StringIO()
        with mock.patch.object(run_rom, 'main', side_effect=missing) as main_call:
            with redirect_stderr(output):
                self.assertEqual(run_rom.cli(['--source', 'unused']), 75)
        main_call.assert_called_once_with(['--source', 'unused'])
        self.assertEqual(output.getvalue(), run_rom.CACHE_MISS_PREFIX +
                         json.dumps({'key': 'a' * 64, 'root': str(root)}) + '\n')

    def test_other_results_and_errors_are_preserved(self):
        from scripts import run_rom
        with mock.patch.object(run_rom, 'main', return_value=3):
            self.assertEqual(run_rom.cli(), 3)
        error = RuntimeError('semantic failure')
        with mock.patch.object(run_rom, 'main', side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                run_rom.cli()
        self.assertIs(raised.exception, error)

    def test_default_latency_uses_the_shared_default_build(self):
        from scripts import run_rom
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / 'program.asm'
            source.write_text('ldc 0')
            for latency in (2, 7):
                with self.subTest(latency=latency):
                    with mock.patch.object(run_rom, 'build', side_effect=RuntimeError('stop')) as build:
                        with self.assertRaisesRegex(RuntimeError, 'stop'):
                            run_rom.main(['--source', str(source), '--workdir', str(directory),
                                          '--read-latency', str(latency)])
                    if latency == 2:
                        build.assert_called_once_with('rom_boot')
                    else:
                        build.assert_called_once_with('rom_boot', genvars=['-GREAD_LATENCY=7'],
                                                      tag='_latency7')
