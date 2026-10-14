"""Normalizer semantics, word shortcut, serial steps, busy and reset contract."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]
@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestNormBlock(unittest.TestCase):
    def test_algorithms(self):
        for algorithm in (0, 1):
            with self.subTest(algorithm=algorithm), tempfile.TemporaryDirectory() as tmp:
                obj = Path(tmp)
                build = subprocess.run(['verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-I'+str(ROOT/'rtl/t425'), '-Wall', '--top-module', 't425_norm',
                    f'-GNORM_ALGORITHM={algorithm}', '--Mdir', str(obj),
                    str(ROOT/'rtl/t425/arithmetic/t425_norm.v'), str(ROOT/'tb/tb_t425_norm.cpp'),
                    '-CFLAGS', f'-std=c++17 -DNORM_SERIAL={1-algorithm}', '-o', 'check'],
                    capture_output=True, text=True)
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                run = subprocess.run([str(obj/'check')], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
