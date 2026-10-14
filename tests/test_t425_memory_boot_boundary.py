"""Public-link bootstrap crosses from internal RAM to actual T425 SRAM pins."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class BootBoundary(unittest.TestCase):
    def test_internal_to_pin_sram_bootstrap(self):
        with tempfile.TemporaryDirectory(prefix="t425_boot_boundary_") as directory:
            rtl = sorted(all_sources(ROOT))
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2",
                "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
                "--top-module", "tb_memory_boot_boundary", "--Mdir", directory,
                str(ROOT / "tb/tb_memory_boot_boundary.sv"), *map(str, rtl),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_memory_boot_boundary")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("attached PINS bootstrap eight internal/four external byte writes PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
