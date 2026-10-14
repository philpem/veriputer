"""Retained bytes ACK once via normal input or a later START boot control."""
from scripts.rtl_sources import source_path

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestRetainedInputAck(unittest.TestCase):
    def test_ack_owner_all_ports_and_rearm(self):
        with tempfile.TemporaryDirectory(prefix="retained-input-ack-") as build:
            command = ["verilator", "--cc", "--exe", "--build", "-j", "1",
                       "-Wno-fatal", "-DLINK_BYTE_ENABLE", "--top-module",
                       "boot_handover_dut", "--Mdir", build,
                       str(ROOT / "tb/boot_handover_dut.v"),
                       *[str(source_path(name + ".v", ROOT))
                         for name in ("link_engine", "link_port", "link_boot")],
                       str(ROOT / "tb/tb_retained_input_ack.cpp")]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            subprocess.run([build + "/Vboot_handover_dut"], check=True)
