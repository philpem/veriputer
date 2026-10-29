"""The production wrappers synchronise asynchronous EventReq levels (#44)."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import sources_for
from scripts.verilator_cache import build_model
from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestEventHardwareSync(unittest.TestCase):
    def test_public_hardware_handshake(self):
        blob, _ = assemble('''ldc 0x80000800
            gajw
        loop: ldc 0x80000900
            ldc 0x80000020
            ldc 1
            in
            j loop
        ''')
        for attached, held in ((0, 0), (0, 1), (1, 0), (1, 1)):
            with self.subTest(attached=attached, held=held):
                exe = build_model([
                    'verilator', '--binary', '--timing', '-j', '2',
                    '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl/t425'),
                    '--top-module', 'tb_event_hw_sync', f'-GATTACHED={attached}',
                    f'-GHELD_RESET_REQUEST={held}',
                    '--Mdir', 'unused', str(ROOT / 'tb/tb_event_hw_sync.sv'),
                    *map(str, sources_for('t425_memory_top')),
                    str(ROOT / 'rtl/t425/wrappers/t425_hw.v'),
                ], dependency_scope='explicit')
                with tempfile.TemporaryDirectory(prefix='t425-event-hw-') as directory:
                    image = Path(directory) / 'boot.hex'
                    image.write_text('\n'.join(f'{b:02x}' for b in bytes([len(blob)]) + blob))
                    result = subprocess.run([str(exe), '+IMAGE=' + str(image)],
                                            capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('hardware Event synchronisation PASS', result.stdout)
