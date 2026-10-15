"""Attached external DMA startup ordering and continued internal execution."""
from scripts.verilator_cache import build_model
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class AttachedDma(unittest.TestCase):
    def test_boot_and_internal_execution(self):
        with tempfile.TemporaryDirectory(prefix="t425_memory_dma_") as directory:
            rtl = sorted(all_sources(ROOT))
            executable = build_model([
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-PINMISSING",
                "--top-module", "tb_memory_dma_boot", "--Mdir", directory,
                "-I" + str(ROOT / "rtl/t425"),
                str(ROOT / "tb/tb_memory_dma_boot.sv"), *map(str, rtl),
            ], dependency_scope="explicit")
            result = subprocess.run([str(executable)], cwd=directory,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("attached held-reset DMA/config/init8/refresh-before-ROM PASS", result.stdout)
            self.assertIn("attached internal CPU commits continue during DMA PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
