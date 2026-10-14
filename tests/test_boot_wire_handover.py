"""Boot TX ownership tested through real local/peer bit-serial links.

An offered byte has no capture indication on the parallel interface: valid
must stay held through its ACK. A software rearm is not a physical serializer
reset. Per-port ownership must survive that boundary, independently of boot
input and other ports, including when the offer has not yet been captured.
"""
from scripts.rtl_sources import source_path

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestBootWireHandover(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="boot-wire-handover-")
        cls.addClassCleanup(cls.build_dir.cleanup)
        result = subprocess.run(
            ["verilator", "--cc", "--exe", "--build", "-j", "1", "-Wno-fatal",
             "--top-module", "boot_wire_handover_dut", "--Mdir", cls.build_dir.name,
             str(ROOT / "tb/boot_wire_handover_dut.v"),
             *[str(source_path(name + ".v", ROOT))
               for name in ("link_engine", "link_port", "link_boot", "link_serial")],
             str(ROOT / "tb/tb_boot_wire_handover.cpp")],
            capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def run_case(self, case):
        subprocess.run([self.build_dir.name + "/Vboot_wire_handover_dut", case],
                       check=True)

    def test_late_ack_does_not_skip_peek_byte_zero(self):
        self.run_case("captured")

    def test_rearm_during_serial_frame(self):
        self.run_case("send")

    def test_offer_not_yet_captured_does_not_deadlock(self):
        self.run_case("queued")

    def test_unrelated_port_does_not_wait_for_old_ack(self):
        self.run_case("other")

    def test_new_normal_output_survives_old_ack(self):
        self.run_case("new-normal")

    def test_reset_output_survives_old_ack(self):
        self.run_case("reset")
