"""Static T425 pin timing; no refresh/configuration/reset equivalence claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestMemT425Zero(unittest.TestCase):
    def test_zero_strobes_t6_e_waits_and_write_masks(self):
        build_root = ROOT / "sim/build"
        build_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mem_t425_zero_", dir=build_root) as directory:
            command = ["verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                       "--top-module", "tb_mem_t425_zero",
                       "-I" + str(ROOT / "rtl/t425"), "--Mdir", directory,
                       str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
                       str(ROOT / "tb/tb_mem_t425_zero.sv"),
                       str(ROOT / "tb/mem_t425_zero_case.sv")]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_mem_t425_zero")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("zero strobes T6/E/waits read/write masks PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
