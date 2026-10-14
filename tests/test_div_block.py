"""Divider values, exact iteration edges, restart-on-start and reset."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestDivBlock(unittest.TestCase):
    def test_values_native_edges_restart_and_reset(self):
        for algorithm in (0, 1, 2):
            with self.subTest(algorithm=algorithm), tempfile.TemporaryDirectory(prefix='t425-div-') as tmp:
                command = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wall',
                           '--top-module', 't425_div', '-I' + str(ROOT / 'rtl/t425'), '--Mdir', tmp,
                           f'-GDIV_ALGORITHM={algorithm}',
                           str(ROOT / 'rtl/t425/arithmetic/t425_div.v'), str(ROOT / 'tb/tb_t425_div.cpp'),
                           '-CFLAGS', f'-std=c++17 -DDIV_ALGORITHM_TEST={algorithm}', '-o', 'check']
                build = subprocess.run(command, capture_output=True, text=True, timeout=120)
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                run = subprocess.run([str(Path(tmp) / 'check')], capture_output=True, text=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                print(run.stdout.strip())
if __name__ == '__main__':
    unittest.main()
