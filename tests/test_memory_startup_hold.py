"""Independent CPU startup hold; engine and link front ends stay live."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class StartupHold(unittest.TestCase):
    def test_rom_link_and_engine_registers(self):
        with tempfile.TemporaryDirectory(prefix="memory_startup_hold_") as directory:
            rtl = sorted(all_sources(ROOT))
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
                "--top-module", "tb_memory_startup_hold", "--Mdir", directory,
                str(ROOT / "tb/tb_memory_startup_hold.sv"),
                str(ROOT / "tb/native_memory_model.sv"), *map(str, rtl),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_memory_startup_hold")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("startup hold ROM/internal link/reserved engine access PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
