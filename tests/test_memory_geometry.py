"""Arbitrary-depth ordinary-port and booted memory regression."""
from scripts.verilator_cache import build_model
from scripts.rtl_sources import all_sources, sources_for

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class MemoryGeometry(unittest.TestCase):
    def test_arbitrary_depth_ports_and_reset(self):
        with tempfile.TemporaryDirectory(prefix="memory_geometry_") as directory:
            executable = build_model([
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                "--top-module", "tb_memory_geometry", "--Mdir", directory,
                *map(str, sources_for("mem_core", ROOT)),
                str(ROOT / "tb/tb_memory_geometry.sv"),
            ], dependency_scope="explicit")
            result = subprocess.run([str(executable)], cwd=directory,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for words in (0, 1, 2, 3, 27, 28, 29, 31, 33, 257, 1001, 1024, 1537, 4097, 8193):
                self.assertIn(f"geometry {words} PASS", result.stdout)


@unittest.skipUnless(shutil.which("yosys"), "Yosys required")
class MemoryParameterBounds(unittest.TestCase):
    def run_geometry(self, value):
        source = " ".join(f'"{path}"' for path in sources_for("mem_core", ROOT))
        return subprocess.run([
            "yosys", "-Q", "-T", "-p",
            f'read_verilog {source}; chparam -set INT_RAM_WORDS {value} '
            'mem_core; hierarchy -check -top mem_core; proc; memory -nomap; check -assert',
        ], capture_output=True, text=True, timeout=30)

    def test_valid_arbitrary_depth_elaborates(self):
        for words in (0, 1, 29, 1001):
            with self.subTest(words=words):
                result = self.run_geometry(str(words))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_invalid_depth_rejected_before_array_expansion(self):
        # Yosys chparam expects a Verilog literal for negative integer values.
        for value in ("32'hffffffff", "536870912"):
            with self.subTest(value=value):
                result = self.run_geometry(value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid_int_ram_words", result.stdout + result.stderr)


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TopMemoryGeometry(unittest.TestCase):
    def test_real_boot_and_exact_boundary(self):
        with tempfile.TemporaryDirectory(prefix="top_memory_geometry_") as directory:
            rtl = sorted(all_sources(ROOT))
            executable = build_model([
                "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
                "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
                "--top-module", "tb_memory_geometry_top", "--Mdir", directory,
                str(ROOT / "tb/tb_memory_geometry_top.sv"), *map(str, rtl),
            ], dependency_scope="explicit")
            result = subprocess.run([str(executable)], cwd=directory,
                                    capture_output=True, text=True)
            artifact = ROOT / 'sim/build/cpu-boot-traces/memory-geometry'
            artifact.mkdir(parents=True, exist_ok=True)
            artifact = Path(tempfile.mkdtemp(prefix='run-', dir=artifact))
            (artifact / 'stdout.txt').write_text(result.stdout)
            (artifact / 'stderr.txt').write_text(result.stderr)
            (artifact / 'trace.jsonl').write_text(''.join(
                line[4:] + '\n' for line in result.stdout.splitlines() if line.startswith('CPU ')))
            self.assertEqual(result.returncode, 0, f'{artifact}: {result.stdout}{result.stderr}')
            self.assertIn("boot/decode/execute PASS", result.stdout)


class FpgaDepthArguments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "generic_ram_fpga", ROOT / "scripts/check_fpga.py")
        cls.fpga = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.fpga)

    def test_odd_depths_accepted_and_overflow_rejected(self):
        import argparse
        for words in (0, 1, 257, 1001, 1537, 4097, 536870911):
            self.assertEqual(self.fpga.ram_words(str(words)), words)
        for words in (-1, 536870912):
            with self.assertRaises(argparse.ArgumentTypeError):
                self.fpga.ram_words(str(words))

    def test_focused_wrapper_has_no_unresolved_width_function(self):
        wrapper = self.fpga.memory_wrapper(8193)
        self.assertIn(".INT_RAM_WORDS(8193)", wrapper)
        self.assertNotIn("load_widx_i", wrapper)
        self.assertNotIn("load_index_width", wrapper)
