"""Atomic memory timing loads, manual refresh, and consecutive initialization."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ProgrammableMemory(unittest.TestCase):
    def run_fixture(self, top, expected_marker):
        with tempfile.TemporaryDirectory(prefix="mem_t425_programmable_") as directory:
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2",
                "--top-module", top, "--Mdir", directory,
                "-I" + str(ROOT / "rtl/t425"),
                str(ROOT / f"tb/{top}.sv"),
                str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / f"V{top}")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(expected_marker, result.stdout)

    def test_atomic_fields_manual_cycles_and_periodic_cadence(self):
        self.run_fixture("tb_programmable",
                         "programmable atomic/manual/dummy/cadence PASS")

    def test_consecutive_physical_and_dummy_initialization(self):
        self.run_fixture("tb_burst", "manual physical/dummy8 zero-gap burst PASS")


if __name__ == "__main__":
    unittest.main()
