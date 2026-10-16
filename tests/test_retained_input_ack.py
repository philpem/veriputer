"""Retained bytes ACK once via normal input or a later START boot control."""
from scripts.rtl_sources import source_path
from scripts.verilator_cache import build_model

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
            executable = build_model(command)
            subprocess.run([str(executable)], cwd=build, check=True)
