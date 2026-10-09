"""Phase 6 gate: T425 32-bit completions + debugger ops (golden model).

Golden-only semantics checks for the ops whose effect is not fully captured
by a trace record (break context swap, timer-interrupt gating). The
encoding and stack effect of every new op are also exercised end-to-end by
the trace-diff corpus in tests/asm/sec_t425_extra.asm and sec_debug.asm.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (  # noqa: E402
    Machine, MEM_START, NOT_PROCESS_P, WAITING_P,
    IPTR_S, POINTER_S, TLINK_S, TIME_S,
)

TPTR0 = 0x80000024
MAIN_WPTR = 0x80001000


class TestStackCompletions(unittest.TestCase):
    def machine(self):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000))

    def test_dup(self):
        m = self.machine()
        m.A, m.B, m.C = 7, 5, 3
        m._op_dup()
        self.assertEqual((m.A, m.B, m.C), (7, 7, 5))

    def test_pop_rotates_old_A_into_C(self):
        m = self.machine()
        m.A, m.B, m.C = 9, 8, 7
        m._op_pop()
        self.assertEqual((m.A, m.B, m.C), (8, 7, 9))

    def test_wsubdb(self):
        m = self.machine()
        m.A, m.B, m.C = 2, 3, 0xBEEF
        m._op_wsubdb()
        self.assertEqual(m.A, 2 + 8 * 3)
        self.assertEqual(m.B, 0xBEEF)

    def test_testpranal_pushes_false_without_analyse(self):
        m = self.machine()
        m.A, m.B, m.C = 0xAA, 0xBB, 0xCC
        m._op_testpranal()
        self.assertEqual((m.A, m.B, m.C), (0, 0xAA, 0xBB))

    def test_saveh_savel_write_queue_registers(self):
        m = self.machine()
        m.FptrReg = [0x1111, 0x3333]
        m.BptrReg = [0x2222, 0x4444]
        m.A, m.B, m.C = 0x80000F00, 0x55, 0x66
        m._op_saveh()
        self.assertEqual(m.rword(0x80000F00), 0x1111)
        self.assertEqual(m.rword(0x80000F04), 0x2222)
        self.assertEqual((m.A, m.B), (0x55, 0x66))   # A:=B, B:=C
        m.A, m.B, m.C = 0x80000F00, 0x55, 0x66
        m._op_savel()
        self.assertEqual(m.rword(0x80000F00), 0x3333)
        self.assertEqual(m.rword(0x80000F04), 0x4444)

    def test_j0break_flag_ops(self):
        m = self.machine()
        m.A, m.B, m.C = 0xAA, 0xBB, 0xCC
        m._op_setj0break()
        self.assertTrue(m.j0break)
        m._op_testj0break()
        self.assertEqual((m.A, m.B, m.C), (1, 0xAA, 0xBB))
        m._op_clrj0break()
        m._op_testj0break()
        self.assertEqual(m.A, 0)


class TestBreakSwap(unittest.TestCase):
    def machine(self):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000))

    def test_break_swap_low_priority(self):
        m = self.machine()
        m._update_wdesc(MAIN_WPTR | 1)          # low priority
        m.wword(MEM_START + 8, 0x80000F00)      # saved WPtr (low)
        m.wword(MEM_START + 12, 0x80000070)     # saved IPtr (low)
        m.Iptr = 0x800000AB
        m._break_swap()
        self.assertEqual(m.Wptr, 0x80000F00)
        self.assertEqual(m.Priority, 1)
        self.assertEqual(m.Iptr, 0x80000070)
        self.assertEqual(m.rword(MEM_START + 8), MAIN_WPTR)
        self.assertEqual(m.rword(MEM_START + 12), 0x800000AB)

    def test_break_swap_high_priority(self):
        m = self.machine()
        m._update_wdesc(MAIN_WPTR & ~1)         # high priority
        m.wword(MEM_START + 0, 0x80000F00)      # saved WPtr (high)
        m.wword(MEM_START + 4, 0x80000070)      # saved IPtr (high)
        m.Iptr = 0x800000CD
        m._break_swap()
        self.assertEqual(m.Wptr, 0x80000F00)
        self.assertEqual(m.Priority, 0)
        self.assertEqual(m.Iptr, 0x80000070)
        self.assertEqual(m.rword(MEM_START + 0), MAIN_WPTR)
        self.assertEqual(m.rword(MEM_START + 4), 0x800000CD)

    def test_j0_break_only_when_flag_set(self):
        m = self.machine()
        m._update_wdesc(MAIN_WPTR | 1)
        m.wword(MEM_START + 8, 0x80000F00)
        m.wword(MEM_START + 12, 0x80000070)
        # flag clear: a plain jump 0 (which may timeslice) does not swap
        m._op_clrj0break()
        m.Iptr = 0x80000070
        m._direct(0x0, 0)
        self.assertEqual(m.Wptr, MAIN_WPTR)
        # flag set: jump 0 swaps context
        m._op_setj0break()
        m._direct(0x0, 0)
        self.assertEqual(m.Wptr, 0x80000F00)
        self.assertEqual(m.Iptr, 0x80000070)


class TestTimerInterruptEnable(unittest.TestCase):
    def _arm_due_timer(self, m):
        """Put one low-priority-queue node on TPtr[0] with deadline 0,
        clock already past it, and the machine idle."""
        front = 0x80000F00
        m.wword(TPTR0, front)
        m.wword(front + 4 * TLINK_S, NOT_PROCESS_P)
        m.wword(front + 4 * IPTR_S, 0x80000070)
        m.wword(front + 4 * POINTER_S, WAITING_P)
        m.wword(front + 4 * TIME_S, 0)
        m._update_wdesc(NOT_PROCESS_P | 1)       # idle, low priority
        m.TEnabled[0] = True
        m.TNextReg[0] = 0
        m.ClockReg[0] = 10
        return front

    def test_timerdisableh_gates_firing(self):
        m = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                    ram_range=(0x80000000, 0x80001000))
        front = self._arm_due_timer(m)
        m.TimerIntEnabled[0] = False
        m._op_timerdisableh()
        m.step()
        self.assertEqual(m.rword(TPTR0), front)   # still queued, not fired
        self.assertTrue(m.TEnabled[0])
        m._op_timerenableh()
        m.step()
        self.assertEqual(m.rword(TPTR0), NOT_PROCESS_P)   # fired after enable


if __name__ == '__main__':
    unittest.main()
