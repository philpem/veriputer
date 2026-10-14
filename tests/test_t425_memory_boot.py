"""Attached pad-ROM boot and early internal link loading before memory readiness."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(os.environ.get('T425_MEMORY_ROOT', Path(__file__).resolve().parents[1]))


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestAttachedMemoryBoot(unittest.TestCase):
    def test_pad_rom_and_early_internal_link_load(self):
        excluded = {'t425_hw', 'soc2', 'ispy2', 'ispy_net', 'c011_mode1',
                    'c011_mode2', 'c011_serial', 'c012'}
        rtl = [p for p in sorted(all_sources(ROOT))
               if p.stem not in excluded]
        build_root = ROOT / 'sim/build'
        build_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='memory_boot_', dir=build_root) as directory:
            command = ['verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
                       '-Wno-PINMISSING', '--top-module', 'tb_memory_boot',
                       '-I' + str(ROOT / 'rtl/t425'), '--Mdir', directory,
                       *map(str, rtl), str(ROOT / 'tb/tb_memory_boot.sv')]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / 'Vtb_memory_boot')],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('attached pad ROM FE/LDC42 and early internal link hold PASS',
                          result.stdout)


if __name__ == '__main__':
    unittest.main()
