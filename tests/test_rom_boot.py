"""Programs enter through ROM and initialise CPU state using instructions."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from cpu_boot import build_rom_program
from scripts.run_rom import golden_trace
from scripts.run_sim import build, diff_traces, project
from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestRomBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = build('rom_boot')

    def run_program(self, source, *, workspace=0x80001000, steps=100,
                    max_cycles=100000, executable=None):
        program = build_rom_program(source, workspace)
        with tempfile.TemporaryDirectory(prefix='rom_boot_') as directory:
            directory = Path(directory)
            image, trace, memory = (directory / name for name in
                                    ('rom.bin', 'rtl.jsonl', 'mem.json'))
            image.write_bytes(program.image)
            result = subprocess.run([
                str(executable or self.executable), '--rom', str(image),
                '--trace-out', str(trace), '--mem-out', str(memory),
                '--test-entry', hex(program.entry_pc), '--steps', str(steps),
                '--max-cycles', str(max_cycles)], cwd=directory,
                capture_output=True, text=True)
            records = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
            contents = json.loads(memory.read_text()) if memory.exists() else {}
        return program, result, records, contents

    def test_startup_and_program_match_golden(self):
        program, result, records, memory = self.run_program('''
            ldc 42
            stl -8
            ldl -8
            adc 1
            stl -9
            stopp
        ''')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(diff_traces(project(records), golden_trace(program, 100)), [])
        self.assertEqual(records[0]['pc'], 0x7FFFFFFE)
        self.assertEqual(records[0]['Wptr'], 0x80000070)
        body = next(i for i, record in enumerate(records) if record['pc'] == program.entry_pc)
        self.assertGreater(body, 0)
        self.assertEqual((records[body-1]['A'], records[body-1]['B'], records[body-1]['C']), (0, 0, 0))
        self.assertEqual(memory['80000024'], 0x80000000)
        self.assertEqual(memory['80000028'], 0x80000000)
        self.assertEqual(memory['80000fe0'], 42)
        self.assertEqual(memory['80000fdc'], 43)
        # The first writes really come from startup stores, starting with
        # the register bank's elaboration-time zeros, not loader injections.
        writes = [write for record in records[:body] for write in record['writes']]
        self.assertEqual(writes, [[0x80000024, 0, 0x80000000],
                                  [0x80000028, 0, 0x80000000]])

    def test_workspace_and_byte_write_mirror(self):
        program, result, records, memory = self.run_program('''
            ldc 0x12345678
            stl 0
            ldc 0xaa
            ldc 0x80000f01
            sb
            ldl 0
            stopp
        ''', workspace=0x80000F00)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(diff_traces(project(records), golden_trace(program, 100)), [])
        self.assertEqual(memory['80000f00'], 0x1234AA78)

    def test_rom_wait_states_preserve_full_trace(self):
        slower = build('rom_boot', genvars=['-GREAD_LATENCY=7'], tag='_latency7')
        source = 'ldc 7\nstl -1\nldl -1\nstopp'
        _, first, records, _ = self.run_program(source)
        program, second, delayed, _ = self.run_program(source, executable=slower)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(records, delayed)
        self.assertEqual(diff_traces(project(delayed), golden_trace(program, 100)), [])
        self.assertGreater(int(second.stdout.split('cycles=')[1]),
                           int(first.stdout.split('cycles=')[1]))

    def test_rom_write_and_unmapped_read_fail_explicitly(self):
        for source, message in (
                ('ldc 42\nldc 0x7fff0100\nstnl 0', 'sim_rom CPU write'),
                ('ldc 0x70000000\nldnl 0', 'sim_rom address outside ROM window')):
            with self.subTest(message=message):
                _, result, _, _ = self.run_program(source)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stdout + result.stderr)

    def test_startup_timeout_is_not_a_pass(self):
        _, result, _, _ = self.run_program('ldc 1', max_cycles=1)
        self.assertEqual(result.returncode, 3)
        self.assertIn('ROM execution timeout', result.stderr)

    def test_truncated_image_is_rejected_before_execution(self):
        with tempfile.TemporaryDirectory(prefix='rom_truncated_') as directory:
            directory = Path(directory)
            image, trace = directory / 'rom.bin', directory / 'trace.jsonl'
            image.write_bytes(b'\x6f\x00')
            result = subprocess.run([
                str(self.executable), '--rom', str(image), '--trace-out', str(trace),
                '--test-entry', '0x7fff002f'], cwd=directory,
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('exactly 65536 bytes', result.stderr)
            self.assertFalse(trace.exists())

    def test_documented_runner(self):
        with tempfile.TemporaryDirectory(prefix='rom_runner_') as directory:
            directory = Path(directory)
            source = directory / 'program.asm'
            source.write_text('ldc 42\nstl -1\nstopp\n')
            result = subprocess.run([
                sys.executable, str(ROOT / 'scripts/run_rom.py'), '--source', str(source),
                '--workdir', str(directory / 'run'), '--steps', '20', '--golden'],
                cwd=directory, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: ROM boot and full startup/program trace', result.stdout)


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestSimRom(unittest.TestCase):
    def test_reset_retention_and_handshake(self):
        for latency in (1, 5):
            with self.subTest(latency=latency):
                executable = build_model([
                    'verilator', '--binary', '--timing', '-Wno-fatal',
                    '--top-module', 'tb_sim_rom',
                    f'-GREAD_LATENCY={latency}', '--Mdir', 'unused',
                    str(ROOT / 'tb/sim_rom.v'), str(ROOT / 'tb/tb_sim_rom.sv')],
                    dependency_scope='explicit')
                with tempfile.TemporaryDirectory(prefix='sim_rom_') as directory:
                    result = subprocess.run([str(executable)], cwd=directory,
                                            text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('PASS', result.stdout)
