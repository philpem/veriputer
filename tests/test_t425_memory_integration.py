from scripts.rtl_sources import all_sources
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ControllerIntegration(unittest.TestCase):
    def test_rom_public_top_to_pins(self):
        files = [ROOT / 'tb/tb_t425_memory_integration.sv']
        files.extend(sorted(all_sources(ROOT)))
        executable = build_model([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl/t425'),
            '--top-module', 'tb_t425_memory_integration', '--Mdir', 'unused',
            *map(str, files)], dependency_scope="explicit")
        with tempfile.TemporaryDirectory(prefix="t425_memory_integration_run_") as directory:
            result = subprocess.run([str(executable)],
                                    cwd=directory, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for timing in (6, 24):
            self.assertIn(f'{timing}Tm wait0 PASS', result.stdout)
        self.assertIn('6Tm wait40 PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
