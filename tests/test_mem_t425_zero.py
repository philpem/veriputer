"""Static T425 pin timing; no refresh/configuration/reset equivalence claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestMemT425Zero(unittest.TestCase):
    def test_zero_strobes_t6_e_waits_and_write_masks(self):
        command = ["verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                   "--top-module", "tb_mem_t425_zero",
                   "-I" + str(ROOT / "rtl/t425"), "--Mdir", "unused",
                   str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
                   str(ROOT / "tb/tb_mem_t425_zero.sv"),
                   str(ROOT / "tb/mem_t425_zero_case.sv")]
        executable = build_model(command, dependency_scope="explicit")
        with tempfile.TemporaryDirectory(prefix="mem_t425_zero_run_") as directory:
            result = subprocess.run([str(executable)],
                                    cwd=directory, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("zero strobes T6/E/waits read/write masks PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
