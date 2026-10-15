"""T425 MemWait/EW observable timing, not electrical timing qualification."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class MemoryWait(unittest.TestCase):
    def test_wait_waveforms_and_ownership(self):
        executable = build_model([
            "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
            "-I" + str(ROOT / "rtl/t425"),
            "--top-module", "tb_mem_t425_wait", "--Mdir", "unused",
            str(ROOT / "tb/tb_mem_t425_wait.sv"),
            str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
        ], dependency_scope="explicit")
        with tempfile.TemporaryDirectory(prefix="mem_t425_wait_run_") as directory:
            result = subprocess.run([str(executable)],
                                    cwd=directory, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for panel in range(3):
            for early in range(2):
                self.assertIn(f"MemWait figure{panel} early{early} temporal PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
