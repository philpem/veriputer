"""External demand fetches preserve routed STL/SB and multistate writes."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class NativeStoreOrdering(unittest.TestCase):
    def run_case(self, store_case):
        rtl = sorted(all_sources(ROOT))
        command = [
            "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
            "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
            "--top-module", "tb_native_store_order", f"-GSTORE_CASE={store_case}",
            "--Mdir", "unused", str(ROOT / "tb/tb_native_store_order.sv"),
            str(ROOT / "tb/native_memory_model.sv"), *map(str, rtl),
        ]
        executable = build_model(command, dependency_scope="explicit")
        with tempfile.TemporaryDirectory(prefix="native_store_order_run_") as directory:
            result = subprocess.run([str(executable)],
                                    cwd=directory, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("native demand/store ordering PASS", result.stdout)

    def test_word_store_with_external_demand_fetch(self):
        self.run_case(0)

    def test_byte_store_with_external_demand_fetch(self):
        self.run_case(1)

    def test_multistate_talt_writes_after_delayed_demand_fetch(self):
        self.run_case(2)
