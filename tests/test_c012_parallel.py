"""C012 register interface connected directly to held-valid parallel lanes.

The C++ peer deliberately stalls consumption, keeps receive valid asserted
between consecutive bytes and streams both directions. The integration peer
uses only C012 bus cycles to poke/peek RAM and count-load a program into the
real t425_top.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.run_sim import build

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestC012Parallel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = build('c012_parallel')

    def run_scenario(self, scenario):
        result = subprocess.run([self.exe, scenario], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS ' + scenario, result.stdout)

    def test_transmit_backpressure(self):
        self.run_scenario('backpressure')

    def test_receive_one_ack_and_identical_bytes(self):
        self.run_scenario('receive')

    def test_read_bus_stable_until_deselection(self):
        self.run_scenario('held_read')

    def test_continuous_valid_identical_receive_bytes(self):
        self.run_scenario('continuous_receive')

    def test_single_cycle_valid_gap(self):
        self.run_scenario('minimum_gap_receive')

    def test_bidirectional_stream(self):
        self.run_scenario('duplex')

    def test_reset_pending_traffic(self):
        self.run_scenario('reset')


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestC012ParallelBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = build('c012_parallel_boot')

    def run_boot(self, warm=False):
        with tempfile.TemporaryDirectory(prefix='c012-boot-') as directory:
            program = Path(directory) / 'boot.bin'
            result = subprocess.run(
                ['python3', str(ROOT / 'tools/tpasm.py'),
                 str(ROOT / 'tests/boot/boot_exec.asm'), '-o', str(program)],
                capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([self.exe, str(program), *(['--warm-retention'] if warm else [])], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS boot poke/peek/count-load', result.stdout)
            if warm:
                self.assertIn('PASS warm reset retains protocol-written heads and RAM', result.stdout)

    def test_host_registers_boot_real_core(self):
        self.run_boot()

    def test_real_warm_reset_preserves_protocol_written_heads_and_ram(self):
        self.run_boot(warm=True)
