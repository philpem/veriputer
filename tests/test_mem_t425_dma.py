"""External DMA pin timing and native/refresh transaction ownership."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ExternalDma(unittest.TestCase):
    def test_falling_apertures_and_ownership(self):
        executable = build_model([
            "verilator", "--binary", "--timing", "-j", "2",
            "--top-module", "tb_mem_t425_dma", "--Mdir", "unused",
            "-I" + str(ROOT / "rtl/t425"),
            str(ROOT / "tb/tb_mem_t425_dma.sv"),
            str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
        ], dependency_scope="explicit")
        with tempfile.TemporaryDirectory(prefix="mem_t425_dma_run_") as directory:
            result = subprocess.run([str(executable)],
                                    cwd=directory, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for odd in range(2):
            for early in range(2):
                self.assertIn(f"DMA pin/ownership odd{odd} early{early} PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
