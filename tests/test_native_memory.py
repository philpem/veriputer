"""Functional external memory through the public native top ports."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class NativeMemory(unittest.TestCase):
    def run_native_memory(self, ram_words):
        with tempfile.TemporaryDirectory(prefix="native_memory_") as directory:
            rtl = sorted(all_sources(ROOT))
            result = subprocess.run([
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
                "--top-module", "tb_native_memory", f"-GRAM_WORDS={ram_words}",
                "--Mdir", directory,
                str(ROOT / "tb/tb_native_memory.sv"),
                str(ROOT / "tb/native_memory_model.sv"), *map(str, rtl),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(Path(directory) / "Vtb_native_memory")],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("native ROM/bootstrap/SRAM variable latency PASS", result.stdout)

    def test_rom_bootstrap_and_sram(self):
        self.run_native_memory(0)

    def test_bootstrap_crosses_internal_boundary(self):
        # Eight image bytes reside internally; the last three and workspace
        # use native external SRAM.
        self.run_native_memory(30)


@unittest.skipUnless(shutil.which("yosys"), "Yosys required")
class NativeBackendSelection(unittest.TestCase):
    def test_backend_selector_elaboration(self):
        rtl = sorted(all_sources(ROOT))
        files = " ".join(f'"{path}"' for path in rtl)
        for backend in (0, 1, 2, 99):
            with self.subTest(backend=backend):
                script = (
                    f'read_verilog -I{ROOT / "rtl/t425"} {files}; '
                    f'chparam -set MEMORY_BACKEND {backend} t425_top; '
                    'hierarchy -check -top t425_top'
                )
                result = subprocess.run(["yosys", "-Q", "-T", "-p", script],
                                        capture_output=True, text=True, timeout=30)
                if backend in (1, 2):
                    self.assertEqual(result.returncode, 0,
                                     result.stdout + result.stderr)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Can't resolve task name `$error'",
                                  result.stdout + result.stderr)
