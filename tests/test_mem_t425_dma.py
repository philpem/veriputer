"""External DMA pin timing and native/refresh transaction ownership."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ExternalDma(unittest.TestCase):
    def test_falling_apertures_and_ownership(self):
        with tempfile.TemporaryDirectory(prefix="mem_t425_dma_") as directory:
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2",
                "--top-module", "tb_mem_t425_dma", "--Mdir", directory,
                "-I" + str(ROOT / "rtl/t425"),
                str(ROOT / "tb/tb_mem_t425_dma.sv"),
                str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_mem_t425_dma")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for odd in range(2):
                for early in range(2):
                    self.assertIn(f"DMA pin/ownership odd{odd} early{early} PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
