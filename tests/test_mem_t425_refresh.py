"""Periodic normal-cycle refresh model; no authentic reset/config/DMA claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class PeriodicMemoryRefresh(unittest.TestCase):
    def test_periodic_pin_timeline(self):
        build_root = ROOT / 'sim/build'
        build_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='mem_t425_refresh_',
                                         dir=build_root) as directory:
            result = subprocess.run([
                'verilator', '--binary', '--timing', '-j', '2',
                '--top-module', 'tb_mem_t425_refresh',
                '-I' + str(ROOT / 'rtl/t425'), '--Mdir', directory,
                str(ROOT / 'tb/tb_mem_t425_refresh.sv'),
                str(ROOT / 'rtl/t425/memory/mem_t425bus.v'),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / 'Vtb_mem_t425_refresh')],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('refresh interval/ownership/wait/rollover PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
