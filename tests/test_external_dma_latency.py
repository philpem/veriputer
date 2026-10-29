"""External DMA retains ownership while high-priority service waits (#45)."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import sources_for
from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestExternalDmaLatency(unittest.TestCase):
    def test_stall_ownership_timer_and_service(self):
        exe = build_model([
            'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
            '--public-flat-rw', '-I' + str(ROOT / 'rtl/t425'),
            '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
            '-GSELF_TICK=0', '-GACCURATE_INSTRUCTION_TIMING=1', '-GMEMORY_BACKEND=1',
            '--Mdir', 'unused', '-CFLAGS', '-std=c++17',
            *map(str, sources_for('t425_top')),
            str(ROOT / 'tb/tb_external_dma_latency.cpp'),
        ])
        latencies = []
        for delay in (0, 37, 200):
            with self.subTest(delay=delay), tempfile.TemporaryDirectory() as directory:
                result = subprocess.run([str(exe), str(delay)], cwd=directory,
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                match = re.search(r'handler_after_response=(\d+) PASS', result.stdout)
                self.assertIsNotNone(match, result.stdout)
                latencies.append(int(match[1]))
        # Waiting changes total latency; it must not change response ownership
        # or the subsequent bounded internal dispatch in this fixed fixture.
        self.assertEqual(len(set(latencies)), 1, latencies)
