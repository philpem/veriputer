"""Start handover: drain the accepted DMA and preserve retained-byte ownership.

The RAM ready/accept scoreboard is independent of the engine FSM. T425
datasheet 3.5 requires losing-link bytes to stay unacknowledged during the
current bootstrap. START polls already-received inputs in order (Instruction
Set Appendix): a still-held wire byte is eligible as the next boot control.
"""
from scripts.rtl_sources import source_path

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestBootHandover(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="boot-handover-")
        cls.addClassCleanup(cls.build_dir.cleanup)
        build = cls.build_dir.name
        command = ["verilator", "--cc", "--exe", "--build", "-j", "1",
                   "-Wno-fatal", "-DLINK_BYTE_ENABLE", "--top-module",
                   "boot_handover_dut", "--Mdir", build,
                   str(ROOT / "tb/boot_handover_dut.v"),
                   *[str(source_path(name + ".v", ROOT))
                     for name in ("link_engine", "link_port", "link_boot")],
                   str(ROOT / "tb/tb_boot_handover.cpp")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def run_case(self, case):
        subprocess.run([self.build_dir.name + "/Vboot_handover_dut", case],
                       check=True)

    def test_transport_read_handover(self):
        self.run_case("read")

    def test_transport_write_handover(self):
        self.run_case("write")

    def test_start_polls_retained_wire_losers_in_order(self):
        self.run_case("retained")

    def test_boot_memory_handover(self):
        self.run_case("boot-memory")

    def test_fresh_input_and_obsolete_events(self):
        self.run_case("fresh-events")
