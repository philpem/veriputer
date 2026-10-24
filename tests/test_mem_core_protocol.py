"""Independent public-port checks for portable internal RAM storage."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import sources_for
from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class MemCoreProtocol(unittest.TestCase):
    def test_byte_ports_collisions_reset_and_data_hold(self):
        variants = (
            ("word", []),
            ("byte_banks", ["-DT425_RAM_BYTE_BANKS"]),
            ("quartus", ["-DALTERA_RESERVED_QIS"]),
        )
        for name, defines in variants:
            with self.subTest(storage=name), tempfile.TemporaryDirectory(
                    prefix=f"mem_core_protocol_{name}_") as directory:
                executable = build_model([
                    "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                    *defines,
                    "--top-module", "tb_mem_core_protocol", "--Mdir", directory,
                    *map(str, sources_for("mem_core", ROOT)),
                    str(ROOT / "tb/tb_mem_core_protocol.sv"),
                ])
                result = subprocess.run([str(executable)], cwd=directory,
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for words in (3, 29, 257, 1024):
                    self.assertIn(f"protocol words{words} PASS", result.stdout)
