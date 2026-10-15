"""ACWG Figure 7.3: a blocked second FP issue survives priority activation."""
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
class TestFpInterrupt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='fp_interrupt_')
        cls.addClassCleanup(cls.build.cleanup)
        process = subprocess.run([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I'+str(ROOT/'rtl/t425'),
            '--top-module', 'tb_fp_interrupt', '--Mdir', cls.build.name,
            str(ROOT/'tb/tb_fp_interrupt.sv'), *map(str, sources_for('t425_top')),
        ], capture_output=True, text=True, timeout=120)
        if process.returncode:
            raise AssertionError(process.stdout+process.stderr)

    def check_interrupt(self, precision):
        suffix = 'db' if precision == 64 else 'sn'
        other = 'sn' if precision == 64 else 'db'
        width = precision//8
        # High first parks at Event. Low then starts adjacent divisions:
        # 1/3, followed by 2/(rounded 1/3), whose nearest result is 6.
        # The pin request lands while the CPU waits to issue division two.
        source = (f'ldc high_park+{BASE}\nldc 0x80000bfc\nstnl 0\n'
                  'ldc 0x80000c00\nrunp\n'
                  'ldc 0x9c\nfpentry\n' + (f'fpldzero{suffix}\n')*3 +
                  f'ldc 0x80000400\nfpldnl{suffix}\n'
                  f'ldc {0x80000400+width}\nfpldnl{suffix}\n'
                  f'ldc {0x80000400+2*width}\nfpldnl{suffix}\n'
                  'ldc 0x23\nfpentry\n'
                  'first: fpdiv\nsecond: fpdiv\n'
                  f'ldc 0x80000600\nstore: fpstnl{suffix}\n'
                  'test: fptesterr\nstopp\n'
                  'high_park: ldc 0x80000900\nldc 0x80000020\nldc 1\nin\n'
                  'high: ' + (f'fpldzero{other}\n')*3 +
                  'ldc 0x9c\nfpentry\nldc 5\nfpentry\nstopp\n')
        code, labels = assemble(source)
        self.assertLess(0x70+len(code), 0x400)
        image = bytearray(8192)
        image[0x70:0x70+len(code)] = code
        values = ((0x4000000000000000, 0x3ff0000000000000, 0x4008000000000000)
                  if precision == 64 else (0x40000000, 0x3f800000, 0x40400000))
        for index, bits in enumerate(values):
            image[0x400+index*width:0x400+(index+1)*width] = bits.to_bytes(width, 'little')
        with tempfile.TemporaryDirectory(prefix='fp_interrupt_image_') as directory:
            path = Path(directory)/'image.hex'
            path.write_text(''.join(f'{int.from_bytes(image[i:i+4], "little"):08x}\n'
                                    for i in range(0, len(image), 4)))
            process = subprocess.run([
                str(Path(self.build.name)/'Vtb_fp_interrupt'), f'+image={path}',
                f'+precision={precision}',
                *[f'+{label}_pc={BASE+labels[label]:x}' for label in
                  ('first', 'second', 'high', 'store', 'test')],
            ], capture_output=True, text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        self.assertIn(f'FP interrupt PASS precision={precision}', process.stdout)

    def test_event_during_blocked_second_division_preserves_both_jobs_and_low_bank(self):
        for precision in (32, 64):
            with self.subTest(precision=precision):
                self.check_interrupt(precision)
