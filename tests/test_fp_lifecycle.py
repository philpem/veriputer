"""Public-port Analyse completion and reset cancellation of pending FP work."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import sources_for
from tpasm import assemble


ROOT = Path(__file__).resolve().parents[1]
BASE = 0x80000070


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestFpLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='fp_lifecycle_')
        cls.addClassCleanup(cls.build.cleanup)
        process = subprocess.run([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I'+str(ROOT/'rtl/t425'),
            '--top-module', 'tb_fp_lifecycle', '--Mdir', cls.build.name,
            str(ROOT/'tb/tb_fp_lifecycle.sv'), *map(str, sources_for('t425_top')),
        ], capture_output=True, text=True, timeout=120)
        if process.returncode:
            raise AssertionError(process.stdout+process.stderr)

    def check_lifecycle(self, precision, scenario):
        suffix = 'db' if precision == 64 else 'sn'
        width = precision//8
        source = ('ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
                  f'ldc 0x80000400\nfpldnl{suffix}\n'
                  f'ldc {0x80000400+width}\nfpldnl{suffix}\n'
                  'divide: fpdiv\nstop: stopp\n')
        code, labels = assemble(source)
        image = bytearray(4096)
        image[0x70:0x70+len(code)] = code
        one, three = ((0x3ff0000000000000, 0x4008000000000000) if precision == 64 else
                      (0x3f800000, 0x40400000))
        image[0x400:0x400+width] = one.to_bytes(width, 'little')
        image[0x400+width:0x400+2*width] = three.to_bytes(width, 'little')
        with tempfile.TemporaryDirectory(prefix='fp_lifecycle_image_') as directory:
            path = Path(directory)/'image.hex'
            path.write_text(''.join(f'{int.from_bytes(image[i:i+4], "little"):08x}\n'
                                    for i in range(0, len(image), 4)))
            process = subprocess.run([
                str(Path(self.build.name)/'Vtb_fp_lifecycle'), f'+image={path}',
                f'+precision={precision}', f'+scenario={scenario}',
                *[f'+{label}_pc={BASE+labels[label]:x}' for label in ('divide', 'stop')],
            ], capture_output=True, text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        self.assertIn(f'FP lifecycle PASS precision={precision} scenario={scenario}', process.stdout)

    def test_analyse_halt_preserves_pending_division_until_completion(self):
        for precision in (32, 64):
            with self.subTest(precision=precision):
                self.check_lifecycle(precision, 0)

    def test_reset_cancels_pending_division_retains_bank_and_allows_reinitialisation(self):
        for precision in (32, 64):
            with self.subTest(precision=precision):
                self.check_lifecycle(precision, 1)
