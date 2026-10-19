"""START preserves an output offer to a combinationally acknowledging peer.

Real link_engine/link_boot public interfaces check ACK already high, ACK
arriving during rearm and ACK delayed past rearm with new producer data queued.
An independent receiver-memory scoreboard requires exactly two payload writes.
The host timeout also bounds regressions that cannot settle combinationally.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import source_path
from scripts.verilator_cache import build_model

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestLinkRearmAck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="link-rearm-ack-")
        cls.addClassCleanup(cls.build_dir.cleanup)
        cls.exe = build_model(
            ["verilator", "--cc", "--exe", "--build", "-j", "1", "-Wno-fatal",
             "--top-module", "link_rearm_ack_dut", "--Mdir", cls.build_dir.name,
             str(ROOT / "tb/link_rearm_ack_dut.v"),
             *[str(source_path(name + ".v", ROOT))
               for name in ("link_engine", "link_port", "link_boot")],
             str(ROOT / "tb/tb_link_rearm_ack.cpp")])

    def run_case(self, mode):
        result = subprocess.run([str(self.exe), mode], cwd=self.build_dir.name,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_ack_high_when_rearm_starts(self):
        self.run_case("ack-present")

    def test_ack_arrives_during_rearm(self):
        self.run_case("ack-arrives")

    def test_delayed_old_ack_preserves_new_producer_byte(self):
        self.run_case("ack-delayed")
