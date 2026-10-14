"""Logical bundled-data bridge checks; these do not qualify physical CDC."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class MemoryClockBridge(unittest.TestCase):
    def run_fixture(self, top, parameters, with_controller=False):
        files = [ROOT / f"tb/{top}.sv", ROOT / "rtl/t425/memory/mem_t425_bridge.v"]
        if with_controller:
            files.append(ROOT / "rtl/t425/memory/mem_t425bus.v")
        with tempfile.TemporaryDirectory(prefix="mem_t425_bridge_") as directory:
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2",
                "-I" + str(ROOT / "rtl/t425"),
                "--top-module", top, "--Mdir", directory,
                *parameters, *map(str, files),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / f"V{top}")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

    def test_phase_and_rate_handshake(self):
        # Three synchronous 2x offsets and two unrelated simulation ratios.
        # Fixtures check all masks, stable payload, held-high requests, and
        # exactly-once completion before/after common reset cancellation.
        for phase, half in ((0, 2.5), (1, 2.5), (2, 2.5), (1, 2), (2, 3.5)):
            with self.subTest(phase=phase, half=half):
                output = self.run_fixture("tb_mem_t425_bridge",
                                          [f"-GPHASE={phase}", f"-GCTRL_HALF={half}"])
                self.assertIn(f"bridge temporal PASS phase={phase} half={half:.1f}", output)

    def test_fast_controller_latency(self):
        # These offsets measure bridge overhead, not authentic CPU/Tm phase.
        for phase in (0, 1, 2):
            with self.subTest(phase=phase):
                output = self.run_fixture("tb_mem_t425_bridge_latency",
                                          [f"-GPHASE={phase}"], with_controller=True)
                self.assertIn(f"fastest bridge phase={phase}", output)
                self.assertIn("capture-to-consume=90.0ns=9.0 CPU clocks", output)
                self.assertIn("controller=30.0ns=3 CPU clocks", output)


if __name__ == "__main__":
    unittest.main()
