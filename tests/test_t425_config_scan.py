"""Pin-causal T425 startup; zero post-delay is a model convention."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class ConfigScan(unittest.TestCase):
    def test_pin_scan_initialization_and_analyse(self):
        for ratio, post, all_cases, decision_tick in ((8, 0, 1, 0), (6, 3, 0, 0), (10, 0, 0, 1)):
            with self.subTest(clockin_ratio=ratio, post_delay=post):
                with tempfile.TemporaryDirectory(prefix="t425_config_") as directory:
                    result = subprocess.run([
                        "verilator", "--binary", "--timing", "-j", "2",
                        "--top-module", "tb_t425_config_scan", "--Mdir", directory,
                        f"-GCLOCKIN_RATIO={ratio}", f"-GPOST_DELAY={post}",
                        f"-GALL_CASES={all_cases}", f"-GDECISION_TICK={decision_tick}", "-I" + str(ROOT / "rtl/t425"),
                        str(ROOT / "tb/tb_t425_config_scan.sv"),
                        str(ROOT / "tb/config_board_model.sv"),
                        str(ROOT / "rtl/t425/memory/t425_memory.v"),
                        str(ROOT / "rtl/t425/memory/mem_t425_bridge.v"),
                        str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
                    ], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    result = subprocess.run([str(Path(directory) / "Vtb_t425_config_scan")],
                                            capture_output=True, text=True, timeout=60)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("configuration pin-causal matrix PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
