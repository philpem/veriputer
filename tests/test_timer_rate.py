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

TICK_PERIOD = 20
CYCLES = 4000
ENTRY = 0x80000070
TIMER_RE = re.compile(
    r'TIMER cycles=(\d+) ticks=(\d+) hi=(\d+) lo=(\d+)')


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
        self.assertEqual(ticks, (CYCLES + TICK_PERIOD - 1) // TICK_PERIOD)

        exp_hi = cycles / TICK_PERIOD
        exp_lo = cycles / (64.0 * TICK_PERIOD)
        self.assertLessEqual(abs(hi - exp_hi), 2,
                             f'hi={hi} expected ~{exp_hi}')
        self.assertLessEqual(abs(lo - exp_lo), 2,
                             f'lo={lo} expected ~{exp_lo}')

    def test_hi_lo_advance_at_external_tick_rate(self):
        self._run(sync=False)

    def test_hi_lo_advance_with_sync_tick(self):
        self._run(sync=True)


if __name__ == '__main__':
    unittest.main()
