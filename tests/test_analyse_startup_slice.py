"""Valid Analyse ROM wait must not consume the bootstrap process's slice."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class AnalyseRomStartupSlice(unittest.TestCase):
    def test_held_rom_boot_matches_immediate_release(self):
        build_root = ROOT / 'sim/build'
        build_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='analyse_startup_slice_',
                                         dir=build_root) as directory:
            rtl = sorted(all_sources(ROOT))
            result = subprocess.run([
                'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
                '-Wno-PINMISSING', '--top-module', 'tb_analyse_startup_slice',
                '-I' + str(ROOT / 'rtl/t425'), '--Mdir', directory,
                str(ROOT / 'tb/tb_analyse_startup_slice.sv'),
                *map(str, rtl),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / 'Vtb_analyse_startup_slice')],
                                    capture_output=True, text=True, timeout=30)
            (build_root / 'analyse_startup_slice_result.log').write_text(
                result.stdout + result.stderr)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Analyse ROM slice hold/global clocks/release baseline PASS',
                          result.stdout)


if __name__ == '__main__':
    unittest.main()
