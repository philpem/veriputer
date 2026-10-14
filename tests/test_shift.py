"""Selectable shifter values, exact bit-edge latency, and reset cancellation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestShiftBlock(unittest.TestCase):
    def test_fast_and_counted_interfaces(self):
        for accurate in (0, 1):
            with self.subTest(cycle_accurate=accurate), tempfile.TemporaryDirectory() as tmp:
                obj = Path(tmp)
                build = subprocess.run(['verilator', '--cc', '--exe', '--build',
                    '-j', '2', '-I'+str(ROOT/'rtl/t425'), '-Wall', '--top-module', 't425_shift',
                    f'-GSHIFT_ALGORITHM={1-accurate}', '--Mdir', str(obj),
                    str(ROOT/'rtl/t425/arithmetic/t425_shift.v'), str(ROOT/'tb/tb_t425_shift.cpp'),
                    '-CFLAGS', f'-std=c++17 -DSHIFT_ACCURATE={accurate}', '-o', 'check'],
                    capture_output=True, text=True)
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                run = subprocess.run([str(obj/'check')], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
