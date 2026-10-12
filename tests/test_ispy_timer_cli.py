"""ISPY command policy selection; no RTL compilation or simulation."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_runner():
    spec = importlib.util.spec_from_file_location(
        "ispy_policy_runner", ROOT / "scripts/run_sim.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestIspyTimerCli(unittest.TestCase):
    def invoke(self, *arguments):
        runner = load_runner()
        with mock.patch.object(sys, "argv", ["run_sim.py", *arguments]), \
             mock.patch.object(runner, "build", return_value="/tmp/ispy_sim") as build, \
             contextlib.redirect_stdout(io.StringIO()):
            runner.main()
        return build.call_args

    def test_network_default_and_legacy_alias_use_elapsed_clock(self):
        for extra in ([], ["--ispy-timer", "external"], ["--ispy-external-tick"]):
            with self.subTest(extra=extra):
                call = self.invoke("--top", "ispy_net", "--topology", "single", *extra)
                self.assertIn("-GSELF_TICK=0", call.kwargs["genvars"])
                self.assertEqual(call.kwargs["tag"], "_single_external_tick")

    def test_virtual_policy_uses_separate_cache(self):
        call = self.invoke("--top", "ispy_net", "--ispy-timer", "virtual")
        self.assertIn("-GSELF_TICK=1", call.kwargs["genvars"])
        self.assertEqual(call.kwargs["tag"], "_line_virtual_tick")

    def test_conflicting_and_unsupported_policy_and_invalid_period_rejected(self):
        cases = [
            ["--top", "ispy_net", "--ispy-timer", "virtual", "--ispy-external-tick"],
            ["--top", "ispy", "--ispy-timer", "external"],
            ["--top", "ispy_net", "--tick-period", "0"],
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments), \
                 contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                self.invoke(*arguments)
            self.assertEqual(caught.exception.code, 2)

    def test_ordinary_build_command_does_not_select_timer_policy(self):
        call = self.invoke("--top", "t425_top", "--build-only")
        self.assertIsNone(call.kwargs["genvars"])
        self.assertEqual(call.kwargs["tag"], "")
