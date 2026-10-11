"""Build gate failure propagation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

class LintGate(unittest.TestCase):
    def make(self, *args, env=None):
        return subprocess.run([shutil.which("make"), "-f", str(ROOT / "Makefile"),
                               *args], cwd=ROOT, env=env, capture_output=True,
                              text=True)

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
    make = LintGate.make

    def test_required_generic_synth_tool_missing(self):
        result = self.make("synth-check", "YOSYS=/nonexistent/t425-yosys")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required synthesis tool missing", result.stderr)
