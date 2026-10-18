"""Continuous link DMA correctness and receive-launch cycle costs."""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestLinkThroughput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="link_throughput")
        cls.addClassCleanup(cls.build_dir.cleanup)
        executable = build_model([
            "verilator", "--cc", "--exe", "--build", "-j", "2", "-Wno-fatal",
            "-DLINK_DMA_CAPTURE", "-DLINK_BYTE_ENABLE",
            "--top-module", "link_engine_dut", "--Mdir", cls.build_dir.name,
            str(ROOT / "tb/link_engine_dut.v"),
            *map(str, sorted((ROOT / 'rtl').rglob('link*.v'))),
            str(ROOT / "tb/tb_link_throughput.cpp"),
        ], timeout=None)
        # Runtime commands keep a private fixture path; only the executable is shared.
        pathlib.Path(cls.build_dir.name, "Vlink_engine_dut").symlink_to(executable.resolve())

    def run_mode(self, mode, rx, tx):
        result = subprocess.run([self.build_dir.name + "/Vlink_engine_dut", mode],
                                check=True, capture_output=True, text=True)
        metrics = json.loads(result.stdout)
        self.assertEqual(metrics["rx"]["bytes"], rx)
        self.assertEqual(metrics["tx"]["bytes"], tx)
        return metrics

    def test_receive(self):
        metrics = self.run_mode("rx", 256, 0)
        # A two-clock RAM plus byte capture/launch takes three clocks per
        # byte; a separate launch edge would regress this to four.
        self.assertEqual(metrics["rx"]["gap_min"], 3)
        self.assertEqual(metrics["rx"]["gap_max"], 3)

    def test_send(self):
        self.run_mode("tx", 0, 256)

    def test_simultaneous(self):
        self.run_mode("duplex", 256, 256)

    def test_stalled_memory_and_step_pause(self):
        self.run_mode("stalls", 256, 0)

    def test_reset_cancels_stalled_receive(self):
        self.run_mode("reset", 256, 0)

    def test_stalled_send_ack(self):
        self.run_mode("txstalls", 0, 256)

    def test_stalled_simultaneous(self):
        self.run_mode("duplexstalls", 256, 256)

    def test_command_reset_waits_for_receive_retirement(self):
        self.run_mode("commandreset", 256, 0)
