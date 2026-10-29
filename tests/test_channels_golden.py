"""Phase 4a gate: channel semantics in the golden model.

Unit-style: seed RAM/workspaces directly, preset A/B/C, invoke secondary
ops via _secondary(). Each test mirrors one t414b.occ Input/Output path;
expected values come from the microcode (see docs/reference-errata.md).

Golden-ONLY for now: RTL gains channel ops in the same phase; the asm
corpus (tests/channels/) is the trace-equivalence gate.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (Machine, NOT_PROCESS_P, ENABLING_P, WAITING_P,  # noqa: E402
                    READY_P, GOTO_SNP_BIT, STATE_S, POINTER_S, IPTR_S,
                    LINK_S, PERFORM_IO, RUN_REQUEST, READY_REQUEST,
                    SAVE_BASE, PORT_BASE)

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


# ---------------------------------------------------------------------------
# Phase 4b run 1a: hard channels through the LinkEngine (t414b.occ 986-990,
# 1524-1670, 632-665). The engine is driven explicitly (pump / _engine_consume)
# the way Machine.step() drives it at instruction boundaries.

L0OUT = 0x80000000                        # Link0Out channel word (hc 0)
L0IN = 0x80000010                         # Link0In  channel word (hc 4)


def hard_machine(priority=0):
    """Machine with the engine's out lanes looped back into its in lanes and
    the eight channel words initialised (untraced, like the harness's reset
    convention). The ALT tests need priority=1 to match their WS_A|1
    descriptor (set_proc does not refresh Machine.Priority)."""
    m = Machine()
    m.engine.loopback()
    m.Priority = priority
    for hc in range(8):
        m.mem.w32(PORT_BASE + 4 * hc, NOT_PROCESS_P)
    return m


class TestHardPark(unittest.TestCase):
    """HardChannelInputOutputAction: 2 writes + PerformIO hand-off."""

    def test_hard_out_park(self):
        m = hard_machine()
        set_proc(m, WS_A, a=8, b=L0OUT, c=BUF_A)
        m.Iptr = 0x1234
        m._secondary(0x0B)                      # out on Link0Out (hc 0)
        self.assertEqual(m.rword(L0OUT), WS_A)  # chan word := Wdesc
        self.assertEqual(m.rword(WS_A + 4 * IPTR_S), 0x1234)
        self.assertEqual(m.rword(WS_A + 4 * POINTER_S), 0)  # NO Pointer.s write
        ch = m.engine.chans[0]
        self.assertTrue(ch.requested)
        self.assertEqual((ch.ptr, ch.cnt, ch.pri), (BUF_A, 8, 0))
        self.assertIsNone(ch.evt)               # no completion yet
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        # exactly the two park writes; the token hand-off is not a write
        self.assertEqual([w[0] for w in m._writes], [L0OUT, WS_A - 4])

    def test_hard_in_park(self):
        m = hard_machine()
        set_proc(m, WS_B, a=8, b=L0IN, c=BUF_B)
        m.Iptr = 0x4321
        m._secondary(0x07)                      # in on Link0In (hc 4)
        self.assertEqual(m.rword(L0IN), WS_B)
        self.assertEqual(m.rword(WS_B + 4 * IPTR_S), 0x4321)
        ch = m.engine.chans[4]
        self.assertTrue(ch.requested)
        self.assertEqual((ch.ptr, ch.cnt, ch.pri), (BUF_B, 8, 0))

    def test_hard_decode_on_operand(self):
        # 0x80000004 is Link1Out (hc 1), 0x8000001C is Link3In (hc 7);
        # event 0x80000020 is NOT hard (hc 8 -> soft path)
        m = hard_machine()
        set_proc(m, WS_A, a=8, b=0x80000004, c=BUF_A)
        m._secondary(0x0B)
        self.assertTrue(m.engine.chans[1].requested)
        self.assertFalse(m.engine.chans[0].requested)
        m = hard_machine()
        set_proc(m, WS_A, a=8, b=0x8000001C, c=BUF_A)
        m._secondary(0x07)
        self.assertTrue(m.engine.chans[7].requested)
        m = hard_machine()
        m.mem.w32(0x80000020, NOT_PROCESS_P)    # event word (soft, seeded)
        set_proc(m, WS_A, a=8, b=0x80000020, c=BUF_A)
        m._secondary(0x07)                      # event: soft path parks in RAM
        self.assertFalse(any(ch.requested for ch in m.engine.chans))
        self.assertEqual(m.rword(0x80000020), WS_A)  # soft park word


class TestHardLoopback(unittest.TestCase):
    """Engine out lane wired to its own in lane: a full DMA exchange."""

    def test_out_then_in_exchange(self):
        m = hard_machine()
        m.wword(BUF_A, 0x11223344)
        m.wword(BUF_A + 4, 0x55667788)
        set_proc(m, WS_A, a=8, b=L0OUT, c=BUF_A)     # outputter parks first
        m.Iptr = 0x4000
        m._secondary(0x0B)
        set_proc(m, WS_B, a=8, b=L0IN, c=BUF_B)
        m.Iptr = 0x5000
        m._secondary(0x07)                           # inputter parks second
        m.engine.pump()          # transport: DMA lands, both events pend
        self.assertEqual(m.mem.r32(BUF_B), 0x11223344)
        self.assertEqual(m.mem.r32(BUF_B + 4), 0x55667788)
        self.assertTrue(m.engine.busy())             # events await the CPU
        self.assertEqual(m.engine.chans[0].evt, RUN_REQUEST)
        self.assertEqual(m.engine.chans[4].evt, RUN_REQUEST)
        # consume in hc scan order: out (hc 0) wakes before in (hc 4)
        before = list(m._writes)
        self.assertTrue(m._engine_consume(0))
        self.assertEqual(m.rword(L0OUT), NOT_PROCESS_P)
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)
        self.assertEqual(m.FptrReg[0], WS_A)         # outputter queued first
        self.assertEqual(m.rword(WS_A + 4 * LINK_S), WS_B)
        self.assertFalse(m.engine.busy())
        # the drain touches exactly the two channel words + the enqueue
        # link; the DMA writes into BUF_B are transport-internal
        self.assertEqual([w[0] for w in m._writes][len(before):],
                         [L0OUT, L0IN, WS_A - 8])
        self.assertNotIn(BUF_B, {w[0] for w in m._writes})
        self.assertNotIn(BUF_B + 4, {w[0] for w in m._writes})

    def test_in_parks_first(self):
        # reverse order: the inputter parks first; TX bytes buffer until
        # the inputter's PerformIO arrives, then the exchange completes
        m = hard_machine()
        m.mem.w32(BUF_A, 0x0BADF00D)
        set_proc(m, WS_B, a=4, b=L0IN, c=BUF_B)
        m._secondary(0x07)
        set_proc(m, WS_A, a=4, b=L0OUT, c=BUF_A)
        m._secondary(0x0B)
        m.engine.pump()
        self.assertEqual(m.mem.r32(BUF_B), 0x0BADF00D)
        self.assertTrue(m._engine_consume(0))
        self.assertEqual(m.rword(L0OUT), NOT_PROCESS_P)
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)

    def test_loopback_unaligned_odd(self):
        m = hard_machine()
        for i, byte in enumerate(b'hello'):
            m.mem.load(BUF_A + 1 + i, bytes([byte]))
        set_proc(m, WS_A, a=5, b=L0OUT, c=BUF_A + 1)
        m._secondary(0x0B)
        set_proc(m, WS_B, a=5, b=L0IN, c=BUF_B + 2)
        m._secondary(0x07)
        m.engine.pump()
        got = bytes(m.mem.r8(BUF_B + 2 + i) for i in range(5))
        self.assertEqual(got, b'hello')

    def test_runrequest_skips_notprocess(self):
        # HandleChannelRequest RunRequest with word == NotProcess.p: SKIP
        # (after Reset) - no Run, no write for that channel
        m = hard_machine()
        set_proc(m, WS_A, a=4, b=L0OUT, c=BUF_A)
        m._secondary(0x0B)
        m.wword(L0OUT, NOT_PROCESS_P)           # the parked process was lost
        set_proc(m, WS_B, a=4, b=L0IN, c=BUF_B)
        m._secondary(0x07)
        before = list(m._writes)
        m.engine.pump()
        self.assertTrue(m._engine_consume(0))
        # the inputter still ran; only its channel word was touched
        self.assertEqual(m.FptrReg[0], WS_B)
        self.assertEqual([w[0] for w in m._writes][len(before):], [L0IN])


class TestHardAltGuard(unittest.TestCase):
    """o.enbc hard path: StatusEnquiry/Enable handshake + async wake."""

    def test_enbc_ready_false_arms_and_claims(self):
        m = hard_machine(priority=1)
        m._op_alt()                             # State.s := Enabling.p
        set_proc(m, WS_A | 1, a=1, b=L0IN, c=0)
        m._secondary(0x48)                      # enbc
        self.assertEqual(m.rword(L0IN), (WS_A | 1) & M32)  # word claimed
        self.assertEqual(m.B, m.C)              # epilogue: Breg := Creg
        ch = m.engine.chans[4]
        self.assertTrue(ch.enabled)             # Enable armed the link
        self.assertFalse(ch.ready)              # no byte waiting
        self.assertEqual(ch.pri, 1)

    def test_enbc_ready_request_marks_ready(self):
        # a byte is already buffered: the guard fires outright
        m = hard_machine(priority=1)
        set_proc(m, WS_A | 1, a=1, b=L0IN, c=0)
        m._op_alt()                             # State.s := Enabling.p
        m.engine.chans[4].rx_byte(0x5A)
        m._secondary(0x48)
        self.assertEqual(m.rword(WS_A + 4 * STATE_S), READY_P)
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)   # word NOT claimed
        self.assertFalse(m.engine.chans[4].enabled)
        self.assertEqual(m.B, m.C)

    def test_guard_fires_on_arriving_byte(self):
        # armed guard + wire byte -> async ReadyRequest -> Enabling -> Ready
        m = hard_machine(priority=1)
        set_proc(m, WS_A | 1, a=1, b=L0IN, c=0)
        m._op_alt()                             # State.s := Enabling.p
        m._secondary(0x48)
        m.engine.chans[0].cpu_token(PERFORM_IO, pri=1, ptr=BUF_A, cnt=1)
        m.mem.load(BUF_A, b'\xa5')
        m.engine.pump()                         # the byte crosses the wire
        self.assertEqual(m.engine.chans[4].evt, READY_REQUEST)
        self.assertTrue(m._engine_consume(1))   # Enable's pri was 1
        self.assertEqual(m.rword(WS_A + 4 * STATE_S), READY_P)
        self.assertEqual(m.FptrReg[1], NOT_PROCESS_P)   # no Run (enabling)

    def test_wake_when_waiting_at_altwt(self):
        # as above but the ALT already parked: Ready.p AND Run(wdesc)
        m = hard_machine(priority=1)
        set_proc(m, WS_A | 1, a=1, b=L0IN, c=0)
        m._op_alt()                             # State.s := Enabling.p
        m._secondary(0x48)
        m.wword(WS_A + 4 * STATE_S, WAITING_P)  # altwt's Wait parked it
        m.engine.chans[0].cpu_token(PERFORM_IO, pri=1, ptr=BUF_A, cnt=1)
        m.mem.load(BUF_A, b'\xa5')
        m.engine.pump()
        self.assertTrue(m._engine_consume(1))
        self.assertEqual(m.rword(WS_A + 4 * STATE_S), READY_P)
        self.assertEqual(m.FptrReg[1], WS_A)    # Run(channelContent)

    def test_guard_needs_no_cpu_word_consumed_twice(self):
        # a second consume pass finds nothing (the event was acked)
        m = hard_machine(priority=1)
        set_proc(m, WS_A | 1, a=1, b=L0IN, c=0)
        m._op_alt()                             # State.s := Enabling.p
        m._secondary(0x48)
        m.engine.chans[0].cpu_token(PERFORM_IO, pri=1, ptr=BUF_A, cnt=1)
        m.mem.load(BUF_A, b'\xa5')
        m.engine.pump()
        self.assertTrue(m._engine_consume(1))
        self.assertFalse(m._engine_consume(1))


class TestHardDisc(unittest.TestCase):
    """o.disc hard path: clear first, then StatusEnquiry."""

    def test_disc_hard_ready_false(self):
        m = hard_machine()
        set_proc(m, WS_A, a=0x55, b=1, c=L0IN)
        m.wword(WS_A, 0x33)                     # another guard already won
        m._secondary(0x2F)                      # disc, ready flag TRUE
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)  # cleared FIRST
        self.assertEqual(m.A, 0)                # no byte buffered: FALSE
        self.assertEqual(m.B, 1)                # Breg UNTOUCHED (hard path)
        self.assertEqual(m.rword(WS_A), 0x33)

    def test_disc_hard_ready_request_claims(self):
        m = hard_machine()
        m.engine.chans[4].rx_byte(0xAB)         # a byte is waiting
        set_proc(m, WS_A, a=0x55, b=1, c=L0IN)
        m.wword(WS_A, 0xFFFFFFFF)               # NoneSelected
        m._secondary(0x2F)
        self.assertEqual(m.A, 1)                # this guard fired the ALT
        self.assertEqual(m.rword(WS_A), 0x55)   # guard offset for altend
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)
        self.assertEqual(m.B, 1)

    def test_disc_hard_on_out_channel(self):
        # out-direction enquiry: LinkOut has no StatusEnquiry handler in the
        # microcode; our rule answers ReadyFALSE (see docs/reference-errata.md)
        m = hard_machine()
        set_proc(m, WS_A, a=0x55, b=1, c=L0OUT)
        m._secondary(0x2F)
        self.assertEqual(m.A, 0)
        self.assertEqual(m.rword(L0OUT), NOT_PROCESS_P)


class TestHardResetch(unittest.TestCase):
    def test_resetch_hard(self):
        m = hard_machine()
        ch = m.engine.chans[4]
        ch.cpu_token(PERFORM_IO, pri=0, ptr=BUF_B, cnt=8)
        ch.rx_byte(0x77)                        # byte buffered, transfer armed
        m.mem.w32(L0IN, 0x12345678)             # seeded word (untraced)
        set_proc(m, WS_A, a=L0IN)
        m._secondary(0x12)
        self.assertEqual(m.A, 0x12345678)       # old word returned
        self.assertEqual(m.rword(L0IN), NOT_PROCESS_P)
        # the AckReset handshake left the engine channel quiescent
        self.assertFalse(ch.requested)
        self.assertFalse(ch.enabled)
        self.assertFalse(ch.ready)
        self.assertIsNone(ch.evt)
        self.assertEqual([w[0] for w in m._writes], [L0IN])

    def test_resetch_cancels_pending_event(self):
        m = hard_machine()
        set_proc(m, WS_A, a=4, b=L0OUT, c=BUF_A)
        m._secondary(0x0B)
        set_proc(m, WS_B, a=4, b=L0IN, c=BUF_B)
        m._secondary(0x07)
        m.engine.pump()                         # transfer done, events pend
        self.assertEqual(m.engine.chans[0].evt, RUN_REQUEST)
        set_proc(m, WS_A, a=L0OUT)
        m._secondary(0x12)                      # resetch the out channel
        self.assertIsNone(m.engine.chans[0].evt)  # pending wake superseded


class TestHardStepBoundary(unittest.TestCase):
    """The step()-level integration: engine pump + event drain happen at
    the boundary, before the next instruction commits."""

    def test_step_drains_events_before_next_instruction(self):
        from tp_isa import encode_secondary
        m = hard_machine()
        m.wword(BUF_A, 0xDEADBEEF)
        set_proc(m, WS_A, a=4, b=L0OUT, c=BUF_A)
        m.mem.load(0x4000, encode_secondary('stopp'))
        m.Iptr = 0x4000
        m._secondary(0x0B)                      # outputter parks
        set_proc(m, WS_B, a=4, b=L0IN, c=BUF_B)
        m.mem.load(0x5000, encode_secondary('stopp'))
        m.Iptr = 0x5000
        m._secondary(0x07)                      # inputter parks
        # park the machine cleanly (as StartNextProcess would)
        m.StatusReg &= ~GOTO_SNP_BIT & M32
        m._update_wdesc(NOT_PROCESS_P | 1)
        rec = m.step()
        self.assertEqual(m.mem.r32(BUF_B), 0xDEADBEEF)
        # one committed instruction: the OUTPUTTER's stopp - the drain ran
        # first (hc 0 before hc 4), waking the outputter (idle machine:
        # preempt-inline save of the idle descriptor) and queueing the
        # inputter; the record carries the drain's writes then the stopp's
        # own Iptr.s save, in that order
        self.assertEqual(len(m.trace), 1)
        self.assertEqual((rec['fn'], rec['op']), (0xF, 0x15))
        self.assertEqual(rec['Wptr'], WS_A)
        self.assertEqual(m.FptrReg[0], WS_B)
        self.assertEqual(rec['writes'], [
            (L0OUT, WS_A, NOT_PROCESS_P),           # hc 0 clear + Run
            (SAVE_BASE, 0, NOT_PROCESS_P | 1),      # idle preempt-save
            (L0IN, WS_B, NOT_PROCESS_P),            # hc 4 clear + enqueue
            (WS_A - 4, 0x4000, 0x4002),             # stopp parks Iptr.s
        ])
        # the DMA write into BUF_B is transport-internal: never in a record
        self.assertNotIn(BUF_B, [w[0] for w in rec['writes']])
        # next step: the inputter runs its own stopp
        rec2 = m.step()
        self.assertEqual(rec2['Wptr'], WS_B)
        self.assertFalse(m.engine.busy())


if __name__ == '__main__':
    unittest.main()
