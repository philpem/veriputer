"""Focused DMA retirement and register lane regressions."""
import pathlib
from scripts.verilator_cache import build_model
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="link_port")
        cls.addClassCleanup(cls.build_dir.cleanup)
        build = cls.build_dir.name
        cls.exe = build_model(["verilator", "--cc", "--exe", "--build", "-Wno-fatal",
                        *( ["-DLINK_DMA_CAPTURE"] if "send_start_i" in (ROOT / "rtl/t425/links/link_port.v").read_text() else []),
                        *( ["-DLINK_BYTE_ENABLE"] if "reg_wbe_i" in (ROOT / "rtl/t425/links/link_engine.v").read_text() else []),
                        "--top-module", "link_port_dut", "--Mdir", build,
                        str(ROOT / "tb/link_port_dut.v"),
                        *map(str, (ROOT / 'rtl').rglob('link*.v')),
                        str(ROOT / "tb/tb_link_port.cpp")])

    def run_mode(self, mode):
        subprocess.run([str(self.exe), *mode], cwd=self.build_dir.name, check=True)

    def test_command_overlap(self):
        self.run_mode(["overlap", "pump"])

    def test_completion_overlap(self):
        self.run_mode(["overlap"])

    def test_event_progress(self):
        self.run_mode(["event"])
