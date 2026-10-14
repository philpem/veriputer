"""Static T425 pin timing; no refresh/configuration/reset equivalence claim."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestMemT425Presets(unittest.TestCase):
    def test_all17_presets_read_and_write_masks(self):
        build_root = ROOT / "sim/build"
        build_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mem_t425_presets_", dir=build_root) as directory:
            command = ["verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                       "--top-module", "tb_mem_t425_presets",
                       "-I" + str(ROOT / "rtl/t425"), "--Mdir", directory,
                       str(ROOT / "rtl/t425/memory/mem_t425bus.v"),
                       str(ROOT / "tb/tb_mem_t425_presets.sv"),
                       str(ROOT / "tb/mem_t425_preset_case.sv")]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_mem_t425_presets")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("all17presets read/write masks PASS", result.stdout)

    def test_unimplemented_or_invalid_direct_configuration_rejected(self):
        selections = [("MEMORY_CONFIG_SOURCE", 0), ("MEMORY_CONFIG_SOURCE", -1),
                      ("MEMORY_CONFIG_SOURCE", 3)]
        selections += [("MEMORY_PRESET", value) for value in [-1, *range(16, 31), 32]]
        for field, value in selections:
            with self.subTest(field=field, value=value):
                command = ["verilator", "--lint-only", "--top-module", "mem_t425bus",
                           "-I" + str(ROOT / "rtl/t425"), "-GMEMORY_CONFIG_SOURCE=1",
                           f"-G{field}={value}", str(ROOT / "rtl/t425/memory/mem_t425bus.v")]
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid_t425_bus_timing_configuration", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
