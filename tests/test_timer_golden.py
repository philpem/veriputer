"""Phase 3c gate: timer/ALT semantics in the golden model.

Golden-ONLY: the timer corpus (tests/timer/*.asm) runs on the golden model
and asserts on final memory + timer state. The RTL gains the timers in the
next tranche; until then tests/test_sim_t425.py skips timer_*.
"""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import Machine, NOT_PROCESS_P, TIME_SET_P  # noqa: E402
from tpasm import assemble                             # noqa: E402

STEPS_RE = re.compile(r';\s*steps=(\d+)')

MAIN_WPTR = 0x80001000          # boot workspace (slots live BELOW it)
TPTR0 = 0x80000024
TPTR1 = 0x80000028


def run_asm(stem, steps=None):
    """Assemble tests/timer/<stem>.asm and run it on the golden model."""
    path = os.path.join(ROOT, 'tests', 'timer', stem + '.asm')
    with open(path) as f:
        src = f.read()
    m = STEPS_RE.search(src)
    steps = steps or (int(m.group(1)) if m else 120)
    blob, _labels = assemble(src)
    mach = Machine(iptr=0x80000000, wptr=MAIN_WPTR,
                   ram_range=(0x80000000, 0x80001000))
    mach.mem.load(0x80000000, blob)
    mach.run(steps)
    return mach


class TestTimerGolden(unittest.TestCase):
    def test_ldtimer_and_sttimer(self):
        m = run_asm('timer_ldtimer')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 0)    # lo clock: 1 tick, no rollover yet
        self.assertEqual(m.rword(MAIN_WPTR - 12), 5)    # sttimer loaded 5 into lo
        self.assertTrue(m.halted)
        self.assertEqual(m.ClockReg, [10, 5])           # hi ticks 1/quantum, lo 1/64

    def test_tin_waits_and_fires(self):
        m = run_asm('timer_tin_wait')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 99)   # resumed after tin
        self.assertEqual(m.rword(MAIN_WPTR - 12), 11)   # lo clock at resume (deadline+1)
        self.assertTrue(m.halted)
        self.assertEqual(m.rword(TPTR1), NOT_PROCESS_P)  # queue drained
        self.assertEqual(m.rword(MAIN_WPTR - 32), TIME_SET_P)       # TLink (Wptr-16)
        self.assertFalse(m.TEnabled[0] or m.TEnabled[1])

    def test_tin_late_skips(self):
        m = run_asm('timer_tin_late')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 0xFFFFFFFC)  # A unchanged
        self.assertTrue(m.halted)
        self.assertEqual(m.rword(TPTR0), NOT_PROCESS_P)
        self.assertEqual(m.rword(TPTR1), NOT_PROCESS_P)

    def test_tin_preempt_boundary(self):
        m = run_asm('timer_tin_preempt')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 99)       # child slot0 (ws = Wptr+32)
        self.assertEqual(m.rword(MAIN_WPTR - 48), 1)        # main slot0
        self.assertFalse(m.halted)                      # main still spinning
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])
        self.assertEqual(m.rword(TPTR0), NOT_PROCESS_P)  # child dequeued

    def test_alt_skip_selected(self):
        m = run_asm('timer_alt_skip')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 42)
        self.assertTrue(m.halted)

    def test_alt_timer_fires(self):
        m = run_asm('timer_alt_timer')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 42)
        self.assertTrue(m.halted)
        self.assertEqual(m.rword(TPTR1), NOT_PROCESS_P)
        self.assertEqual(m.rword(MAIN_WPTR - 32), TIME_SET_P)


if __name__ == '__main__':
    unittest.main()
