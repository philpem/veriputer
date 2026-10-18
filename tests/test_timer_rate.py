"""Phase 7: real-time timer-clock rate check (RTL).

Builds t425_top with SELF_TICK=0 and drives an external tick_i (one cycle in
every N) while the core runs a tight self-loop. The clocks are now advanced by
a single free-running block keyed on tick_i, so the hi clock advances once per
external tick (cycles/N) and the lo clock once per 64 ticks (cycles/(64*N)).
Before the centralisation the advance only happened on commit/move/idle cycles,
so a running loop dropped most ticks and this test failed.
"""

import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tpasm import assemble                             # noqa: E402
from cpu_boot import build_link_image                  # noqa: E402

TICK_PERIOD = 20
CYCLES = 4000
ENTRY = 0x80000070
TIMER_RE = re.compile(
    r'TIMER cycles=(\d+) ticks=(\d+) hi=(\d+) lo=(\d+)')
SWITCH_RE = re.compile(
    r'SWITCH cycle=(\d+) ticks=(\d+) hi=(\d+) commits=(\d+) '
    r'wptr=([0-9a-f]+) pc=([0-9a-f]+) fn=([0-9a-f]+) '
    r'op=([0-9a-f]+) a=([0-9a-f]+)')


def verilator_available():
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestTimerRate(unittest.TestCase):
    def _run(self, sync):
        # A tight loop whose body is multi-cycle (two `div`s per iteration):
        # the core is RUNNING, but commits are rare relative to reference
        # cycles, so the old per-site advance (commit/move/idle only) dropped
        # almost every external tick. With the centralised free-running
        # advance the hi clock tracks tick_i exactly.
        blob, _labels = assemble(
            '        ldc 123456789\n'
            'loop:   ldc 3\n'
            '        div\n'
            '        ldc 123456789\n'
            '        ldc 3\n'
            '        div\n'
            '        j loop\n')
        bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(bindir, exist_ok=True)
        bin_path = os.path.join(bindir, 'timer_rate.bin')
        with open(bin_path, 'wb') as f:
            f.write(blob)
        with open(bin_path + ".boot", "wb") as f:
            f.write(build_link_image(blob).stream)

        cmd = [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
               '--top', 'timer', '--prog', bin_path,
               '--entry', hex(ENTRY), '--cycles', str(CYCLES),
               '--tick-period', str(TICK_PERIOD)]
        if sync:
            cmd.append('--sync-tick')   # exercise the 2-FF CDC synchroniser
        cmd += ['--workdir', os.path.join(ROOT, 'sim', 'build',
                                          'timer_rate' + ('_sync' if sync else ''))]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')

        m = TIMER_RE.search(r.stdout)
        self.assertIsNotNone(m, f'no TIMER line in:\n{r.stdout}')
        cycles, ticks, hi, lo = (int(x) for x in m.groups())
        self.assertEqual(cycles, CYCLES)
        startup = re.search(r'BOOT cycles=(\d+) ticks=(\d+) hi=(\d+) lo=(\d+)', r.stdout)
        self.assertIsNotNone(startup, r.stdout)
        boot_cycles, boot_ticks, boot_hi, boot_lo = map(int, startup.groups())
        self.assertGreater(boot_ticks, 0)
        self.assertLessEqual(abs(boot_hi - boot_ticks), 2)
        self.assertEqual(ticks, (boot_cycles + CYCLES + TICK_PERIOD - 1) // TICK_PERIOD)

        exp_hi = (boot_cycles + cycles) / TICK_PERIOD
        exp_lo = (boot_cycles + cycles) / (64.0 * TICK_PERIOD)
        self.assertLessEqual(abs(hi - exp_hi), 2,
                             f'hi={hi} expected ~{exp_hi}')
        self.assertLessEqual(abs(lo - exp_lo), 2,
                             f'lo={lo} expected ~{exp_lo}')

    def test_hi_lo_advance_at_external_tick_rate(self):
        self._run(sync=False)

    def test_hi_lo_advance_with_sync_tick(self):
        self._run(sync=True)

    def test_low_process_slice_uses_external_ticks(self):
        # Bootstrap queues two LOW workers in distinct internal-RAM
        # workspaces, then stops. Worker one never blocks or yields: only
        # expiry of two 1024-tick slice periods can run worker two.
        # Equal instruction counts with very different divider latency
        # discriminate wall-clock accounting from commit accounting.
        build = subprocess.run([
            sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
            '--top', 'timer', '--build-only',
        ], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        # The timer top has a distinct object directory from tb_t425.
        # Reuse this one external-tick model for all four workload runs.
        exe = os.path.join(ROOT, 'obj', 't425_top_timer', 'timer_sim')
        observations = {}
        for workload, operation in [('register', 'rev'), ('divide', 'div')]:
            source = '''
                ldc first+0x80000070
                ldc 0x80000efc
                stnl 0
                ldc 0x80000f01
                runp
                ldc second+0x80000070
                ldc 0x80000dfc
                stnl 0
                ldc 0x80000e01
                runp
                stopp
first:          ldc 101
loop:           ldc 7
                ldc 3
                %s
                j loop
second:         ldc 202
second_loop:    j second_loop
''' % operation
            blob, labels = assemble(source)
            for period in (20, 25):
                with self.subTest(workload=workload, tick_period=period):
                    workdir = os.path.join(ROOT, 'sim', 'build',
                                           f'timer_slice_{workload}_{period}')
                    os.makedirs(workdir, exist_ok=True)
                    bin_path = os.path.join(workdir, 'workers.bin')
                    with open(bin_path, 'wb') as f:
                        f.write(blob)
                    with open(bin_path + ".boot", "wb") as f:
                        f.write(build_link_image(blob).stream)
                    result = subprocess.run([
                        exe, '--prog', bin_path, '--mem-base', hex(ENTRY),
                        '--entry', hex(ENTRY), '--cycles', str(4400 * period),
                        '--tick-period', str(period),
                    ], capture_output=True, text=True, cwd=ROOT)
                    # A broken harness/build is a failure, never a skip.
                    self.assertEqual(result.returncode, 0,
                                     result.stdout + result.stderr)
                    switches = [tuple(int(v, 10 if i < 4 else 16)
                                      for i, v in enumerate(match.groups()))
                                for match in SWITCH_RE.finditer(result.stdout)]
                    self.assertGreaterEqual(len(switches), 4, result.stdout)
                    first, second = switches[1:3]
                    self.assertEqual(first[4:],
                                     (0x80000f00, ENTRY + labels['first'],
                                      4, 101, 101))
                    self.assertEqual(second[4:],
                                     (0x80000e00, ENTRY + labels['second'],
                                      4, 202, 202))
                    # Allow setup and the next j/dispatch latency, but no
                    # early scheduling after merely 2048 fast instructions.
                    # Bootstrap consumes real wall time and some process
                    # slice time. Keep the absolute no-early-switch check,
                    # then measure a complete slice from a real redispatch.
                    startup = re.search(r'BOOT cycles=(\d+) ticks=(\d+)', result.stdout)
                    self.assertIsNotNone(startup, result.stdout)
                    boot_ticks = int(startup.group(2))
                    self.assertGreaterEqual(second[2], 2048)
                    self.assertLessEqual(second[2], boot_ticks + 2064)
                    third = switches[3]
                    self.assertEqual(third[4], 0x80000f00)
                    saves = [tuple(map(int, match.groups())) for match in re.finditer(
                        r'SLICE cycle=(\d+) ticks=(\d+) hi=(\d+) wptr=[0-9a-f]+ previous_jump_cycle=(\d+)', result.stdout)]
                    self.assertGreaterEqual(len(saves), 2, result.stdout)
                    # Count offered external pulses between public scheduler
                    # context saves, independently of timer-register readings
                    # and the next process's first instruction latency.
                    # The last ordinary j did not deschedule. Its accepted
                    # decode was at most one clock before its retirement (j
                    # costs one/two clocks in native/accurate mode). The first
                    # saturation therefore cannot predate that decode. The
                    # next saturation requires another 2048 physical ticks;
                    # an instruction that deferred the first save does not
                    # restart the free-running 1024-tick divider's phase.
                    previous_decode = saves[0][3] - 1
                    pulses_before_decode = (previous_decode + period - 1) // period
                    earliest_saturation_pulse = pulses_before_decode + 1
                    self.assertGreaterEqual(saves[1][1] - earliest_saturation_pulse, 2048)
                    self.assertLessEqual(saves[1][1] - saves[0][1], 2064)
                    for _, offered, observed, _ in saves:
                        self.assertEqual(observed, offered)
                    self.assertLessEqual(abs(second[1] - second[2]), 1)
                    observations[workload, period] = second
        for period in (20, 25):
            fast = observations['register', period]
            slow = observations['divide', period]
            self.assertLessEqual(abs(fast[2] - slow[2]), 8)
            self.assertGreater(fast[3], slow[3] * 2,
                               'workloads must have different commit rates')


if __name__ == '__main__':
    unittest.main()
