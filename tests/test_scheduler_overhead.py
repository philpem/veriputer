"""Scheduler activation/store port bubbles and semantic fallbacks.

The reference physical event response is typically 19, at most 58 processor
periods (T425 datasheet section 6). These tests observe eventreq_i at the core;
pad synchronization is outside their scope. Final decode, commit and handler
entry are measured separately so preemption cannot hide an incorrect result.
Existing move-resume corpus tests cover the complete resumed memory copy.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
EVENT_RE = re.compile(
    r'Event(DIV|MUL|SHL32|MOVE) queue=(\d) decode=(\d+) commit=(-?\d+) '
    r'request=(\d+) ack=(\d+) handler=(\d+) response=(\d+)')


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSchedulerOverhead(unittest.TestCase):
    def test_scheduler_occupancy_and_context(self):
        build = ROOT / 'sim/build/scheduler-overhead'
        build.mkdir(parents=True, exist_ok=True)
        # Each model is built and run sequentially; do not exceed two compiler
        # jobs alongside the rest of the regression suite.
        for accurate in (0, 1):
            with self.subTest(accurate=accurate):
                obj = build / f'obj{accurate}'
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw',
                    '-I' + str(ROOT / 'rtl/t425'),
                    '--top-module', 't425_top', '-GENABLE_OBSERVATION=1', '-GSELF_TICK=0',
                    f'-GACCURATE_INSTRUCTION_TIMING={accurate}',
                    '--Mdir', str(obj), '-o', 'scheduler-overhead',
                    '-CFLAGS', '-std=c++17',
                    '-I' + str(ROOT / 'tb'),
                ]
                command += [str(p) for p in sorted(all_sources(ROOT))]
                command += [str(ROOT / 'tb/tb_scheduler_overhead.cpp')]
                result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                        text=True, timeout=180)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = subprocess.run([str(obj / 'scheduler-overhead'), str(accurate)],
                                        cwd=ROOT, capture_output=True, text=True,
                                        timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                cases = EVENT_RE.findall(result.stdout)
                self.assertEqual(len(cases), 12, result.stdout)
                self.assertEqual({(name, int(q)) for name, q, *_ in cases},
                                 {(name, q) for name in ('DIV', 'MUL', 'SHL32', 'MOVE')
                                  for q in range(3)})
                for name, queue, decode, commit, request, ack, handler, response in cases:
                    decode, commit, request, ack, handler, response = map(
                        int, (decode, commit, request, ack, handler, response))
                    self.assertEqual(request, decode + 1)
                    self.assertEqual(response, handler - request)
                    self.assertLessEqual(request, ack)
                    self.assertLess(ack, handler)
                    if name != 'MOVE':
                        self.assertLess(decode, commit)
                        self.assertLess(commit, ack)
                    # Leave small timing margin; semantic checks in the C++
                    # harness must pass before any latency result is emitted.
                    self.assertLessEqual(response, {'DIV': 58, 'MUL': 56,
                                                   'SHL32': 52, 'MOVE': 28}[name],
                                         f'{name} queue={queue} accurate={accurate}')
                self.assertEqual(result.stdout.count('ResetDuringSave'), 4)
                self.assertEqual(result.stdout.count('Restore flags='), 2)
                self.assertIn('BootHold PASS', result.stdout)
                self.assertIn('ResetFastActivation PASS', result.stdout)
                self.assertIn('Fallback RUNP PASS', result.stdout)
                self.assertIn('Fallback STOPP PASS', result.stdout)
                # Prefix time is excluded: compare final opcode acceptance
                # against the first successor byte, not the early commit.
                occupancy = re.findall(
                    r'k(\d+) accepted=(\d+).*boundary-to-target=(\d+)',
                    result.stdout)
                self.assertEqual(len(occupancy), 14, result.stdout)
                costs = {int(case): int(cost) for case, _, cost in occupancy}
                self.assertEqual(costs[2], 18 if accurate else 11)  # high STOPP restores low
                self.assertEqual(costs[3], 18 if accurate else 10)  # low RUNP preempts with high

