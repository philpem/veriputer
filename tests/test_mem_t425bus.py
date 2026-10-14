"""Standalone Tm pin sequencer; does not qualify reset/config/refresh/DMA."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestMemT425Bus(unittest.TestCase):
    def test_pin_timeline(self):
        with tempfile.TemporaryDirectory(prefix="mem_t425bus_") as directory:
            cmd = ['verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
                   '--top-module', 'tb_mem_t425bus', '--Mdir', directory,
                   '-I' + str(ROOT / 'rtl/t425'),
                   str(ROOT / 'rtl/t425/memory/mem_t425bus.v'),
                   str(ROOT / 'tb/tb_mem_t425bus.sv')]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(pathlib.Path(directory) / 'Vtb_mem_t425bus')],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('all checks passed', result.stdout)

    def test_invalid_timing_rejected(self):
        for field, value in [('T1_TM', 0), ('T6_TM', 5), ('S1_TM', -1),
                             ('S1_TM', 32), ('S2_DELAY_TM', -1),
                             ('S3_DELAY_TM', 32), ('S4_DELAY_TM', 32),
                             ('EARLY_WRITE', 2)]:
            with self.subTest(field=field, value=value):
                result = subprocess.run(
                    ['verilator', '--lint-only', '--top-module', 'mem_t425bus',
                     '-I' + str(ROOT / 'rtl/t425'),
                     f'-G{field}={value}', str(ROOT / 'rtl/t425/memory/mem_t425bus.v')],
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('invalid_t425_bus_timing_configuration',
                              result.stdout + result.stderr)
