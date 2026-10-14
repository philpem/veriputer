"""Routed STL/SB writes cannot be discarded by background prefetch."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class NativeStoreOrdering(unittest.TestCase):
    def run_case(self, store_case):
        with tempfile.TemporaryDirectory(prefix="native_store_") as directory:
            rtl = sorted(all_sources(ROOT))
            command = [
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
                "--top-module", "tb_native_store_order", f"-GSTORE_CASE={store_case}",
                "--Mdir", directory, str(ROOT / "tb/tb_native_store_order.sv"),
                str(ROOT / "tb/native_memory_model.sv"), *map(str, rtl),
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_native_store_order")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("native store/prefetch ordering PASS", result.stdout)

    def test_word_store_waits_for_prefetch(self):
        self.run_case(0)

    def test_byte_store_waits_for_prefetch(self):
        self.run_case(1)

    def test_multistate_talt_writes_wait_for_prefetch(self):
        self.run_case(2)
