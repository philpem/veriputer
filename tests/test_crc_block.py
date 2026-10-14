"""CRC algorithm equivalence to an independent polynomial recurrence and timing."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestCrcBlock(unittest.TestCase):
    def test_serial_and_parallel_interfaces(self):
        for algorithm in (0, 1):
            with self.subTest(algorithm=algorithm), tempfile.TemporaryDirectory() as tmp:
                obj = Path(tmp)
                build = subprocess.run(['verilator', '--cc', '--exe', '--build',
                    '-j', '2', '-I'+str(ROOT/'rtl/t425'), '-Wall', '--top-module', 't425_crc',
                    f'-GCRC_ALGORITHM={algorithm}', '--Mdir', str(obj),
                    str(ROOT/'rtl/t425/arithmetic/t425_crc.v'), str(ROOT/'tb/tb_t425_crc.cpp'),
                    '-CFLAGS', f'-std=c++17 -DCRC_ALGORITHM_TEST={algorithm}',
                    '-o', 'check'], capture_output=True, text=True)
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                run = subprocess.run([str(obj/'check')], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
