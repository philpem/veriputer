"""Multiplier values, native completion edges, busy isolation and reset."""
from pathlib import Path
from scripts.verilator_cache import build_model
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestMulBlock(unittest.TestCase):

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'), 'Icarus required')
    def test_four_state_reset_and_restart(self):
        with tempfile.TemporaryDirectory(prefix='mul-reset-') as tmp:
            executable = Path(tmp) / 'reset.vvp'
            subprocess.run(['iverilog', '-g2005-sv', '-s', 'tb_t425_mul_reset',
                            '-I' + str(ROOT / 'rtl/t425'), '-o', str(executable),
                            str(ROOT / 'rtl/t425/arithmetic/t425_mul.v'),
                            str(ROOT / 'tb/tb_t425_mul_reset.v')], check=True,
                           capture_output=True, text=True)
            result = subprocess.run(['vvp', str(executable)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_values_native_edges_busy_and_reset(self):
        for algorithm in (0, 1, 2):
            with self.subTest(algorithm=algorithm):
                self.check_algorithm(algorithm)

    def check_algorithm(self, algorithm):
        with tempfile.TemporaryDirectory(prefix='t425-mul-proposal-') as tmp:
            command = [
                'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wall',
                '--top-module', 't425_mul', '--Mdir', tmp,
                '-I' + str(ROOT / 'rtl/t425'),
                f'-GMUL_ALGORITHM={algorithm}',
                str(ROOT / 'rtl/t425/arithmetic/t425_mul.v'),
                str(ROOT / 'tb/tb_t425_mul.cpp'),
                '-CFLAGS', f'-std=c++17 -DMUL_ALGORITHM={algorithm}', '-o', 'check',
            ]
            executable = build_model(command)
            run = subprocess.run([str(executable)], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            print(run.stdout.strip())
if __name__ == '__main__':
    unittest.main()
