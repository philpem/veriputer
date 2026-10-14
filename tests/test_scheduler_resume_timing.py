"""Bounded saved-operation checkpoints; not whole resumed-operation latency.

MOVE uses a canonical valid 1D save bank. Timer cases interrupt actual running
walks with high timer/Event service through ordinary memory responses.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSchedulerResumeTiming(unittest.TestCase):
    def run_checked(self, command, build):
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                                timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_saved_move_checkpoints_native_and_accurate(self):
        rtl = [str(p) for p in sorted(all_sources(ROOT))]
        for accurate in (0, 1):
            with self.subTest(accurate=accurate):
                build = ROOT / 'sim/build' / ('scheduler_move_resume%d' % accurate)
                build.mkdir(parents=True, exist_ok=True)
                self.run_checked([
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw', '-I' + str(ROOT / 'rtl/t425'),
                    '--top-module', 't425_top', '-GSELF_TICK=0',
                    '-GACCURATE_INSTRUCTION_TIMING=%d' % accurate,
                    '--Mdir', str(build), '-o', 'move', '-CFLAGS', '-std=c++17',
                    *rtl, str(ROOT / 'tb/tb_scheduler_move_resume.cpp')], build)
                output = self.run_checked([str(build / 'move'), str(accurate)], build)
                self.assertEqual(output.count('oneCommit copied16'), 12)

    def test_real_interrupted_timer_checkpoints_and_safety(self):
        build = ROOT / 'sim/build/scheduler_resume_timing'
        build.mkdir(parents=True, exist_ok=True)
        rtl = [str(p) for p in sorted(all_sources(ROOT))]
        self.run_checked([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl/t425'), '--top-module',
            'scheduler_resume_timing', '--Mdir', str(build),
            str(ROOT / 'tb/tb_scheduler_resume.sv'), *rtl], build)
        exe = str(build / 'Vscheduler_resume_timing')
        for deleting in (False, True):
            for event in (False, True):
                for endp in (False, True):
                    args = (['+delete'] if deleting else []) + (['+event'] if event else [])
                    args += ['+endp'] if endp else []
                    for redirect in (False, True):
                        output = self.run_checked([exe, *args, *(['+redirect'] if redirect else [])], build)
                        self.assertIn('CHECKPOINT', output)
        for args in (['+checkpoint-reset'], ['+delete', '+endp', '+event', '+checkpoint-reset'],
                     ['+endp', '+checkpoint-analyse'], ['+delete', '+endp', '+event', '+checkpoint-analyse']):
            self.assertIn('PASS checkpoint', self.run_checked([exe, *args], build))
