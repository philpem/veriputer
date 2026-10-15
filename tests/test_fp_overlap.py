"""Public-port CPU progress during finite FP division, independent of golden."""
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
class TestFpOverlap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='fp_overlap_')
        cls.addClassCleanup(cls.build.cleanup)
        process = subprocess.run([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I'+str(ROOT/'rtl/t425'),
            '--top-module', 'tb_fp_overlap', '--Mdir', cls.build.name,
            str(ROOT/'tb/tb_fp_overlap.sv'), *map(str, sources_for('t425_top')),
        ], capture_output=True, text=True, timeout=120)
        if process.returncode:
            raise AssertionError(process.stdout+process.stderr)

    def check_overlap(self, precision):
        suffix = 'db' if precision == 64 else 'sn'
        width = precision//8
        source = ('ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
                  f'ldc 0x80000400\nfpldnl{suffix}\n'
                  f'ldc {0x80000400+width}\nfpldnl{suffix}\n'
                  'divide: fpdiv\nldc 40\nadc 2\nldc 0x80000640\n'
                  'marker: stnl 0\nldc 0x80000640\nreadback: ldnl 0\n'
                  f'ldc 0x80000600\nfp_store: fpstnl{suffix}\n'
                  'test_fp: fptesterr\ntest_cpu: testerr\nstopp\n')
        code, labels = assemble(source)
        image = bytearray(4096)
        image[0x70:0x70+len(code)] = code
        one, three = ((0x3ff0000000000000, 0x4008000000000000) if precision == 64 else
                      (0x3f800000, 0x40400000))
        image[0x400:0x400+width] = one.to_bytes(width, 'little')
        image[0x400+width:0x400+2*width] = three.to_bytes(width, 'little')
        with tempfile.TemporaryDirectory(prefix='fp_overlap_image_') as directory:
            path = Path(directory)/'image.hex'
            path.write_text(''.join(f'{int.from_bytes(image[i:i+4], "little"):08x}\n'
                                    for i in range(0, len(image), 4)))
            process = subprocess.run([
                str(Path(self.build.name)/'Vtb_fp_overlap'), f'+image={path}',
                f'+precision={precision}',
                *[f'+{label}_pc={BASE+labels[label]:x}' for label in
                  ('divide', 'marker', 'readback', 'fp_store', 'test_fp', 'test_cpu')],
            ], capture_output=True, text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        self.assertIn(f'FP overlap PASS precision={precision}', process.stdout)

    def test_single_division_overlaps_integer_store_and_interlocks_fp_store(self):
        self.check_overlap(32)

    def test_double_division_overlaps_integer_store_and_interlocks_fp_store(self):
        self.check_overlap(64)
