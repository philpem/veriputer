"""Golden-only: T425 SliceCount timeslicing (github:pahihu/t4 D_check).

The RTL/golden trace corpora (tests/asm/timeslice_{j,lend,link}.asm) prove
RTL==golden end to end; these unit tests pin the model semantics directly:
the 1024-tick divider, the saturation at 2, high-priority immunity, and the
`lend` loop-continue-only rule.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (  # noqa: E402
    Machine, F, NOT_PROCESS_P, IPTR_S, LINK_S, GOTO_SNP_BIT,
)

MAIN_WPTR = 0x80001000


class TestSliceCountDivider(unittest.TestCase):
    def machine(self):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000))

    def test_increments_every_1024_ticks_and_saturates(self):
        m = self.machine()
        self.assertEqual(m.SliceCount, 0)
        for _ in range(1023):
            m._tick_clocks()
        self.assertEqual(m.SliceCount, 0)       # 1023 ticks: not yet
        m._tick_clocks()
        self.assertEqual(m.SliceCount, 1)       # 1024th tick
        for _ in range(1023):
            m._tick_clocks()
        self.assertEqual(m.SliceCount, 1)       # 2047 ticks
        m._tick_clocks()
        self.assertEqual(m.SliceCount, 2)       # 2048 ticks
        for _ in range(3000):
            m._tick_clocks()
        self.assertEqual(m.SliceCount, 2)       # saturates

    def test_divider_keeps_running_after_a_fire(self):
        # pahihu keeps the count3 remainder: firing resets SliceCount but the
        # tick divider continues from where it was.
        m = self.machine()
        for _ in range(2048):
            m._tick_clocks()
        self.assertEqual(m.SliceCount, 2)
        m.Wptr = MAIN_WPTR
        m.Iptr = 0x80000070
        m._timeslice()
        self.assertEqual(m.SliceCount, 0)
        for _ in range(1024):
            m._tick_clocks()
        self.assertEqual(m.SliceCount, 1)       # only the remainder matters


class TestTimesliceOnJump(unittest.TestCase):
    def machine(self):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000))

    def test_low_priority_j_requeues(self):
        m = self.machine()
        m.Priority = 1
        m.SliceCount = 2
        m.Iptr = 0x80000080
        # a process already on the low queue so the enqueue link is written
        m.FptrReg[1] = 0x80000F00
        m.BptrReg[1] = 0x80000F00
        m._writes = []
        m._direct(F['j'], -0x10)          # Iptr := 0x80000070
        self.assertEqual(m.Iptr, 0x80000070)
        self.assertEqual(m.SliceCount, 0)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        # Iptr.s saved, then the enqueue link write, in that order
        self.assertEqual(m._writes[0][0], (MAIN_WPTR + 4 * IPTR_S) & 0xFFFFFFFF)
        self.assertEqual(m._writes[0][2], 0x80000070)
        self.assertEqual(m._writes[1][0], (0x80000F00 + 4 * LINK_S) & 0xFFFFFFFF)
        self.assertEqual(m._writes[1][2], MAIN_WPTR)
        self.assertEqual(m.BptrReg[1], MAIN_WPTR)   # appended at the back

    def test_high_priority_j_never_timeslices(self):
        m = self.machine()
        m.Priority = 0
        m.SliceCount = 2
        m.Iptr = 0x80000080
        m._writes = []
        m._direct(F['j'], -0x10)
        self.assertEqual(m.Iptr, 0x80000070)
        self.assertFalse(m.StatusReg & GOTO_SNP_BIT)
        self.assertEqual(m._writes, [])             # no Iptr.s write
        self.assertEqual(m.SliceCount, 2)           # untouched
        self.assertEqual(m.FptrReg[1], NOT_PROCESS_P)


class TestTimesliceOnLend(unittest.TestCase):
    def machine(self):
        m = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                    ram_range=(0x80000000, 0x80001000))
        m.Priority = 1
        m.SliceCount = 2
        return m

    def test_loop_continue_lend_timeslices(self):
        m = self.machine()
        m.B = 0x80000F00
        m.A = 8
        m.Iptr = 0x80000080
        m.wword(m.B + 4, 2)              # count > 1: continue
        m.wword(m.B, 0x1234)             # record Iptr
        m._writes = []
        m._op_lend()
        self.assertEqual(m.Iptr, 0x80000080 - 8)
        self.assertEqual(m.SliceCount, 0)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        # writes: count decrement, record-Iptr+1, then the saved Iptr.s
        self.assertEqual(m._writes[0][0], (m.B + 4) & 0xFFFFFFFF)
        self.assertEqual(m._writes[0][2], 1)
        self.assertEqual(m._writes[1][0], m.B & 0xFFFFFFFF)
        self.assertEqual(m._writes[1][2], 0x1235)
        self.assertEqual(m._writes[2][0], (MAIN_WPTR + 4 * IPTR_S) & 0xFFFFFFFF)
        self.assertEqual(m._writes[2][2], 0x80000080 - 8)

    def test_loop_finished_lend_does_not_timeslice(self):
        m = self.machine()
        m.B = 0x80000F00
        m.A = 8
        m.Iptr = 0x80000080
        m.wword(m.B + 4, 1)              # count == 1: loop finishes
        m._writes = []
        m._op_lend()
        self.assertEqual(m.Iptr, 0x80000080)        # fall through
        self.assertFalse(m.StatusReg & GOTO_SNP_BIT)
        self.assertEqual(m.SliceCount, 2)           # untouched
        # only the count decrement is written; no Iptr.s save
        self.assertEqual([w[0] for w in m._writes], [(m.B + 4) & 0xFFFFFFFF])


if __name__ == '__main__':
    unittest.main()
