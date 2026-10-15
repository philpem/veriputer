"""FP memory transaction boundaries through public native-memory ports."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import sources_for
from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class FpuMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='fpu_memory_')
        cls.addClassCleanup(cls.build.cleanup)
        result = subprocess.run([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl/t425'),
            '--top-module', 'tb_fpu_memory', '--Mdir', cls.build.name,
            str(ROOT / 'tb/tb_fpu_memory.sv'),
            *map(str, sources_for('t425_top')),
        ], capture_output=True, text=True, timeout=120)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    def run_boundary(self, mode):
        setup = ('ldc 0x80000400\nfpldnldb\n'
                 'ldc 0x80000408\nfpldnlsn\n'
                 'ldc 0x8000040c\nfpldnldb\n'
                 'ldc 0x23\nfpentry\nldc 5\nfpentry\n'
                 'ldc 0x80002004\n')
        read_pc = 0x80000070 + len(assemble(setup)[0])
        before_store = setup + 'fpldnldb\nldc 5\nfpentry\nldc 0x80002014\n'
        store_pc = 0x80000070 + len(assemble(before_store)[0])
        code = assemble(before_store + 'fpstnldb\nstopp\n')[0]
        image = bytearray(4096)
        image[0x70:0x70 + len(code)] = code
        for offset, value in ((0x400, 0x4008000000000000),
                              (0x408, 0x80000000),
                              (0x40c, 0x3ff0000000000000)):
            image[offset:offset+8] = value.to_bytes(8, 'little')
        with tempfile.TemporaryDirectory(prefix='fpu_memory_image_') as directory:
            path = Path(directory) / 'image.hex'
            path.write_text(''.join(f'{int.from_bytes(image[i:i+4], "little"):08x}\n'
                                    for i in range(0, len(image), 4)))
            result = subprocess.run([
                str(Path(self.build.name) / 'Vtb_fpu_memory'),
                f'+image={path}', f'+mode={mode}',
                f'+read_pc={read_pc:x}', f'+store_pc={store_pc:x}',
            ], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('FP native memory boundary PASS', result.stdout)

    def test_delayed_double_read_and_store(self):
        self.run_boundary(0)

    def test_reset_cancels_second_read(self):
        self.run_boundary(1)

    def test_reset_cancels_second_write(self):
        self.run_boundary(2)
