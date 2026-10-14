from scripts.rtl_sources import all_sources
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ControllerIntegration(unittest.TestCase):
    def test_rom_public_top_to_pins(self):
        with tempfile.TemporaryDirectory(prefix='t425_integration_') as directory:
            files = [ROOT / 'tb/tb_t425_memory_integration.sv']
            files.extend(sorted(all_sources(ROOT)))
            result = subprocess.run([
                'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
                '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl/t425'),
                '--top-module', 'tb_t425_memory_integration', '--Mdir', directory,
                *map(str, files)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / 'Vtb_t425_memory_integration')],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for timing in (6, 24):
                self.assertIn(f'{timing}Tm wait0 PASS', result.stdout)
            self.assertIn('6Tm wait40 PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
