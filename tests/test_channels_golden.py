"""Phase 4a gate: channel semantics in the golden model.

Unit-style: seed RAM/workspaces directly, preset A/B/C, invoke secondary
ops via _secondary(). Each test mirrors one t414b.occ Input/Output path;
expected values come from the microcode (see FINDINGS notes in PLAN.md).

Golden-ONLY for now: RTL gains channel ops in the same phase; the asm
corpus (tests/channels/) is the trace-equivalence gate.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (Machine, NOT_PROCESS_P, ENABLING_P, WAITING_P,  # noqa: E402
                    READY_P, GOTO_SNP_BIT, STATE_S, POINTER_S, IPTR_S)

MIN_INT = 0x80000000
M32 = 0xFFFFFFFF

CHAN = 0x400             # channel word
WS_A = 0x100             # first participant workspace (bit0=0: high pri)
WS_B = 0x200             # second participant workspace
BUF_A = 0x500
BUF_B = 0x600


def fresh(priority=0):
    """Machine with a clean channel word; priority 0 = high (enqueue path)."""
    m = Machine()
    m.Priority = priority
    m.wword(CHAN, NOT_PROCESS_P)
    return m


def set_proc(m, wptr, a=0, b=0, c=0):
    """Make wptr the running process (bit0 = priority), preset the stack."""
    m.Wptr = wptr & M32
    m.WdescReg = (wptr | (wptr & 1)) & M32
    m.A, m.B, m.C = a & M32, b & M32, c & M32


def seed_parked(m, chan, wdesc, ptr):
    """A process already parked on chan (as SaveRegsPendingSoftIO leaves it)."""
    m.wword(chan, wdesc)
    peer = wdesc & 0xFFFFFFFE
    m.wword(peer + 4 * POINTER_S, ptr)


class TestInput(unittest.TestCase):
    def test_park(self):
        m = fresh()
        set_proc(m, WS_A, a=8, b=CHAN, c=BUF_A)
        m.Iptr = 0x1234
        m._secondary(0x07)                      # in
        self.assertEqual(m.rword(CHAN), WS_A | 0)      # Wdesc (hi pri)
        self.assertEqual(m.rword(WS_A + 4 * IPTR_S), 0x1234)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), BUF_A)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        # no separate State.s write: State.s IS Pointer.s (-3, same slot)

    def test_second_arrival_copies_and_wakes(self):
        m = fresh(priority=0)                   # machine high: enqueue peer
        m.wword(BUF_A, 0x11223344)
        m.wword(BUF_A + 4, 0x55667788)
        seed_parked(m, CHAN, WS_A, BUF_A)       # inputter parked, buf A
        set_proc(m, WS_B, a=8, b=CHAN, c=BUF_B)
        m._secondary(0x07)                      # in: second arrival
        self.assertEqual(m.rword(BUF_B), 0x11223344)
        self.assertEqual(m.rword(BUF_B + 4), 0x55667788)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)
        self.assertEqual(m.FptrReg[0], WS_A)    # waiter re-queued
        self.assertEqual(m.B, BUF_B)            # .occ: Breg := Creg
        self.assertEqual(m.C, BUF_A)            # .occ: Creg := sourcePtr
        self.assertFalse(m.StatusReg & GOTO_SNP_BIT)

    def test_second_arrival_high_pri_preempts_inline(self):
        m = fresh(priority=1)                   # machine LOW (fresh default)
        m.wword(BUF_A, 0xCAFEBABE)
        seed_parked(m, CHAN, WS_A, BUF_A)
        set_proc(m, WS_B, a=4, b=CHAN, c=BUF_B)
        m._secondary(0x07)
        self.assertEqual(m.rword(BUF_B), 0xCAFEBABE)
        self.assertEqual(m.Wptr, WS_A)          # Run() preempted inline
        self.assertEqual(m.FptrReg[0], NOT_PROCESS_P)

    def test_unaligned_odd_length(self):
        m = fresh()
        src = 0x703
        for i, byte in enumerate(b'hello, unaligned world!'):
            m.mem.load(src + i, bytes([byte]))
        seed_parked(m, CHAN, WS_A, src)
        set_proc(m, WS_B, a=13, b=CHAN, c=BUF_B + 1)  # both offsets odd
        m._secondary(0x07)
        got = bytes(m.mem.r8(BUF_B + 1 + i) for i in range(13))
        self.assertEqual(got, b'hello, unalig')

    def test_zero_length(self):
        m = fresh()
        seed_parked(m, CHAN, WS_A, BUF_A)
        set_proc(m, WS_B, a=0, b=CHAN, c=BUF_B)
        m._secondary(0x07)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)
        self.assertEqual(m.FptrReg[0], WS_A)


class TestOutput(unittest.TestCase):
    def test_park(self):
        m = fresh()
        set_proc(m, WS_A, a=8, b=CHAN, c=BUF_A)
        m.Iptr = 0x4321
        m._secondary(0x0B)                      # out
        self.assertEqual(m.rword(CHAN), WS_A)
        self.assertEqual(m.rword(WS_A + 4 * IPTR_S), 0x4321)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), BUF_A)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)

    def test_second_arrival_copies_and_wakes(self):
        m = fresh(priority=0)
        m.wword(BUF_B, 0xDEADBEEF)              # outputter's data (its C=BUF_B)
        m.wword(BUF_B + 4, 0x0BADF00D)
        seed_parked(m, CHAN, WS_A, BUF_A)       # plain inputter parked
        set_proc(m, WS_B, a=8, b=CHAN, c=BUF_B)
        m._secondary(0x0B)                      # out: second arrival
        self.assertEqual(m.rword(BUF_A), 0xDEADBEEF)
        self.assertEqual(m.rword(BUF_A + 4), 0x0BADF00D)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)
        self.assertEqual(m.FptrReg[0], WS_A)
        self.assertEqual(m.B, BUF_A)            # .occ: Breg := destPtr
        self.assertEqual(m.C, BUF_B)            # C unchanged on output path
        self.assertFalse(m.StatusReg & GOTO_SNP_BIT)

    def test_interlock_enabling(self):
        m = fresh()
        m.wword(WS_A + 4 * POINTER_S, ENABLING_P)     # ALT not yet at altwt
        m.wword(CHAN, WS_A)
        set_proc(m, WS_B, a=4, b=CHAN, c=BUF_B)
        m.Iptr = 0x9999
        m._secondary(0x0B)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), READY_P)
        self.assertEqual(m.rword(CHAN), WS_B)   # outputter parks ITSELF
        self.assertEqual(m.rword(WS_B + 4 * POINTER_S), BUF_B)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        self.assertEqual(m.FptrReg[0], NOT_PROCESS_P)  # no Run

    def test_interlock_waiting(self):
        m = fresh(priority=0)
        m.wword(WS_A + 4 * POINTER_S, WAITING_P)      # ALT descheduled
        m.wword(CHAN, WS_A)
        set_proc(m, WS_B, a=4, b=CHAN, c=BUF_B)
        m._secondary(0x0B)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), READY_P)
        self.assertEqual(m.rword(CHAN), WS_B)
        self.assertEqual(m.FptrReg[0], WS_A)    # Run(procDesc) wakes ALT
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)    # outputter deschedules
        self.assertEqual(m.rword(BUF_A), 0)     # NO copy yet (deferred)

    def test_interlock_ready(self):
        m = fresh()
        m.wword(WS_A + 4 * POINTER_S, READY_P)        # guard already claimed
        m.wword(CHAN, WS_A)
        set_proc(m, WS_B, a=4, b=CHAN, c=BUF_B)
        m._secondary(0x0B)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), READY_P)
        self.assertEqual(m.rword(CHAN), WS_B)
        self.assertEqual(m.FptrReg[0], NOT_PROCESS_P)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)

    def test_deferred_copy_via_reissued_in(self):
        # ALT interlock parked the outputter; the selected guard body
        # re-issues `in`, which finds the outputter's Wdesc in the word.
        m = fresh(priority=0)
        m.wword(BUF_B, 0x12345678)
        seed_parked(m, CHAN, WS_B, BUF_B)       # outputter parked (Wptr-3=buf)
        set_proc(m, WS_A, a=4, b=CHAN, c=BUF_A)
        m._secondary(0x07)                      # the guard's real `in`
        self.assertEqual(m.rword(BUF_A), 0x12345678)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)
        self.assertEqual(m.FptrReg[0], WS_B)    # outputter now re-queued

    def test_outword(self):
        m = fresh(priority=0)
        seed_parked(m, CHAN, WS_A, BUF_A)
        set_proc(m, WS_B, a=0x11223344, b=CHAN, c=0)
        m._secondary(0x0F)                      # outword
        self.assertEqual(m.rword(BUF_A), 0x11223344)
        self.assertEqual(m.rword(WS_B), 0x11223344)   # datum parked at Wptr[0]
        self.assertEqual(m.A, 4)                # count became BytesPerWord
        self.assertEqual(m.C, WS_B)             # buffer became Wptr
        self.assertEqual(m.FptrReg[0], WS_A)

    def test_outbyte(self):
        m = fresh(priority=0)
        seed_parked(m, CHAN, WS_A, BUF_A)
        set_proc(m, WS_B, a=0x7F, b=CHAN, c=0)
        m._secondary(0x0E)                      # outbyte
        self.assertEqual(m.mem.r8(BUF_A), 0x7F)
        self.assertEqual(m.A, 1)
        self.assertEqual(m.C, WS_B)


class TestEnbcDisc(unittest.TestCase):
    def test_enbc_empty_channel(self):
        m = fresh()
        set_proc(m, WS_A | 1, a=1, b=CHAN, c=0)       # hi-pri Wdesc bit0=1
        m._secondary(0x48)                      # enbc
        self.assertEqual(m.rword(CHAN), (WS_A | 1) & M32)
        self.assertEqual(m.B, m.C)              # epilogue: Breg := Creg

    def test_enbc_own_wdesc_skip(self):
        m = fresh()
        set_proc(m, WS_A, a=1, b=CHAN, c=0)
        m.wword(CHAN, WS_A)                     # already ours
        m._secondary(0x48)
        self.assertEqual(m.rword(CHAN), WS_A)

    def test_enbc_parked_communicator_marks_ready(self):
        m = fresh()
        seed_parked(m, CHAN, WS_B, BUF_B)       # someone blocked in in/out
        set_proc(m, WS_A, a=1, b=CHAN, c=0)
        m._secondary(0x48)
        self.assertEqual(m.rword(WS_A + 4 * STATE_S), READY_P)
        self.assertEqual(m.rword(CHAN), WS_B)   # word left holding the peer

    def test_enbc_false_noop(self):
        m = fresh()
        set_proc(m, WS_A, a=0, b=CHAN, c=0xBEEF)
        m._secondary(0x48)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)
        self.assertEqual(m.B, 0xBEEF)

    def test_disc_false(self):
        m = fresh()
        set_proc(m, WS_A, a=1, b=0, c=CHAN)
        m._secondary(0x2F)                      # disc, ready flag FALSE
        self.assertEqual(m.A, 0)
        self.assertEqual(m.B, 0)                # untouched in FALSE branch

    def test_disc_nobody(self):
        m = fresh()
        set_proc(m, WS_A, a=1, b=1, c=CHAN)
        m._secondary(0x2F)
        self.assertEqual(m.A, 0)
        self.assertEqual(m.B, NOT_PROCESS_P)    # B := old channel word
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)

    def test_disc_own_wdesc_clears(self):
        m = fresh()
        set_proc(m, WS_A, a=1, b=1, c=CHAN)
        m.wword(CHAN, WS_A)                     # guard enabled, nobody came
        m._secondary(0x2F)
        self.assertEqual(m.A, 0)
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)

    def test_disc_parked_communicator_claims(self):
        m = fresh()
        seed_parked(m, CHAN, WS_B, BUF_B)
        set_proc(m, WS_A, a=0x55, b=1, c=CHAN)
        m.wword(WS_A, 0xFFFFFFFF)               # NoneSelected (-1)
        m._secondary(0x2F)
        self.assertEqual(m.A, 1)                # TRUE: this guard selected
        self.assertEqual(m.rword(WS_A), 0x55)   # guard index stored for altend

    def test_disc_already_claimed(self):
        m = fresh()
        seed_parked(m, CHAN, WS_B, BUF_B)
        set_proc(m, WS_A, a=0x55, b=1, c=CHAN)
        m.wword(WS_A, 0x33)                     # another guard won
        m._secondary(0x2F)
        self.assertEqual(m.A, 0)
        self.assertEqual(m.rword(WS_A), 0x33)


class TestResetchHard(unittest.TestCase):
    def test_resetch(self):
        m = fresh()
        m.wword(CHAN, 0x12345678)
        set_proc(m, WS_A, a=CHAN)
        m._secondary(0x12)
        self.assertEqual(m.A, 0x12345678)       # old word returned
        self.assertEqual(m.rword(CHAN), NOT_PROCESS_P)

    def test_hard_channel_raises(self):
        m = fresh()
        set_proc(m, WS_A, a=0, b=MIN_INT, c=0)  # chan operand = link 0
        with self.assertRaises(NotImplementedError):
            m._secondary(0x07)
        with self.assertRaises(NotImplementedError):
            m._secondary(0x0B)
        set_proc(m, WS_A, a=MIN_INT)
        with self.assertRaises(NotImplementedError):
            m._secondary(0x12)                  # resetch checks before clearing
        self.assertEqual(m.rword(MIN_INT), 0)   # word untouched by failed op


if __name__ == '__main__':
    unittest.main()
