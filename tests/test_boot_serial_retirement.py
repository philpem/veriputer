"""Boot peek producer stability at ACK retirement, for parallel and serial lanes.

References: local t425.pdf §§3.5/3.6 (count-load, peek, post-load retention)
and §7 (byte acknowledgement). Each peek word has four distinct bytes.
"""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestBootSerialRetirement(unittest.TestCase):
    def run_transport(self, serial, c=4, o=4):
        tag = f'boot_serial_retirement_s{serial}_c{c}o{o}'
        build = ROOT / 'sim' / 'build' / tag
        build.mkdir(parents=True, exist_ok=True)
        boot = Path(os.environ.get('T425_BOOT_RETIREMENT_RTL',
                                   ROOT / 'rtl/t425/links/link_boot.v'))
        result = subprocess.run([
            'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
            '--top-module', 'boot_serial_retirement_dut', '--Mdir', str(build),
            '-o', 'retirement_sim', f'-GSERIAL={serial}',
            f'-GCLKS_PER_BIT={c}', f'-GOVERSAMPLE={o}', str(boot),
            str(ROOT / 'rtl/t425/links/link_serial.v'),
            str(ROOT / 'tb/boot_serial_retirement_dut.v'),
            str(ROOT / 'tb/tb_boot_serial_retirement.cpp'),
            '-CFLAGS', '-O2 -std=c++17'], capture_output=True, text=True,
            cwd=ROOT, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([str(build / 'retirement_sim')],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('replies=8 boot_inputs=13 normal_inputs=1', result.stdout)

    def test_parallel_peek_retirement_and_final_byte_handover(self):
        self.run_transport(0)

    def test_serial_peek_retirement_and_final_byte_handover(self):
        for c, o in ((4, 4), (8, 1), (40, 8)):
            with self.subTest(c=c, o=o):
                self.run_transport(1, c, o)


if __name__ == '__main__':
    unittest.main()
