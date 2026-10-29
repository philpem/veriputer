"""Serial timing parameters reject unrepresentable arithmetic at elaboration."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from serial_link import LinkSerial
from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]
INVALID = ((3, 1), (5042, 1), (8192, 4), (4, 0), (4, 5), (6, 4), (-4, 1), (4, -1))


class TestSerialModelParameters(unittest.TestCase):
    def test_reject_invalid_geometry(self):
        for clocks, oversample in INVALID:
            with self.subTest(clocks=clocks, oversample=oversample):
                with self.assertRaises(ValueError):
                    LinkSerial(clocks, oversample)


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestSerialRtlParameters(unittest.TestCase):
    def test_reject_invalid_geometry(self):
        with tempfile.TemporaryDirectory(prefix='serial-parameters-') as directory:
            for clocks, oversample in INVALID:
                with self.subTest(clocks=clocks, oversample=oversample):
                    result = subprocess.run([
                        'verilator', '--lint-only', '-Wno-fatal',
                        '--top-module', 'link_serial',
                        f'-GCLKS_PER_BIT={clocks}', f'-GOVERSAMPLE={oversample}',
                        '--Mdir', str(Path(directory) / 'invalid'),
                        str(ROOT / 'rtl/t425/links/link_serial.v'),
                    ], capture_output=True, text=True, timeout=30)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('invalid_link_serial_timing', result.stderr)

    def test_supported_boundary_delivers_frame(self):
        with tempfile.TemporaryDirectory(prefix='serial-boundary-') as directory:
            for clocks, oversample in ((4, 4), (5040, 4), (5041, 1)):
                with self.subTest(clocks=clocks, oversample=oversample):
                    exe = build_model([
                        'verilator', '--binary', '--timing', '-j', '2',
                        '--top-module', 'tb_link_serial_parameters',
                        f'-GCLKS_PER_BIT={clocks}', f'-GOVERSAMPLE={oversample}',
                        '--Mdir', 'unused', str(ROOT / 'rtl/t425/links/link_serial.v'),
                        str(ROOT / 'tb/tb_link_serial_parameters.v'),
                    ], dependency_scope='explicit')
                    result = subprocess.run([str(exe)], cwd=directory, capture_output=True,
                                            text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('serial parameter boundary PASS', result.stdout)
