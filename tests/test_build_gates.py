"""Build gates must propagate tool failures; no expensive synthesis in unit tests."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_fpga", ROOT / "scripts/check_fpga.py")
fpga = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fpga)


class HardwareGate(unittest.TestCase):
    def make(self, *args, env=None):
        return subprocess.run([shutil.which("make"), "-f", str(ROOT / "Makefile"),
                               *args], cwd=ROOT, env=env, capture_output=True,
                              text=True)

    def test_required_fpga_tool_missing(self):
        result = self.make("synth-fpga", "YOSYS=/nonexistent/t425-yosys")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required synthesis tool missing", result.stderr)

    def test_resource_counts_ignore_library_and_unused_modules(self):
        design = {"modules": {
            "t425_hw": {"cells": {"u": {"type": "ram"}, "v": {"type": "ram"}}},
            "ram": {"cells": {"b": {"type": "RAMB36E1"}}},
            "RAMB36E1": {"attributes": {"blackbox": "1"},
                          "cells": {"ignored": {"type": "$and"}}},
            "unused": {"cells": {"ignored": {"type": "RAMB18E1"}}},
        }}
        self.assertEqual(fpga.resources(design), {"RAMB36E1": 2})

    def test_bram_and_unmapped_memory_checks(self):
        self.assertEqual(fpga.validate_resources({"RAMB36E1": 1}, 1024), 1)
        self.assertEqual(fpga.validate_resources({"$mux": 1}, 0), 0)
        for counts, words in [({"$mux": 1}, 1024), ({"RAMB18E1": 1}, 0),
                              ({"RAMB36E1": 1, "$mem_v2": 1}, 1024),
                              ({"RAMB18E1": 1}, 4096)]:
            with self.assertRaises(ValueError):
                fpga.validate_resources(counts, words)

    def test_fpga_tool_failure_propagates(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "yosys"
            tool.write_text("#!/bin/sh\nexit 17\n")
            tool.chmod(0o755)
            result = subprocess.run(
                [os.sys.executable, str(ROOT / "scripts/check_fpga.py"),
                 "--yosys", str(tool), "--configs", "default",
                 "--ram-words", "1024", "--output-dir", tmp],
                capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FPGA gate FAILED", result.stderr)
            self.assertTrue((Path(tmp) / "default-1024.log").exists())


class LintGate(unittest.TestCase):
    make = HardwareGate.make

    def test_lint_first_failure_is_not_masked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "verilator"
            tool.write_text("#!/bin/sh\ncase \"$*\" in *'--top-module link_serial '*) exit 23;; esac\nexit 0\n")
            tool.chmod(0o755)
            result = self.make("lint", "PYTHON=true",
                               env={**os.environ, "PATH": tmp + ":" + os.environ["PATH"]})
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("lint OK (link_serial)", result.stdout)


class RequiredSynthGate(unittest.TestCase):
    make = HardwareGate.make

    def test_required_generic_synth_tool_missing(self):
        result = self.make("synth-check", "YOSYS=/nonexistent/t425-yosys")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required synthesis tool missing", result.stderr)


if __name__ == "__main__":
    unittest.main()
