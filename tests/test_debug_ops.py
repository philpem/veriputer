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
    IPTR_S, POINTER_S, TLINK_S, TIME_S, ROM_ENTRY,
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


class TestUndocumentedRegisterTests(unittest.TestCase):
    """Harriman, Transputer Instruction Set Appendix (Nov 1988), section 4/6.
    The load forms rotate the stack and push the internal register; the store
    forms write A into the register and pop (C unchanged)."""

    def machine(self, **kw):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000), **kw)

    def test_dreg_roundtrip(self):
        m = self.machine()
        m.A, m.B, m.C = 0x11, 0x22, 0x33
        m._op_teststd()                          # Dreg:=A; A:=B, B:=C
        self.assertEqual(m.Dreg, 0x11)
        self.assertEqual((m.A, m.B, m.C), (0x22, 0x33, 0x33))   # C unchanged
        m.A, m.B, m.C = 1, 2, 3
        m._op_testldd()                          # C:=B, B:=A, A:=Dreg
        self.assertEqual((m.A, m.B, m.C), (0x11, 1, 2))

    def test_ereg_roundtrip(self):
        m = self.machine()
        m.A, m.B, m.C = 0x44, 0x55, 0x66
        m._op_testste()
        self.assertEqual(m.Ereg, 0x44)
        self.assertEqual((m.A, m.B), (0x55, 0x66))
        m.A, m.B, m.C = 7, 8, 9
        m._op_testlde()
        self.assertEqual((m.A, m.B, m.C), (0x44, 7, 8))

    def test_statusreg_roundtrip(self):
        m = self.machine()
        m.A, m.B, m.C = 0x100, 0x55, 0x66
        m._op_teststs()
        self.assertEqual(m.StatusReg, 0x100)
        self.assertEqual((m.A, m.B), (0x55, 0x66))
        m.A, m.B, m.C = 7, 8, 9
        m._op_testlds()
        self.assertEqual((m.A, m.B, m.C), (0x100, 7, 8))

    def test_testhardchan_push_pop(self):
        m = self.machine()
        ch = m.engine.chans[4]                   # Link0 In (#80000010)
        self.assertEqual((ch.cnt, ch.ptr, ch.dbuff), (0, 0, 0))
        popped = []
        for val in (0xAA, 0xBB, 0xCC, 0xDD):
            m.A, m.B, m.C = 0x80000010, val, 0xCC00
            m._op_testhardchan()
            popped.append(m.A)
            self.assertEqual(m.B, 0xCC00)        # B := C
        # old DBuff pops out on the 4th push (Count/Ptr/DBuff = DD/CC/BB)
        self.assertEqual(popped, [0, 0, 0, 0xAA])
        self.assertEqual((ch.cnt, ch.ptr, ch.dbuff), (0xDD, 0xCC, 0xBB))

    def test_include_test_ops_disabled_is_unimplemented(self):
        m = self.machine(include_test_ops=False)
        for op in (0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D):
            with self.assertRaises(NotImplementedError):
                m._secondary(op)
        # testpranal is documented and stays unconditional
        m.A = m.B = m.C = 0
        m._secondary(0x2A)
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


class TestT800Ops(unittest.TestCase):
    """ACWG "additional instructions on IMS T800" (D.5.1/F.4), gated by
    INCLUDE_T800_OPS (golden default off). Known-value checks; the RTL-vs-
    golden trace diff lives in tests/asm/sec_t800_alu.asm."""

    def machine(self, t800=True):
        return Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                       ram_range=(0x80000000, 0x80001000),
                       include_t800_ops=t800)

    def test_gate_default_off(self):
        m = self.machine(t800=False)
        m.A, m.B, m.C = 7, 5, 3
        with self.assertRaises(NotImplementedError):
            m._secondary(0x5A)          # dup
        with self.assertRaises(NotImplementedError):
            m._secondary(0x74)          # crcword

    def test_pop_ungated(self):
        # pop is a T425 instruction, not part of the T800 group.
        m = self.machine(t800=False)
        m.A, m.B, m.C = 9, 8, 7
        m._secondary(0x79)
        self.assertEqual((m.A, m.B, m.C), (8, 7, 9))

    def test_dup(self):
        m = self.machine()
        m.A, m.B, m.C = 7, 5, 3
        m._op_dup()
        self.assertEqual((m.A, m.B, m.C), (7, 7, 5))

    def test_wsubdb(self):
        m = self.machine()
        m.A, m.B, m.C = 2, 3, 0xBEEF
        m._op_wsubdb()
        self.assertEqual(m.A, 2 + 8 * 3)
        self.assertEqual(m.B, 0xBEEF)

    def test_bitcnt(self):
        m = self.machine()
        m.A, m.B, m.C = 0xF0F0, 100, 0x2222
        m._op_bitcnt()
        self.assertEqual(m.A, 108)
        self.assertEqual(m.B, 0x2222)       # B := C
        self.assertEqual(m.C, 0x2222)       # C unchanged

    def test_bitrevword(self):
        m = self.machine()
        m.A, m.B, m.C = 0x12345678, 5, 6
        m._op_bitrevword()
        self.assertEqual(m.A, 0x1E6A2C48)   # B/C unchanged
        self.assertEqual((m.B, m.C), (5, 6))

    def test_bitrevnbits(self):
        m = self.machine()
        m.A, m.B, m.C = 11, 0x12345678, 0x3333
        m._op_bitrevnbits()
        # reverse32(0x12345678) = 0x1E6A2C48, >> (32-11) = 0xF3
        self.assertEqual(m.A, 0xF3)
        self.assertEqual(m.B, 0x3333)       # B := C

    def test_bitrevnbits_zero(self):
        m = self.machine()
        m.A, m.B, m.C = 0, 0x12345678, 0x3333
        m._op_bitrevnbits()
        self.assertEqual(m.A, 0)

    def test_crcword(self):
        m = self.machine()
        m.A, m.B, m.C = 0x12345678, 0, 0x04C11DB7
        m._op_crcword()
        self.assertEqual(m.A, 0x12345678)   # CRC (independently recomputed)
        self.assertEqual(m.B, 0x04C11DB7)   # B := generator
        self.assertEqual(m.C, m.A)          # C := CRC (from github:pahihu/t4)

    def test_crcbyte_uses_top_byte(self):
        m = self.machine()
        m.A, m.B, m.C = 0xAB000000, 0, 0x04C11DB7
        m._op_crcbyte()
        self.assertEqual(m.A, 0xAB)

    # -- 2D block move -----------------------------------------------------
    def _src(self, m, S, bytes_):
        for i, b in enumerate(bytes_):
            m.mem.w8(S + i, b)

    def test_move2dinit_workspace(self):
        m = self.machine()
        m.Priority = 1
        m.A, m.B, m.C = 2, 0x11, 0x22
        m._op_move2dinit()
        self.assertEqual(m.rword(0x80000058), 2)
        self.assertEqual(m.rword(0x8000005C), 0x11)
        self.assertEqual(m.rword(0x80000060), 0x22)

    def test_move2dall(self):
        m = self.machine()
        m.Priority = 1
        S, D = 0x80000200, 0x80000300
        self._src(m, S, [1, 2, 3, 4, 5, 6, 7, 8])
        m.A, m.B, m.C = 2, 4, 4           # 2 rows, stride 4, stride 4
        m._op_move2dinit()
        m.A, m.B, m.C = 3, D, S           # width 3
        m._op_move2dall()
        self.assertEqual([m.mem.r8(D + i) for i in range(8)],
                         [1, 2, 3, 0, 5, 6, 7, 0])
        self.assertFalse(m.StatusReg & 0x200)

    def test_move2dnonzero_and_zero(self):
        m = self.machine()
        m.Priority = 1
        S, D = 0x80000200, 0x80000300
        for variant, expect in (('move2dnonzero', [0xFF, 2, 0xFF, 4]),
                                ('move2dzero', [0, 0xFF, 0, 0xFF])):
            self._src(m, S, [0, 2, 0, 4])
            for i in range(4):
                m.mem.w8(D + i, 0xFF)
            m.A, m.B, m.C = 1, 4, 4
            m._op_move2dinit()
            m.A, m.B, m.C = 4, D, S
            getattr(m, '_op_' + variant)()
            self.assertEqual([m.mem.r8(D + i) for i in range(4)], expect,
                             variant)

    def test_move2d_no_effect_when_zero_or_negative(self):
        m = self.machine()
        m.Priority = 1
        S, D = 0x80000200, 0x80000300
        self._src(m, S, [9, 9, 9, 9])
        for width, rows in ((0, 2), (2, 0), (-1, 2), (2, -1)):
            m.A, m.B, m.C = rows, 4, 4
            m._op_move2dinit()
            m.A, m.B, m.C = width, D, S
            m._op_move2dall()
            self.assertFalse(m.StatusReg & 0x200)
            self.assertEqual(m.mem.r8(D), 0)    # untouched

    def test_move2d_suspend_and_resume(self):
        m = self.machine()
        m.Priority = 1
        S, D = 0x80000200, 0x80000300
        self._src(m, S, [1, 2, 3, 4, 5, 6, 7, 8])
        # hi-priority timer due -> the move suspends before its first byte
        m.TEnabled[0] = True
        m.TimerIntEnabled[0] = True
        m.TNextReg[0] = 0
        m.ClockReg[0] = 5
        m.A, m.B, m.C = 2, 4, 4
        m._op_move2dinit()
        m.A, m.B, m.C = 3, D, S
        m._op_move2dall()
        self.assertTrue(m.StatusReg & 0x200)        # MOVE2D set, suspended
        self.assertEqual(m.mem.r8(D), 0)            # nothing copied yet
        m._save_registers(True)                     # journal the cursor
        m.m2d_src = m.m2d_dst = m.m2d_rows = m.m2d_col = 0xDEAD
        m._restore_registers()                      # another process ran
        m.TEnabled[0] = False                        # timer no longer due
        m._move2d_run()
        self.assertFalse(m.StatusReg & 0x200)
        self.assertEqual([m.mem.r8(D + i) for i in range(8)],
                         [1, 2, 3, 0, 5, 6, 7, 0])


class TestXwordCword(unittest.TestCase):
    """xword (0x3A) / cword (0x56) corrected semantics (t414b.occ 1765-1790;
    FINDINGS F2/F61). Xword extends a part-word sign bit; cword checks range."""

    def machine(self):
        return Machine(iptr=0x80000070, wptr=0x80001000,
                       ram_range=(0x80000000, 0x80001000))

    def test_xword_below(self):
        m = self.machine()
        m.A, m.B, m.C = 8, 3, 0x1234
        m._op_xword()
        self.assertEqual((m.A, m.B), (3, 0x1234))

    def test_xword_sign_bit_extends(self):
        m = self.machine()
        m.A, m.B, m.C = 8, 9, 0x1234
        m._op_xword()
        self.assertEqual(m.A, 0xfffffff9)

    def test_cword_in_range_ok(self):
        m = self.machine()
        m.A, m.B, m.C = 10, 5, 0x5678
        m._op_cword()
        self.assertFalse(m.error)
        self.assertEqual((m.A, m.B), (5, 0x5678))

    def test_cword_out_of_range_errors(self):
        m = self.machine()
        m.A, m.B, m.C = 10, 15, 0x5678
        m._op_cword()
        self.assertTrue(m.error)

    def test_cword_negative_negative(self):
        m = self.machine()
        m.A, m.B, m.C = 0xFFFFFFF6, 0xFFFFFFFF, 0x1   # |A| = 10, B = -1
        m._op_cword()
        self.assertFalse(m.error)


class TestStart(unittest.TestCase):
    """START (0x1FF): bootstrap handoff (Harriman appendix, section 6).
    Preserves caller context and flags without clearing RAM/register banks. The
    corpus tests/asm/sec_start.asm trace-diffs the full reboot against the
    RTL; here the individual state resets are checked directly."""

    def machine(self, **kw):
        return Machine(iptr=0x80000070, wptr=0x80001000,
                       ram_range=(0x80000000, 0x80001000), **kw)

    def test_start_restores_entry_and_workspace(self):
        m = self.machine()
        # Legacy file-image abstraction enters its loaded image immediately;
        # explicit host-bootstrap polling is covered by test_tvs2_start.
        self.assertFalse(m.bootstrap_polling)
        # START clears service state while preserving documented status flags.
        m.FptrReg = [0x1111, 0x2222]
        m.BptrReg = [0x3333, 0x4444]
        m.StatusReg = 0x80000080
        m.TEnabled = [True, True]
        m.TNextReg = [123, 456]
        m.ClockReg = [7, 8]
        m._phase = 5
        m.SliceCount = 3
        m._slice_ticks = 99
        m.Iptr = 0xDEADBEEF
        m.A, m.B, m.C = 1, 2, 3
        m._op_start()
        self.assertEqual(m.Iptr, 0x80000070)           # entry restored
        self.assertEqual(m.Wptr, 0x80001000)           # workspace restored
        self.assertEqual(m.Priority, 1)                # low priority
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])
        self.assertEqual(m.BptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])
        self.assertEqual(m.StatusReg, 0x80000080)
        self.assertEqual(m.TEnabled, [False, False])
        self.assertEqual(m.TNextReg, [0, 0])
        self.assertEqual(m.ClockReg, [0, 0])
        self.assertEqual(m._phase, 0)
        self.assertEqual(m.SliceCount, 0)
        self.assertEqual(m._slice_ticks, 0)
        # The handoff transfers the caller context; the saved trace is the
        # pre-bootstrap register state (Harriman appendix, section 6).
        self.assertEqual((m.A, m.B, m.C), (0xDEADBEEF, 0x80001001, 0x80000010))
        self.assertEqual(m._start_trace, (1, 2, 3, 0x80001000))

    def test_start_bootfromrom_entry(self):
        m = self.machine(bootfromrom=True)
        m._op_start()
        self.assertEqual(m.Iptr, ROM_ENTRY)
        self.assertEqual(m.Wptr, MEM_START)
        self.assertEqual(m.Priority, 1)


if __name__ == '__main__':
    unittest.main()
