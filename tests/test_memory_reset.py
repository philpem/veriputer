"""Standalone reset and mixed-port collision tests without image initialization."""
from scripts.rtl_sources import source_path, sources_for
from scripts.verilator_cache import build_model

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestMemoryReset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix="memory_reset_")
        cls.addClassCleanup(cls.build_dir.cleanup)
        build = cls.build_dir.name
        sources = [ROOT / "tb/memory_reset_dut.v"]
        sources += sources_for("mem_core", ROOT)
        sources += [source_path(name + ".v", ROOT)
                    for name in ("mem_bram", "mem_ext")]
        cls.binary = str(build_model([
            "verilator", "--cc", "--exe", "--build", "-Wno-fatal",
            "--x-initial", "unique",
            "--top-module", "memory_reset_dut", "--Mdir", build,
            *map(str, sources), str(ROOT / "tb/tb_memory_reset.cpp"),
        ]))

    def test_control_reset(self):
        subprocess.run([self.binary, "reset"], cwd=self.build_dir.name, check=True)

    def test_mixed_port_collisions(self):
        subprocess.run([self.binary, "collisions"], cwd=self.build_dir.name, check=True)
