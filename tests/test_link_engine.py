"""Focused DMA retirement and register lane regressions."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="link_engine")
        cls.addClassCleanup(cls.build_dir.cleanup)
        build = cls.build_dir.name
        subprocess.run(["verilator", "--cc", "--exe", "--build", "-Wno-fatal",
                        *( ["-DLINK_DMA_CAPTURE"] if "send_start_i" in (ROOT / "rtl/t425/links/link_port.v").read_text() else []),
                        *( ["-DLINK_BYTE_ENABLE"] if "reg_wbe_i" in (ROOT / "rtl/t425/links/link_engine.v").read_text() else []),
                        "--top-module", "link_engine_dut", "--Mdir", build,
                        str(ROOT / "tb/link_engine_dut.v"),
                        *map(str, (ROOT / 'rtl').rglob('link*.v')),
                        str(ROOT / "tb/tb_link_engine.cpp")],
                       check=True, capture_output=True, text=True)

    def run_mode(self, mode):
        subprocess.run([self.build_dir.name + "/Vlink_engine_dut", *mode], check=True)

    def test_lanes(self):
        self.run_mode(["lanes"])

    def test_completion(self):
        self.run_mode(["completion"])

    def test_analyse_dma_admission_and_drain(self):
        self.run_mode(["analyse"])
