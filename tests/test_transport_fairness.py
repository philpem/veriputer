"""Real transport bursts let high processes run amid low-priority DMA.

ROM-free parallel bootstrap executes the RAM and CPU setup instructions.
The arbitration fault fixture then directly drives port requests and service-due
latches at selected in-flight checkpoints; these deliberately synthetic states
are distinct from architectural Event IN/TIN tests. It uses actual RAM and
parallel-link handshakes. It checks
byte order, complete-pass retirement, CPU/engine exclusivity, and reset during
DMA independently of the virtual golden's atomic pump policy. Virtual mode
executes both handler markers only after DMA drains. Stalled external memory
adds its response latency to the bounds demonstrated by these finite fixtures.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
RESULT = re.compile(
    r'(event|timer|div) mode=(real|virtual) injected=(\d+) marker1=(\d+) '
    r'marker2=(\d+) dma_complete=(\d+) sent=(\d+) received=(\d+) writes=(\d+)')


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestTransportFairness(unittest.TestCase):
    def test_low_dma_high_service_and_reset(self):
        build = ROOT / 'sim/build/transport-fairness'
        build.mkdir(parents=True, exist_ok=True)
        for virtual in (0, 1):
            mode = 'virtual' if virtual else 'real'
            with self.subTest(mode=mode):
                obj = build / ('obj-' + mode)
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw',
                    '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                    f'-GSELF_TICK={virtual}', '-GACCURATE_INSTRUCTION_TIMING=1',
                    '--Mdir', str(obj), '-o', 'transport-fairness',
                    '-CFLAGS', '-std=c++17',
                ]
                command += [str(p) for p in sorted(all_sources(ROOT))]
                command += [str(ROOT / 'tb/tb_transport_fairness.cpp')]
                result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                        text=True, timeout=180)
                (build / ('build-' + mode + '.log')).write_text(
                    result.stdout + result.stderr)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = subprocess.run([str(obj / 'transport-fairness'),
                                         str(int(not virtual))],
                                        cwd=ROOT, capture_output=True, text=True,
                                        timeout=30)
                (build / ('results-' + mode + '.txt')).write_text(
                    result.stdout + result.stderr)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                cases = RESULT.findall(result.stdout)
                self.assertEqual(len(cases), 3, result.stdout)
                self.assertEqual({case[0] for case in cases}, {'event', 'timer', 'div'})
                for source, observed_mode, *values in cases:
                    injected, first, second, complete, sent, received, writes = map(
                        int, values)
                    self.assertEqual(observed_mode, mode)
                    self.assertEqual((sent, received, writes), (256, 256, 256))
                    self.assertLess(injected, first)
                    self.assertLess(first, second)
                    if virtual:
                        self.assertLess(complete, first)
                    else:
                        self.assertLess(second, complete)
                        self.assertLessEqual(first - injected,
                                             {'event': 64, 'timer': 96, 'div': 58}[source])
                if not virtual:
                    self.assertEqual(result.stdout.count('max_issues=4'), 3)
                self.assertEqual(result.stdout.count('reset in-flight safe'), 1)
