"""Deferred scheduler commits preserve Analyse pulses and reset safety.

One-clock Analyse requests cover accepted final opcode and every padding edge
for STARTP and last/nonlast ENDP. Early nonlast END halts before queue dispatch;
late requests finish an already-started dispatch with the original context.
The C++ probe also resets on the selected END count-write edge and holds a
selected opcode for80 clocks to exercise elapsed-counter saturation.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSchedulerSafety(unittest.TestCase):
    def test_analyse_reset_and_long_stall(self):
        build = ROOT / 'sim/build/scheduler-safety'
        build.mkdir(parents=True, exist_ok=True)
        obj = build / 'obj'
        command = [
            'verilator', '--cc', '--exe', '--build', '-j', '2',
            '-Wno-fatal', '--public-flat-rw',
            '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top',
            '-GSELF_TICK=0', '-GACCURATE_INSTRUCTION_TIMING=1',
            '--Mdir', str(obj), '-o', 'scheduler-safety',
            '-CFLAGS', '-std=c++17',
        ]
        command += [str(p) for p in sorted(all_sources(ROOT))]
        command += [str(ROOT / 'tb/tb_scheduler_safety.cpp')]
        result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                text=True, timeout=180)
        (build / 'build.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([str(obj / 'scheduler-safety')],
                                cwd=ROOT, capture_output=True, text=True,
                                timeout=30)
        (build / 'results.txt').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count('oneCommit contextPreserved'), 29)
        self.assertEqual(result.stdout.count('ResetCountWrite'), 2)
        self.assertIn('LateStall80 saturatedElapsed63 oneCommit successorReleased',
                      result.stdout)
