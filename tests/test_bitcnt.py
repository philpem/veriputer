"""Serial bit consumption, balanced-tree result, busy rejection and cancellation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestBitcntBlock(unittest.TestCase):
    def test_algorithms(self):
        for algorithm in (0, 1):
            with self.subTest(algorithm=algorithm), tempfile.TemporaryDirectory() as tmp:
                cmd = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wall',
                       '-I'+str(ROOT/'rtl/t425'), '--top-module', 't425_bitcnt',
                       f'-GBITCNT_ALGORITHM={algorithm}', '--Mdir', tmp, '-o', 'check',
                       '-CFLAGS', f'-std=c++17 -DBITCNT_ALGORITHM={algorithm}',
                       str(ROOT/'rtl/t425/arithmetic/t425_bitcnt.v'), str(ROOT/'tb/tb_t425_bitcnt.cpp')]
                r = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
                r = subprocess.run([str(Path(tmp)/'check')], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
