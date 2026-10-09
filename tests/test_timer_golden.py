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

from golden import (Machine, NOT_PROCESS_P, TIME_SET_P, TIME_NOT_SET_P,  # noqa: E402
                    TLINK_S, TIME_S)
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
    mach = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                   ram_range=(0x80000000, 0x80001000))
    mach.mem.load(0x80000070, blob)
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

    def test_dist_queued_guard(self):
        # dist against a guard still linked in the timer queue: main is woken
        # by a channel while its timer node is queued, then unlinks it.
        m = run_asm('timer_dist_queued')
        base = MAIN_WPTR - 4 * 4            # main workspace after ajw -4
        self.assertEqual(m.rword(base), 77)
        self.assertEqual(m.rword(base + 4 * TLINK_S), TIME_NOT_SET_P)
        self.assertEqual(m.rword(TPTR1), NOT_PROCESS_P)
        self.assertTrue(m.halted)

    def test_dist_queued_guard_midwalk(self):
        # DeleteMiddleStep: Wptr is not the queue head, so the walk steps
        # past the first node before unlinking. Seed a two-node queue
        # directly (head -> nodeA -> Wptr), then dist.
        m = Machine()
        m.Priority = 1
        m.Wptr = 0x80000F00
        m.WdescReg = m.Wptr | 1
        node_a = 0x80000E00
        m.wword(TPTR1, node_a)
        m.wword(node_a + 4 * TLINK_S, m.Wptr)
        m.wword(m.Wptr + 4 * TLINK_S, NOT_PROCESS_P)
        m.wword(node_a + 4 * TIME_S, 0x1234)
        m.TEnabled[1] = True
        m.TNextReg[1] = 0x1234
        m.B = 1                                 # enabled flag
        m._op_dist()
        self.assertEqual(m.A, 0)                # dist returns FALSE
        self.assertEqual(m.B, node_a)           # B := new head
        self.assertEqual(m.C, NOT_PROCESS_P)    # C := Wptr's successor
        self.assertEqual(m.rword(TPTR1), node_a)
        self.assertEqual(m.rword(node_a + 4 * TLINK_S), NOT_PROCESS_P)
        self.assertEqual(m.rword(m.Wptr + 4 * TLINK_S), TIME_NOT_SET_P)
        self.assertTrue(m.TEnabled[1])
        self.assertEqual(m.TNextReg[1], 0x1234)

    def test_move_preempted_and_resumed(self):
        # A hi-priority timer expiring during a low-priority `move` suspends
        # the copy (MoveBit), the child runs, and the move resumes from the
        # journalled cursor.
        m = run_asm('timer_move_preempt')
        self.assertTrue(m.halted)
        self.assertEqual(m.rword(0x80000E00), 99)         # child ran mid-move
        for j in range(8):
            self.assertEqual(m.rword(0x80000D00 + 4 * j),
                             m.rword(0x80000C00 + 4 * j))
        self.assertEqual(m.rword(MAIN_WPTR - 64), 77)     # main slot0 (ajw -16)
        move_recs = [r for r in m.trace if r['op'] == 0x4A]
        self.assertEqual(len(move_recs), 1)               # one move record
        self.assertLess(len(move_recs[0]['writes']), 32)  # suspended mid-copy

    def test_alt_timer_fires(self):
        m = run_asm('timer_alt_timer')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 42)
        self.assertTrue(m.halted)
        self.assertEqual(m.rword(TPTR1), NOT_PROCESS_P)
        self.assertEqual(m.rword(MAIN_WPTR - 32), TIME_SET_P)


if __name__ == '__main__':
    unittest.main()
