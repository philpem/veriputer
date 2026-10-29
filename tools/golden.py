"""golden.py - instruction-level Transputer model (T414/T425 integer core).

Executable specification, written directly from the T414 high-level
microcode (docs/external/t414b.occ). Grows alongside Phase 2; unimplemented
secondary ops raise with their names so test corpora stay inside the
implemented set.

Memory is sparse (dict of word cells) so huge workspaces cost nothing.
Every executed instruction appends a trace record; the Phase 1 harness
diffs these against RTL traces.
"""

from tp_isa import (F, F_OPR, SECONDARY, FNAMES, SECNAMES, decode_next,
                    TEST_OPS, T800_OPS, T805_FPENTRY_SELECTORS, T805_FPU_OPS,
                    secondary_unavailability,
                    validate_instruction_options)

import fp_ops
from fpu import (FpuState, FpValue, ROUND_NEAREST, ROUND_ZERO,
                 ROUND_POSITIVE, ROUND_NEGATIVE, compare)

M32 = 0xFFFFFFFF
MIN_INT = 0x80000000
MACHINE_TRUE, MACHINE_FALSE = 1, 0

# --- processor initialisation constants -----------------------------------
# MemStart: first user-memory word on the T425 (t425.pdf 4: user memory
# begins at #80000070; the reserved low page #00..#6F holds registers).
MEM_START = 0x80000070
# BootFromROM entry (t425.pdf 3.5): the first fetch address when BootFromROM
# is selected; the top two bytes hold a backward jump into ROM.
ROM_ENTRY = 0x7FFFFFFE
# Product identity returned by lddevid (tn61 "Other instructions" / t425.pdf
# table 11.3): the T425 is allocated identities 0..9 inclusive. 0 is the
# "product with a device identifier" answer to the T800 probe sequence;
# parameterised in the RTL as DEVICE_ID.
from device_ids import DEVICE_ID_T425_A
DEVICE_ID = DEVICE_ID_T425_A

# --- scheduler constants (t414b.occ lines 14-39) ---------------------------
NOT_PROCESS_P = MIN_INT            # empty queue / idle descriptor / free channel
ENABLING_P = (MIN_INT + 1) & M32   # State.s: guards being enabled
WAITING_P = (MIN_INT + 2) & M32    # State.s: descheduled on channel/timer
READY_P = (MIN_INT + 3) & M32      # State.s: guard fired, not yet requeued
TIME_SET_P = (MIN_INT + 1) & M32   # TLink: timer guard fired
TIME_NOT_SET_P = (MIN_INT + 2) & M32  # TLink: no timer guard

GOTO_SNP_BIT = 0x00000002          # request StartNextProcess
IO_BIT = 0x00000004
MOVE_BIT = 0x00000008              # block move in flight (interruptable)
TIME_DEL_BIT = 0x00000010
TIME_INS_BIT = 0x00000020
DIST_AND_INS_BIT = 0x00000040
HALT_ON_ERROR_BIT = 0x00000080
ERROR_FLAG = 0x80000000

# The descheduling instructions (t425.pdf 3.8): with Analyse asserted the
# processor halts at the next one.  These are opr opcodes; `j` is a direct
# instruction matched on its fn.
DESCHED_OPS = frozenset({0x03, 0x07, 0x0B, 0x0E, 0x0F, 0x0D, 0x21, 0x2B, 0x44,
                         0x51, 0x55})   # endp in out outbyte outword startp
                                         # lend tin altwt taltwt stoperr

# workspace slots BELOW Wptr, in words (t414b.occ lines 27-32)
IPTR_S, LINK_S, STATE_S, TLINK_S, TIME_S = -1, -2, -3, -4, -5
POINTER_S = -3                     # dual-purpose with STATE_S

# processor-register save area (SaveRegisters/RestoreRegisters)
SAVE_BASE = 0x8000002C
(WDESC_INT_SAVE, IPTR_INT_SAVE, A_INT_SAVE, B_INT_SAVE, C_INT_SAVE,
 STATUS_INT_SAVE, EREG_INT_SAVE) = range(7)
# In-flight block-move slots. The datasheet ($11.5) stores the saved
# source/destination pointers in BregIntSaveLoc/CregIntSaveLoc and the
# remaining count in AregIntSave; this model instead keeps the completion-
# visible A/B/C unchanged (matching the pahihu emulator's `move` result and
# the whole existing corpus) and journals the move cursor in three extra
# slots in the same reserved page. Slots 7-9 sit between SaveBase+28 and the
# Event/scheduler bank, which the core never reads.
(BM_SRC_INT_SAVE, BM_DST_INT_SAVE, BM_LEN_INT_SAVE) = (7, 8, 9)

# 2D block move (ACWG D.5.1/F.4; INCLUDE_T800_OPS). MOVE2D_BIT marks a 2D move
# in flight so save/restore can reuse slots 6..9 with the 2D cursor layout
# (6=column, 7=src, 8=dst, 9=rows); the variant rides in status bits 10..11
# (0=all, 1=nonzero, 2=zero). The 3 initial parameters live in the reserved low
# page per ACWG 9.5.1; the exact offsets are internal (chosen to clear the save
# slots) and documented in FINDINGS.
MOVE2D_BIT = 0x00000200
M2D_VAR_SHIFT = 10
M2D_VAR_MASK = 0x00000C00
M2D_WS_LOW = 0x80000058     # length, +4 dest stride, +8 source stride
M2D_WS_HIGH = 0x80000064

# timer queue heads live in RAM (TimerBase, indexed by priority)
TIMER_BASE = 0x80000024                       # TPtr[0] @ ..24, TPtr[1] @ ..28
NONE_SELECTED = 0xFFFFFFFF                    # NoneSelected.o = -1

# --- hard channels / link engine (Phase 4b; t414b.occ 55-66, 189, 230-235) --
# Token values exchanged over the CPU<->engine channels: CPU->engine
# (ToChan[hc]) and engine->CPU (FromChan[hc][pri]) respectively.
PERFORM_IO, ENABLE, STATUS_ENQUIRY, RESET_REQUEST = 1, 2, 3, 4
ACK_READY, ACK_RUN = 5, 6
RUN_REQUEST, READY_REQUEST, READY_FALSE, ACK_RESET = 1, 2, 3, 4
LINK_CHANS = 8                    # 4 TX (LinkNOut) + 4 RX (LinkNIn)
PORT_BASE = 0x80000000            # Link0Out=+0..Link3Out=+12, Link0In=+16
# Hardware event channel (t425.pdf section 6): a ninth hard channel, hc 8,
# whose word is PORT_BASE + 4*8 = #80000020 (core register bank). It is a
# pure synchronisation: an `in` parks; EventReq high wakes the parked process
# and is acknowledged on EventAck. See convention notes in FINDINGS.
EVENT_CHAN = 8
EVENT_WORD = PORT_BASE + 4 * EVENT_CHAN    # 0x80000020


def s32(v):
    v &= M32
    return v - 0x100000000 if v & 0x80000000 else v


class SparseMem:
    """Word-granular sparse memory; reads of untouched cells return 0.

    Phase 2a scope: when `ram_range` is set, only that address window is
    accessible - any other address raises, matching the RTL's fatal-error
    behaviour (external bus arrives in Phase 2c). None = no check (unit tests).
    """

    def __init__(self, ram_range=None):
        self.words = {}
        self.ram_range = ram_range

    def _check(self, addr):
        if self.ram_range is not None:
            lo, hi = self.ram_range
            if not (lo <= (addr & M32) < hi):
                raise MemoryError(f"access outside on-chip RAM: {addr & M32:#x}")

    def r32(self, addr):
        self._check(addr)
        return self.words.get(addr & ~3 & M32, 0)

    def w32(self, addr, val):
        self._check(addr)
        self.words[addr & ~3 & M32] = val & M32

    def r8(self, addr):
        self._check(addr)
        return (self.words.get(addr & ~3 & M32, 0) >> ((addr & 3) * 8)) & 0xFF

    def w8(self, addr, val):
        self._check(addr)
        a = addr & ~3 & M32
        shift = (addr & 3) * 8
        cur = self.words.get(a, 0)
        self.words[a] = (cur & ~(0xFF << shift) | (val & 0xFF) << shift) & M32

    def load(self, addr, data):
        for i, b in enumerate(data):
            self.w8(addr + i, b)


class HardChan:
    """One hard channel: a CPU<->engine token channel plus the LinkOut
    (hc 0..3, links 0..3 TX) or LinkIn (hc 4..7, links 0..3 RX) sub-process
    state (t414b.occ LinkOut/LinkIn, 264-401).

    The transfer's count/pointer live HERE, not in the parked process's
    workspace - the microcode's HardChannelInputOutputAction (986-990) only
    writes the channel word and Iptr.s, then hands {Priority, Creg, Areg}
    over the token channel (o.testhardchan's DataReg/PointerReg/CountReg
    show the engine is the DMA unit).

    `evt` is the single pending engine->CPU token (RunRequest/ReadyRequest)
    per channel; the CPU consumes it at an instruction boundary
    (HandleChannelRequest, t414b.occ 632) and replies AckRun/AckReady over
    the same token channel. At most one event is outstanding: the engine
    blocks until the CPU acks (or a ResetRequest supersedes).
    """

    def __init__(self, engine, hc):
        self.engine = engine
        self.hc = hc
        self.kind = 'out' if hc < 4 else 'in'
        self.reset()
        self.peer = None            # opposite-direction HardChan on the wire

    def reset(self):
        self.pri = 0                # priority the token exchange targeted
        self.ptr = 0                # PointerReg: transfer cursor (byte addr)
        self.cnt = 0                # CountReg: bytes remaining
        # DataReg (the appendix's DBuffReg): the byte double-buffered against
        # the shift register. Exposed by testhardchan's channel-stack push
        # (Harriman Appendix, "#2D"); not otherwise observable in the trace.
        self.dbuff = 0
        self.evt = None             # pending FromChan token
        if self.kind == 'out':      # LinkOut locals (t414b.occ 266-270)
            self.ready = True       # ready to output a byte
            self.requested = False
        else:                       # LinkIn locals (t414b.occ 318-324)
            self.ready = False      # a wire byte is latched, un-acked
            self.requested = False
            self.enabled = False
            self.byte = 0

    # -- wire ends -----------------------------------------------------------
    def rx_byte(self, byte):
        """Peer delivered a byte (LinkInData ? byte -> ready := TRUE)."""
        self.byte = byte & 0xFF
        self.ready = True

    def got_ack(self):
        """Peer consumed a byte (LinkOutAck: AckData -> ready := TRUE)."""
        self.ready = True

    # -- one engine process step; True when it made progress ----------------
    def pump_one(self):
        m = self.engine.m
        if self.evt is not None:
            return False            # blocked: the CPU must Ack (or reset)
        if self.kind == 'out':
            if not (self.requested and self.ready):
                return False
            if self.cnt == 0:       # no more data: RunRequest
                self.requested = False
                self.evt = RUN_REQUEST
                return True
            # T425 3.8: Analyse prevents further output data accesses;
            # a byte already handed to the peer can still be consumed/ACKed.
            if m.analyse:
                return False
            self.dbuff = m.mem.r8(self.ptr)          # DataReg: byte going out
            self.peer.rx_byte(m.mem.r8(self.ptr))    # LinkOutData ! byte
            self.ptr = (self.ptr + 1) & M32
            self.cnt = (self.cnt - 1) & M32
            self.ready = False      # wait for the per-byte acknowledgement
            return True
        # LinkIn: PRI ALT order - a pending transfer consumes bytes before
        # an armed guard can notify (t414b.occ 356-382)
        if self.requested and self.ready:
            self.peer.got_ack()     # LinkInAck ! AckData first
            self.dbuff = self.byte  # DataReg: byte arriving from the link
            m.mem.w8(self.ptr, self.byte)   # engine RAM write: not traced
            self.ptr = (self.ptr + 1) & M32
            self.cnt = (self.cnt - 1) & M32
            if self.cnt == 0:
                self.requested = False
                self.evt = RUN_REQUEST
            self.ready = False
            return True
        if self.enabled and self.ready:     # armed guard fired
            self.enabled = False
            self.evt = READY_REQUEST
            return True
        return False

    def cpu_token(self, token, pri=0, ptr=0, cnt=0):
        """CPU -> engine token (ToChan[hc]). Returns the synchronous reply
        token, or None for fire-and-forget tokens (PerformIO/Enable have no
        reply; completions surface later as pending events)."""
        if token == PERFORM_IO:
            self.pri = pri
            self.ptr, self.cnt = ptr & M32, cnt & M32
            self.requested = True
            return None
        if token == ENABLE:
            self.pri = pri
            self.enabled = True
            return None
        if token == STATUS_ENQUIRY:
            # The enquiry supersedes any pending wake token (the enbc/disc
            # handshake reads the FromChan slot itself) and disarms Enable.
            self.pri = pri
            self.evt = None
            self.enabled = False
            if self.kind == 'in':
                return READY_REQUEST if self.ready else READY_FALSE
            # t414b.occ's LinkOut has no StatusEnquiry handler (an enquiry
            # on an out link deadlocks the occam model); we answer
            # ReadyFALSE - see docs/reference-errata.md.
            return READY_FALSE
        if token == RESET_REQUEST:
            self.pri = pri
            self.evt = None
            if self.kind == 'out':
                self.ready = True
                self.requested = False
            else:
                self.ready = False
                self.requested = False
                self.enabled = False
            return ACK_RESET
        if token in (ACK_RUN, ACK_READY):
            self.evt = None
            return None
        raise ValueError(f"unknown engine token {token}")


class LinkEngine:
    """The link engine (Phase 4b): one instance per core, owning all eight
    hard channels and the four link lanes (mirrors the single engine of the
    microcode; links are independent inside it). It is a second RAM master:
    transfers read/write Machine.mem directly and are invisible to the
    commit trace (transport-internal), like timer firings. The CPU sees
    only the pending events, consumed at step() boundaries."""

    def __init__(self, machine):
        self.m = machine
        self.chans = [HardChan(self, hc) for hc in range(LINK_CHANS)]
        self.host = None            # StreamHost peer, if a raw boot is active

    def loopback(self, links=range(4)):
        """Wire each given link's out lane back into its own in lane (the
        single-core engine loopback used by tests and the RTL tb)."""
        for n in links:
            self.chans[n].peer = self.chans[4 + n]
            self.chans[4 + n].peer = self.chans[n]

    def connect(self, peer, links=range(4), to=None):
        """Cross-wire link i of self to link i of peer (two-core, run 2).

        `to` optionally remaps the peer side: self's TX link links[k] is wired
        to peer's RX link to[k] (defaults to identity). The grid/ring topology
        the T425 is built for pairs link1 of one core with link2 of the next,
        so callers use connect(peer, [1], [2]). Both directions are wired."""
        links = list(links)
        to = list(links) if to is None else list(to)
        for s, p in zip(links, to):
            # full duplex: both endpoints of both directions get a peer
            self.chans[s].peer      = peer.chans[4 + p]   # self TX s -> peer RX p
            peer.chans[4 + p].peer  = self.chans[s]
            peer.chans[p].peer      = self.chans[4 + s]   # peer TX p -> self RX s
            self.chans[4 + s].peer  = peer.chans[p]

    def cpu_token(self, hc, token, pri=0, ptr=0, cnt=0):
        """CPU -> engine token for hard channel hc (ToChan[hc])."""
        return self.chans[hc].cpu_token(token, pri=pri, ptr=ptr, cnt=cnt)

    def pump(self):
        """Run every channel's engine process to quiescence (byte-at-a-time
        with per-byte acks). Called at step() boundaries; completions only
        raise pending events, which the Machine consumes like timer fires."""
        progress = True
        while progress:
            progress = False
            if self.host is not None and self.host.pump():
                progress = True
            for ch in self.chans:
                if ch.pump_one():
                    progress = True

    def pending_hc(self, pri):
        """First hard channel with an unconsumed event targeted at `pri`
        (the replicated ALT scans hc 0..7, t414b.occ 2172-2188)."""
        for ch in self.chans:
            if ch.evt is not None and ch.pri == pri:
                return ch
        return None

    def busy(self):
        """True while a transfer is in flight or an event awaits the CPU:
        the idle loop must not halt through it."""
        return any(ch.requested or ch.evt is not None for ch in self.chans)


class Machine:
    def __init__(self, iptr=0, wptr=0, ram_range=None, device_id=DEVICE_ID,
                 include_test_ops=True, include_t800_ops=False,
                 analyse=False, error_in=False, event_req=False,
                 bootfromrom=False, bootstrap_polling=False, include_t805_fpu=False):
        validate_instruction_options(include_t800_ops=include_t800_ops,
                                     include_t805_fpu=include_t805_fpu)
        self.mem = SparseMem(ram_range=ram_range)
        # --- link engine (Phase 4b): second RAM master over self.mem;
        # loopback()/connect() wire the lanes, nothing is wired by default
        self.engine = LinkEngine(self)
        self.device_id = device_id & M32   # lddevid identity (t425.pdf 11.3)
        self.A = self.B = self.C = 0
        # start (0x1FF) re-runs the reset sequence: remember the construction
        # entry/workspace for instruction-level unit execution. CPU harnesses use
        # the genuine bootstrap lifecycle below. bootfromrom selects ROM entry and
        # MemStart instead; the base Machine has no ROM, so it is only used by
        # tests.
        self._reset_iptr = iptr & M32
        self._reset_wptr = wptr & M32
        self.bootfromrom = bool(bootfromrom)
        # Opt-in real bootstrap lifecycle. Legacy image/corpus callers enter
        # their already-loaded image directly, without a host count-load.
        self.bootstrap_polling = bool(bootstrap_polling)
        self.bootstrap_waiting = False
        self._bootstrap_reset_held = False
        self.Iptr = iptr & M32
        self.halted = False
        self.debug_stopped = False
        self.trace = []
        self.fp_trace = []
        self._writes = []
        self._carry_writes = []
        # INCLUDE_TEST_OPS (matches the RTL parameter): when False the
        # undocumented register-test group (testlds/lde/ldd, teststs/ste/std,
        # testhardchan) is not decoded - those opcodes raise like any other
        # unimplemented secondary (StError in the RTL). testpranal is
        # documented and stays unconditional.
        self.include_test_ops = include_test_ops
        # INCLUDE_T800_OPS (matches the RTL parameter, default off): the ACWG
        # "Additional instructions on IMS T800" (D.5.1/F.4) - dup, the 2D block
        # move, CRC and bit-manipulation groups, and wsubdb - are not decoded
        # when False (they raise here and take StError in the RTL).
        self.include_t800_ops = include_t800_ops
        self.include_t805_fpu = include_t805_fpu
        # ACWG 9.2: hardware leaves FP_Error uninitialised on reset. False
        # here is a deterministic initial-model convention, not a silicon
        # reset guarantee; warm reset/Analyse/START preserve this state.
        # FPU errors reach CPU Error only when fpchkerror propagates them.
        self.fpu = FpuState()
        # --- scheduler state (Phase 3a; spec: docs/architecture.md)
        # Boot descriptor = Wptr | LoPriority: the t4 emulator loader starts
        # the boot process at low priority (main.c: UpdateWdescReg(WPtr|LoPriority)).
        self.WdescReg = (wptr | 1) & M32
        self.FptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]   # queue fronts
        self.BptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]   # queue backs
        self.StatusReg = 0
        # SliceCount timeslices a low-priority process: pahihu t4
        # (github:pahihu/t4) update_time() increments it once per 1024 hi-pri
        # clock ticks; D_check() (j/lend only) requeues the process when it
        # reaches 2. The divider (_slice_ticks) is kept across a fire, exactly
        # as the emulator keeps its count3 remainder.
        self.SliceCount = 0
        self._slice_ticks = 0
        # Timeslicing is wall-clock driven in github:pahihu/t4 (update_time
        # uses the host TOD); a fast headless run never fires it. Keep a knob
        # so the emulator cross-check can compare like-for-like (default on).
        self.timeslice_enable = True
        self.error = False     # StatusReg bit 31
        self.halterr = False   # StatusReg bit 7
        # Ereg: the run-descriptor run by BlockMoveFinalStep when IOBit is set
        # (a soft-channel rendezvous's peer), saved/restored across a
        # preemption (t414b.occ SaveRegisters/RestoreRegisters, slot 6).
        self.Ereg = 0
        # Dreg: the other microcode datapath register (Harriman Appendix,
        # "Register Test Instructions"). Nothing in the modelled instruction
        # set uses it; testldd/teststd are its only accessors here.
        self.Dreg = 0
        # in-flight block-move cursor (source, destination, bytes remaining)
        self.bm_src = self.bm_dst = self.bm_len = 0
        # in-flight 2D block move (ACWG; INCLUDE_T800_OPS): current byte
        # pointers, rows remaining, within-row column, width/strides.
        self.m2d_src = self.m2d_dst = self.m2d_rows = self.m2d_col = 0
        self.m2d_width = self.m2d_sstr = self.m2d_dstr = 0
        self._update_wdesc(self.WdescReg)
        # --- timers (Phase 3c)
        self.ClockReg = [0, 0]        # hi-pri clock (1/quantum), lo (1/64)
        self._phase = 0               # 6-bit lo-tick phase divider
        self.TNextReg = [0, 0]        # next deadline per queue
        self.TEnabled = [False, False]
        # --- debugger / breakpoint support (tn61; t425.pdf table 11.20) -----
        # EnableJ0BreakFlag: reset clears it (t425.pdf 3.8); when set a j
        # with Oreg == 0 swaps the process context instead of jumping.
        self.j0break = False
        # Per-priority timer-interrupt enables (tn61 timerdisable/enable): a
        # disabled queue keeps counting but does not wake processes until it
        # is re-enabled. Reset leaves both enabled.
        self.TimerIntEnabled = [True, True]
        # Analyse / Error pins (Phase 7, t425.pdf 3.8/3.9). `analyse` holds the
        # Analyse input high: flags are preserved across reset, testpranal
        # reports analysed, and the processor halts at the next descheduling
        # point. `error_in` is the ErrorIn input: it is ORed into the datasheet
        # Error pin only and never changes processor state. `error_halt` is set
        # when the Error flag rises 0->1 while HaltOnError is set; step() then
        # halts the machine after the current instruction's record is emitted.
        self.analyse = bool(analyse)
        self.error_in = bool(error_in)
        self.analysed = self.analyse
        self.error_halt = False
        self._analyse_iptr = 0
        self._analyse_wdesc = 0
        # TESTPRANAL's reset-mode report is independent of whether a genuine
        # Analyse/Error halt saved a context for the next bootstrap reset.
        self._halt_snapshot_valid = False
        # --- hardware event channel (Phase 7c; t425.pdf section 6) ----------
        # `event_req` is the EventReq input level. An `in` on hc 8 parks and
        # raises event_waiting; when event_req is high a RunRequest on hc 8
        # wakes the parked process, clears the word and raises event_ack.
        # event_ack follows event_req low. event_req_seen_low models the
        # datasheet "EventReq must be low during Reset" rule: the model's
        # construction is the post-reset instant with EventReq assumed low
        # (the harness holds eventreq low through reset, then raises it), so
        # the latch starts set; a 0->1 on the input re-arms it after a wake.
        self.event_req = bool(event_req)
        self.event_ack = False
        self.event_waiting = False
        self.event_enabled = False
        self.event_notified = False
        self.event_req_seen_low = True
        self.event_pri = 0        # priority of the parked event process
        # TPtr heads live in RAM; reset-hardware convention starts them
        # empty (invisible to the trace - not written via wword)
        for tptr_addr in (TIMER_BASE, TIMER_BASE + 4):
            if self.mem.ram_range is None or \
                    self.mem.ram_range[0] <= tptr_addr < self.mem.ram_range[1]:
                self.mem.w32(tptr_addr, NOT_PROCESS_P)

    # -- error flags: unified with StatusReg so save/restore and the Run()
    # mask see the same bits the RTL keeps in its single status_reg ---------
    @property
    def error(self):
        return bool(self.StatusReg & ERROR_FLAG)

    @error.setter
    def error(self, val):
        was_set = bool(self.StatusReg & ERROR_FLAG)
        if val:
            self.StatusReg |= ERROR_FLAG
            # HaltOnError: only the 0->1 transition while HaltOnError is set
            # halts (t425.pdf 3.9). Setting HaltOnError after Error does not.
            if (not was_set) and (self.StatusReg & HALT_ON_ERROR_BIT):
                self.error_halt = True
        else:
            self.StatusReg &= ~ERROR_FLAG & M32

    @property
    def error_pin(self):
        """The datasheet Error pin: OR(ErrorFlag, ErrorIn)."""
        return self.error or self.error_in

    @property
    def halterr(self):
        return bool(self.StatusReg & HALT_ON_ERROR_BIT)

    @halterr.setter
    def halterr(self, val):
        if val:
            self.StatusReg |= HALT_ON_ERROR_BIT
        else:
            self.StatusReg &= ~HALT_ON_ERROR_BIT & M32

    # -- timers (t414b.occ 429-435, 602-630, 667-769) ------------------------
    @staticmethod
    def _later(t1, t2):
        """Later: wrap-safe 'T1 is after T2' (s32(T1-T2) > 0)."""
        return s32((t1 - t2) & M32) > 0

    def _tick_clocks(self):
        """One hi-clock tick per committed instruction / idle iteration.

        TN51 ratio (Phase 3d): hi-pri clock ticks every quantum, lo-pri
        clock every 64th quantum (a 6-bit phase divider rolls over) —
        1:64 in every mode, virtual quantum included. sttimer loads both
        clocks independently (the 38-bit single-counter idea cannot honor
        its dual write - see docs/architecture.md). No ticks during multi-cycle
        machinery; the phase divider is internal state, untouched by
        sttimer (deterministic, identical in the RTL).
        """
        self.ClockReg[0] = (self.ClockReg[0] + 1) & M32
        self._phase = (self._phase + 1) & 0x3F
        if self._phase == 0:
            self.ClockReg[1] = (self.ClockReg[1] + 1) & M32
        # SliceCount: one increment per 1024 ticks (github:pahihu/t4
        # update_time: every 16 units of 64us -> 1024us). The divider wraps
        # continuously and is NOT reset when a timeslice fires; only
        # SliceCount is cleared, in _timeslice. Only ticks while a process is
        # running count - idle-loop ticks depend on the transport timing
        # (serial link vs the golden's functional engine) and are invisible
        # to the trace, so counting them would make SliceCount - and thus the
        # first timeslice - model-dependent.
        if self.timeslice_enable and self.Wptr != NOT_PROCESS_P:
            self._slice_ticks = (self._slice_ticks + 1) & 0xFFFF
            if self._slice_ticks == 1024:
                self._slice_ticks = 0
                if self.SliceCount < 2:
                    self.SliceCount += 1

    def _handle_timer_request(self, queue):
        """HandleTimerRequest: pop queue `queue`'s front and wake it."""
        self.TEnabled[queue] = False
        front = self.rword(TIMER_BASE + 4 * queue)
        second = self.rword(front + 4 * TLINK_S)
        self.wword(front + 4 * TLINK_S, TIME_SET_P)
        self.wword(TIMER_BASE + 4 * queue, second)
        if second != NOT_PROCESS_P:
            self.TNextReg[queue] = self.rword(second + 4 * TIME_S)
            self.TEnabled[queue] = True
        status = self.rword(front + 4 * POINTER_S)
        if status == READY_P:
            return
        if status == WAITING_P:
            self.wword(front + 4 * POINTER_S, READY_P)
            self._run(front | queue)

    def _delete_timer(self):
        """Remove the running process (Wptr) from its priority timer queue.

        Folds the microcode's DeleteFirstStep + (main-loop) DeleteMiddleStep*
        + DeleteFinalStep (t414b.occ 723-768) into one step, exactly as
        _insert_timer folds InsertFirst/Middle/Final. On return
        B = the (new) queue head and C = the removed node's successor - the
        register state the microcode's walk leaves behind. The process's
        TLink.s is reset to TimeNotSet.p.
        """
        self.StatusReg |= TIME_DEL_BIT
        self.TEnabled[self.Priority] = False
        # previous is always the address of the link word whose value points
        # at the candidate node (DeleteTest's `previous`).
        previous = TIMER_BASE + 4 * self.Priority
        while True:
            subsequent = self.rword(previous)
            if subsequent == self.Wptr:
                break
            # DeleteMiddleStep: previous := AtWord(subsequent, TLink.s)
            previous = (subsequent + 4 * TLINK_S) & M32
        # DeleteFinalStep(previous, subsequent)
        subsequent = self.rword(self.Wptr + 4 * TLINK_S)
        self.wword(previous, subsequent)
        self.wword(self.Wptr + 4 * TLINK_S, TIME_NOT_SET_P)
        head = self.rword(TIMER_BASE + 4 * self.Priority)
        if head != NOT_PROCESS_P:
            self.TNextReg[self.Priority] = self.rword(head + 4 * TIME_S)
            self.TEnabled[self.Priority] = True
        self.StatusReg &= ~TIME_DEL_BIT & M32
        self.B = head
        self.C = subsequent

    def _insert_timer(self, time):
        """Atomic timer-queue insert (InsertFirst/Test/Middle/Final merged).

        The microcode links one node per main-loop slot (TimeInsBit) so
        hi-priority events can preempt mid-insert. Instruction-accurate
        simplification: perform it atomically - TimeInsBit is transient
        and the merged writes are identical (see docs/architecture.md). Leaves
        A=time, B=new queue head, C=node linked after Wptr (or NotProcess.p).
        """
        self.StatusReg |= TIME_INS_BIT
        self.wword(self.Wptr + 4 * STATE_S, WAITING_P)
        self.wword(self.Wptr + 4 * TIME_S, time)
        previous = TIMER_BASE + 4 * self.Priority
        while True:
            subsequent = self.rword(previous)
            if subsequent == NOT_PROCESS_P:
                break
            if not self._later(time, self.rword(subsequent + 4 * TIME_S)):
                break
            previous = (subsequent + 4 * TLINK_S) & M32
        # InsertFinalStep
        self.wword(previous, self.Wptr)
        self.wword(self.Wptr + 4 * TLINK_S, subsequent)
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self.B = self.rword(TIMER_BASE + 4 * self.Priority)
        self.TNextReg[self.Priority] = self.rword(self.B + 4 * TIME_S)
        self.TEnabled[self.Priority] = True
        self.StatusReg &= ~TIME_INS_BIT & M32
        self.StatusReg |= GOTO_SNP_BIT
        self.C = subsequent

    # -- scheduler (t414b.occ 472-969) ---------------------------------------
    def _update_wdesc(self, new):
        """UpdateWdescReg: install a workspace descriptor (bit 0 = priority)."""
        self.WdescReg = new & M32
        self.Wptr = self.WdescReg & 0xFFFFFFFE
        self.Priority = self.WdescReg & 1

    def _enqueue(self, proc, level):
        """Enqueue: append a process at the BACK of queue `level`."""
        if self.FptrReg[level] == NOT_PROCESS_P:
            self.FptrReg[level] = proc
        else:
            self.wword(self.BptrReg[level] + 4 * LINK_S, proc)
        self.BptrReg[level] = proc

    def _dequeue(self, level):
        """Dequeue: take from the FRONT and install the descriptor."""
        self._update_wdesc(self.FptrReg[level] | level)
        if self.FptrReg[level] == self.BptrReg[level]:
            self.FptrReg[level] = NOT_PROCESS_P
        else:
            self.FptrReg[level] = self.rword(self.FptrReg[level] + 4 * LINK_S)

    def _activate(self):
        """ActivateProcess: Oreg := 0; Iptr := mem[Wptr + Iptr.s]."""
        self.Oreg = 0
        self.Iptr = self.rword(self.Wptr + 4 * IPTR_S)

    def _save_registers(self, save_ereg):
        """SaveRegisters: processor state to the SaveBase area.

        The Wdesc slot is stored unconditionally; the rest only when a real
        (low-priority) process was interrupted. Ereg exists only for
        interrupted block moves (Phase 4 MoveBit support).
        """
        self.wword(SAVE_BASE + 4 * WDESC_INT_SAVE, self.WdescReg)
        if self.WdescReg != (NOT_PROCESS_P | 1):
            self.wword(SAVE_BASE + 4 * IPTR_INT_SAVE, self.Iptr)
            self.wword(SAVE_BASE + 4 * A_INT_SAVE, self.A)
            self.wword(SAVE_BASE + 4 * B_INT_SAVE, self.B)
            self.wword(SAVE_BASE + 4 * C_INT_SAVE, self.C)
            self.wword(SAVE_BASE + 4 * STATUS_INT_SAVE, self.StatusReg)
        if save_ereg:
            # In-flight block move. Slots 6..9 hold either the 1D cursor
            # (Ereg + src/dst/len) or the 2D cursor (column + src/dst/rows),
            # selected by MOVE2D_BIT; the other fields are re-derived from the
            # registers/workspace on resume.
            if self.StatusReg & MOVE2D_BIT:
                self.wword(SAVE_BASE + 4 * EREG_INT_SAVE, self.m2d_col)
                self.wword(SAVE_BASE + 4 * BM_SRC_INT_SAVE, self.m2d_src)
                self.wword(SAVE_BASE + 4 * BM_DST_INT_SAVE, self.m2d_dst)
                self.wword(SAVE_BASE + 4 * BM_LEN_INT_SAVE, self.m2d_rows)
            else:
                self.wword(SAVE_BASE + 4 * EREG_INT_SAVE, self.Ereg)
                self.wword(SAVE_BASE + 4 * BM_SRC_INT_SAVE, self.bm_src)
                self.wword(SAVE_BASE + 4 * BM_DST_INT_SAVE, self.bm_dst)
                self.wword(SAVE_BASE + 4 * BM_LEN_INT_SAVE, self.bm_len)

    def _restore_registers(self):
        """RestoreRegisters: load processor state back from SaveBase."""
        temp = self.rword(SAVE_BASE + 4 * WDESC_INT_SAVE)
        if (self.include_t805_fpu and self.Priority == 0 and temp & 1
                and temp != (NOT_PROCESS_P | 1)):
            self.fpu.restore_auxiliary()
        self._update_wdesc(temp)
        if self.WdescReg != (NOT_PROCESS_P | 1):
            self.Iptr = self.rword(SAVE_BASE + 4 * IPTR_INT_SAVE)
            self.A = self.rword(SAVE_BASE + 4 * A_INT_SAVE)
            self.B = self.rword(SAVE_BASE + 4 * B_INT_SAVE)
            self.C = self.rword(SAVE_BASE + 4 * C_INT_SAVE)
            self.StatusReg = self.rword(SAVE_BASE + 4 * STATUS_INT_SAVE)
        if self.StatusReg & MOVE_BIT:
            if self.StatusReg & MOVE2D_BIT:
                self.m2d_col = self.rword(SAVE_BASE + 4 * EREG_INT_SAVE)
                self.m2d_src = self.rword(SAVE_BASE + 4 * BM_SRC_INT_SAVE)
                self.m2d_dst = self.rword(SAVE_BASE + 4 * BM_DST_INT_SAVE)
                self.m2d_rows = self.rword(SAVE_BASE + 4 * BM_LEN_INT_SAVE)
            else:
                self.Ereg = self.rword(SAVE_BASE + 4 * EREG_INT_SAVE)
                self.bm_src = self.rword(SAVE_BASE + 4 * BM_SRC_INT_SAVE)
                self.bm_dst = self.rword(SAVE_BASE + 4 * BM_DST_INT_SAVE)
                self.bm_len = self.rword(SAVE_BASE + 4 * BM_LEN_INT_SAVE)

    def _run(self, proc_desc):
        """Run: start/queue a process (3 cases; never stores Iptr.s)."""
        proc_priority = proc_desc & 1
        proc_ptr = proc_desc & 0xFFFFFFFE
        if self.Priority == 0:
            # machine at high priority: queue the newcomer
            self._enqueue(proc_ptr, proc_priority)
        else:
            if proc_priority == 0:
                # machine low, process high: preempt inline. Numeric FP
                # instructions complete atomically before this transition.
                # T805 section 3 saves an interrupted running low process,
                # not retained FP values left by a blocked/idle process.
                if self.include_t805_fpu and self.Wptr != NOT_PROCESS_P:
                    self.fpu.save_auxiliary()
                self._save_registers((self.StatusReg & MOVE_BIT) != 0)
                self._update_wdesc(proc_desc)
                self.StatusReg &= (ERROR_FLAG | HALT_ON_ERROR_BIT)
                self._activate()
            elif self.Wptr == NOT_PROCESS_P:
                # machine idle: take it directly
                self._update_wdesc(proc_desc)
                self._activate()
            else:
                self._enqueue(proc_ptr, 1)

    def _timeslice(self):
        """TimeSlice: requeue the running low-priority process (j/lend only).

        Called from the `j` path and from `lend`'s loop-continue branch,
        mirroring github:pahihu/t4 D_check() (p.c ~4737): a high-priority
        process is never timesliced; otherwise when SliceCount has reached 2
        the process's Iptr is saved into its workspace, it is appended to the
        low-priority queue, SliceCount is cleared and GotoSNP is requested.
        """
        if self.Priority == 0:
            return
        if self.SliceCount < 2:
            return
        self.SliceCount = 0
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self._enqueue(self.Wptr, 1)
        self.StatusReg |= GOTO_SNP_BIT

    def _start_next_process(self):
        """StartNextProcess: dispatch after a deschedule (t414b.occ 932-969)."""
        self.StatusReg &= ~GOTO_SNP_BIT & M32
        if self.Priority == 0:
            if self.FptrReg[0] != NOT_PROCESS_P:
                self._dequeue(0)
                self._activate()
            else:
                self._restore_registers()
                if self.Wptr == NOT_PROCESS_P and self.FptrReg[1] != NOT_PROCESS_P:
                    self._dequeue(1)
                    self._activate()
                elif self.Wptr == NOT_PROCESS_P:
                    pass                      # nothing runnable: idle
                elif self.StatusReg & MOVE_BIT:
                    # interrupted block move: resume it (BlockMoveFirstStep
                    # with Creg/Breg/Areg; t414b.occ 956-957). The cursor was
                    # restored from SaveBase by _restore_registers.
                    if self.StatusReg & MOVE2D_BIT:
                        self._move2d_run()
                    else:
                        self._block_move_run()
        else:
            if self.FptrReg[1] != NOT_PROCESS_P:
                self._dequeue(1)
                self._activate()
            else:
                self._halt_snapshot_valid = False
                self._update_wdesc(NOT_PROCESS_P | 1)   # idle descriptor

    @property
    def fp_error(self):
        """Compatibility access to the FPU's independent sticky error flag."""
        return self.fpu.error

    @fp_error.setter
    def fp_error(self, value):
        self.fpu.error = bool(value)

    # -- memory -------------------------------------------------------------
    def rword(self, addr):
        return self.mem.r32(addr)

    def wword(self, addr, val):
        self._writes.append((addr & M32, self.mem.r32(addr), val & M32))
        self.mem.w32(addr, val)

    def rbyte(self, addr):
        return self.mem.r8(addr)

    def wbyte(self, addr, val):
        self._writes.append((addr & M32, self.mem.r8(addr), val & 0xFF))
        self.mem.w8(addr, val)

    # -- register stack helpers ---------------------------------------------
    def push(self, v):
        self.C, self.B, self.A = self.B, self.A, v & M32

    def pop(self):
        self.A, self.B = self.B, self.C          # C unchanged (per t414b.occ cj)

    def _overflow(self, v):
        if not -0x80000000 <= v <= 0x7FFFFFFF:
            self.error = True
        return v & M32

    # -- execution ----------------------------------------------------------
    def step(self):
        """Execute one instruction or one idle/service iteration.

        A pending scheduler switch (GotoSNPBit) is serviced first, with no
        trace record of its own; the same applies to timer expiries and
        link-engine events - switches, firings and event handling are
        invisible, their memory writes are attributed to the next executed
        instruction's record (the RTL harness collects wr-channel pulses
        the same way).

        Boundary service mirrors the microcode main loop's PRI ALT order
        (t414b.occ 2165-2190): GotoSNP, hi-pri timer, link events targeted
        at priority 0, lo-pri timer, link events targeted at priority 1,
        then one instruction. While a process runs every service is
        tick-free (the RTL re-checks them at each instruction boundary);
        when idle, each iteration ticks the clocks once and performs at
        most one service before the halt decision (the RTL StIdle loop).

        Clock policy: one tick per committed instruction and per idle
        iteration. Timer expiry is checked at instruction boundaries
        (instruction-accurate simplification of the microcode's mid-op
        preemption - see docs/architecture.md).
        """
        if self.bootstrap_waiting or self._bootstrap_reset_held:
            return None
        if self.bootfromrom and self.analysed and self.analyse:
            return None
        self._writes = self._carry_writes
        self._carry_writes = []
        # EventReq level handling (t425.pdf section 6): a low input re-arms the
        # edge latch and drops EventAck; EventAck follows EventReq low.
        self._service_event_level()
        # engine transport: DMA runs to quiescence at every boundary; its
        # RAM writes are invisible and completions only raise pending
        # events, consumed below (like timer fires)
        self.engine.pump()
        if self.debug_stopped:
            # Architectural halt stops CPU scheduling and instruction fetch,
            # while outstanding transport still retires independently.
            return None
        while True:
            if self.StatusReg & GOTO_SNP_BIT:
                self._start_next_process()
                continue
            if self.Wptr == NOT_PROCESS_P:
                # idle: one tick, at most one service, then the decision
                self._tick_clocks()
                if self.TEnabled[0] and self.TimerIntEnabled[0] \
                        and ((self.ClockReg[0] - self.TNextReg[0]) & M32) < 0x80000000:
                    self._handle_timer_request(0)
                elif self._engine_consume(0):
                    pass
                elif self._event_consume(0):
                    pass
                elif self.TEnabled[1] and self.TimerIntEnabled[1] \
                        and ((self.ClockReg[1] - self.TNextReg[1]) & M32) < 0x80000000:
                    self._handle_timer_request(1)
                elif self._engine_consume(1):
                    pass
                elif self._event_consume(1):
                    pass
                if self.Wptr == NOT_PROCESS_P:
                    if not (self.TEnabled[0] or self.TEnabled[1]) \
                            and not self.engine.busy() \
                            and not self.event_waiting and not self.event_enabled:
                        # nothing runnable and nothing pending: real
                        # hardware idles; the model halts. A process parked
                        # on the event channel keeps the machine alive.
                        self.halted = True
                        self._halt_snapshot_valid = False
                        self._writes = []
                        self._carry_writes = []
                    else:
                        # keep accumulated writes for the instruction that
                        # eventually resumes
                        self._carry_writes = self._writes
                    return None
                # a service woke a process: fall into the tick-free
                # running services below, then execute
                continue
            # machine running: tick-free boundary services
            if self.TEnabled[0] and self.TimerIntEnabled[0] \
                    and ((self.ClockReg[0] - self.TNextReg[0]) & M32) < 0x80000000:
                self._handle_timer_request(0)
                continue
            if self._engine_consume(0):
                continue
            if self._event_consume(0):
                continue
            if self.Priority == 1:
                if self.TEnabled[1] and self.TimerIntEnabled[1] \
                        and ((self.ClockReg[1] - self.TNextReg[1]) & M32) < 0x80000000:
                    self._handle_timer_request(1)
                    continue
                if self._engine_consume(1):
                    continue
                if self._event_consume(1):
                    continue
            if self.StatusReg & MOVE_BIT:
                # A stale Ready/Run request may not activate another process.
                # Finish the committed move before decoding its successor.
                if self.StatusReg & MOVE2D_BIT:
                    self._move2d_run()
                else:
                    self._block_move_run()
                if self.StatusReg & MOVE_BIT:
                    continue
            break
        pc = self.Iptr
        issue_wdesc = self.WdescReg
        next_iptr, fn, op = decode_next(self._mem_bytes_view, pc)
        self.Iptr = next_iptr & M32
        if fn == F_OPR:
            self._secondary(op)
        else:
            self._direct(fn, op)
        rec = {
            'pc': pc, 'fn': fn, 'op': op,
            'mnem': FNAMES[fn] if fn != F_OPR else 'opr',
            'A': self.A, 'B': self.B, 'C': self.C,
            'Wptr': self.Wptr, 'Iptr': self.Iptr,
            'writes': self._writes,
        }
        if fn == F_OPR and op == 0x1FF:
            # START's record commits before its bootstrap handoff, as in RTL.
            rec.update(zip(('A', 'B', 'C', 'Wptr'), self._start_trace))
        if (self.include_t805_fpu and fn == F_OPR
                and SECNAMES.get(op) in T805_FPU_OPS):
            self.fp_trace.append({
                'version': 1, 'commit': len(self.trace), 'pc': pc,
                'op': op, 'wdesc': issue_wdesc, **self.fpu.snapshot(),
            })
        self.trace.append(rec)
        self._tick_clocks()
        # Phase 7 halts: HaltOnError (Error rose while HaltOnError set) and the
        # Analyse descheduling halt. Both stop after the instruction's record
        # is emitted; the RTL mirrors this (commit then StHalt).
        if self.error_halt:
            self.error_halt = False
            # T425 3.9 specifies I two bytes after the Error-setting opcode.
            # Interpret prefixed encodings relative to their final opcode byte;
            # this convention is not independently silicon-qualified.
            self.Iptr = (self.Iptr + 1) & M32
            self._analyse_iptr = self.Iptr
            self._analyse_wdesc = self.WdescReg
            self._halt_snapshot_valid = True
            self.debug_stopped = True
            self.halted = True
        elif self.analyse and self._is_desched(fn, op):
            self.analysed = True
            self._analyse_iptr = self.Iptr
            self._analyse_wdesc = self.WdescReg
            self._halt_snapshot_valid = True
            self.debug_stopped = True
            self.halted = True
        return rec

    @staticmethod
    def _is_desched(fn, op):
        """True if the executed instruction is a t425.pdf 3.8 descheduling
        point (the Analyse halt lands on the next one)."""
        if fn == F['j']:
            return True
        return fn == F_OPR and op in DESCHED_OPS

    def run(self, steps):
        for _ in range(steps):
            self.step()
            if self.halted:
                break

    # memory view shim: decode_next wants byte indexing
    class _ByteView:
        def __init__(self, mem):
            self.mem = mem

        def __getitem__(self, addr):
            return self.mem.r8(addr)

    @property
    def _mem_bytes_view(self):
        return Machine._ByteView(self.mem)

    # -- direct instructions (t414b.occ Primary()) ---------------------------
    def _direct(self, fn, op):
        if fn == F['ldl']:
            self.push(self.rword(self.Wptr + 4 * op))
        elif fn == F['stl']:
            self.wword(self.Wptr + 4 * op, self.A)
            self.A, self.B = self.B, self.C
        elif fn == F['ldlp']:
            self.push(self.Wptr + 4 * op)
        elif fn == F['ldnl']:
            self.A = self.rword(self.A + 4 * op)
        elif fn == F['stnl']:
            self.wword(self.A + 4 * op, self.B)
            # T425C TVS2: discarded B duplicates C; microcode leaves B.
            self.A = self.B = self.C
        elif fn == F['ldnlp']:
            self.A = (self.A + 4 * op) & M32
        elif fn == F['eqc']:
            self.A = MACHINE_TRUE if self.A == op else MACHINE_FALSE
        elif fn == F['ldc']:
            self.push(op)
        elif fn == F['adc']:
            # operand is sign-extended (RTL: {op[31], op}); unsigned op here
            # would falsely flag overflow on negative constants
            self.A = self._overflow(s32(self.A) + s32(op))
        elif fn == F['j']:
            # j0 breakpoint (tn61): when EnableJ0BreakFlag is set a j whose
            # operand register is 0 swaps the process context instead of
            # jumping; otherwise j0 is an ordinary (possibly timeslicing) jump.
            if op == 0 and self.j0break:
                self._break_swap()
            else:
                self.Iptr = (self.Iptr + op) & M32
                self._timeslice()
        elif fn == F['cj']:
            if self.A == 0:
                self.Iptr = (self.Iptr + op) & M32
            else:
                self.pop()
        elif fn == F['call']:
            self.wword(self.Wptr - 4, self.C)
            self.wword(self.Wptr - 8, self.B)
            self.wword(self.Wptr - 12, self.A)
            self.wword(self.Wptr - 16, self.Iptr)
            self.A = self.Iptr
            self._update_wdesc(((self.Wptr - 16) & M32) | self.Priority)
            self.Iptr = (self.Iptr + op) & M32
        elif fn == F['ajw']:
            self._update_wdesc(((self.Wptr + 4 * op) & M32) | self.Priority)
        else:
            raise NotImplementedError(f"direct fn {fn:#x} ({FNAMES.get(fn)})")

    # -- secondary instructions (t414b.occ Secondary()) ----------------------
    # The undocumented register-test group, gated by INCLUDE_TEST_OPS.
    _TEST_OPS = TEST_OPS
    _T800_OPS = T800_OPS

    def _secondary(self, op):
        name = SECNAMES.get(op, f"opr_{op:#x}")
        restriction = secondary_unavailability(
            name, include_test_ops=self.include_test_ops,
            include_t800_ops=self.include_t800_ops,
            include_t805_fpu=self.include_t805_fpu)
        if restriction:
            raise NotImplementedError(f"secondary op {name} ({op:#x}) {restriction}")
        try:
            handler = self._SEC_HANDLERS[name]
        except KeyError:
            raise NotImplementedError(f"secondary op {name} ({op:#x})")
        handler(self)

    def _op_rev(self):
        self.Oreg = self.A
        self.A, self.B = self.B, self.Oreg

    def _op_ldpi(self):
        self.A = (self.Iptr + s32(self.A)) & M32

    def _op_gajw(self):
        temp = self.Wptr
        self._update_wdesc(self.A | self.Priority)
        self.A = temp

    def _op_gcall(self):
        temp = self.Iptr
        self.Iptr = self.A
        self.A = temp

    def _op_mint(self):
        self.push(MIN_INT)

    def _op_bsub(self):
        self.A = (self.A + s32(self.B)) & M32
        self.B = self.C

    def _op_wsub(self):
        self.A = (self.A + 4 * s32(self.B)) & M32
        self.B = self.C

    def _op_bcnt(self):
        self.A = (self.A * 4) & M32

    def _op_lb(self):
        self.A = self.rbyte(self.A)

    def _op_sb(self):
        self.wbyte(self.A, self.B)
        # T425C TVS2 captures discarded tails B=old address, C=0.
        # Only A is live after the two-operand store in the ISA contract.
        self.A, self.B, self.C = self.C, self.A, 0

    def _op_and(self):
        self.A &= self.B
        self.B = self.C

    def _op_or(self):
        self.A = self.B | self.A
        self.B = self.C

    def _op_xor(self):
        self.A = self.B ^ self.A
        self.B = self.C

    def _op_not(self):
        self.A = ~self.A & M32

    def _op_shl(self):
        n = self.A
        self.A = ((self.B << n) & M32) if n < 32 else 0
        self.B = self.C

    def _op_shr(self):
        n = self.A
        self.A = self.B >> n if n < 32 else 0
        self.B = self.C

    def _op_add(self):
        self.A = self._overflow(s32(self.B) + s32(self.A))
        self.B = self.C

    def _op_sub(self):
        self.A = self._overflow(s32(self.B) - s32(self.A))
        self.B = self.C

    def _op_mul(self):
        self.A = self._overflow(s32(self.B) * s32(self.A))
        self.B = self.C

    def _op_diff(self):
        self.A = (self.B - self.A) & M32
        self.B = self.C

    def _op_sum(self):
        self.A = (self.B + self.A) & M32
        self.B = self.C

    def _op_prod(self):
        self.A = (self.B * self.A) & M32
        self.B = self.C

    def _op_postnormsn(self):
        # t414b.occ 2033-2061, with Range = 2^32 for 32-bit registers.
        exponent = s32(self.rword(self.Wptr)) - s32(self.C)
        pair = (self.B << 32) | self.A
        if exponent < -23:
            self.A = self.B = self.C = 0
        elif exponent < 1:
            pair >>= 1 - exponent
            self.A = ((pair & M32) | self.A) & M32
            self.B = (pair >> 32) & M32
            self.C = 0
        else:
            self.C = min(exponent, 255)

    def _op_fmul(self):
        # ACWG 5.3.6: nearest signed Q1.31, ties to even. Correct the
        # TwoToThe31/30 shift typo in t414b.occ's fractional multiply.
        product = s32(self.B) * s32(self.A)
        floor, residue = divmod(product, 1 << 31)
        unrounded = floor & M32
        if residue > (1 << 30) or (residue == (1 << 30) and floor & 1):
            floor += 1
        if self.A == MIN_INT and self.B == MIN_INT:
            self.error = True
        self.A = floor & M32
        self.B = self.C
        self.C = unrounded  # observed silicon value; ACWG leaves C undefined

    def _op_gt(self):
        self.A = MACHINE_TRUE if s32(self.B) > s32(self.A) else MACHINE_FALSE
        self.B = self.C

    def _op_csub0(self):
        if self.B >= self.A:                       # unsigned compare (t414b.occ)
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_testerr(self):
        self.push(MACHINE_FALSE if self.error else MACHINE_TRUE)
        self.error = False

    def _op_seterr(self):
        self.error = True

    def _op_ret(self):
        self.Iptr = self.rword(self.Wptr)          # slot 0: return address
        self._update_wdesc(((self.Wptr + 16) & M32) | self.Priority)

    def _op_div(self):
        divisor = abs(s32(self.A))
        old_c = self.C
        if (self.B == MIN_INT and self.A == 0xFFFFFFFF) or self.A == 0:
            self.error = True  # silicon keeps A (zero divisor gives zero)
        else:
            q, remainder = divmod(abs(s32(self.B)), divisor)
            self.C = (remainder - (divisor if q % 2 == 0 else 0)) & M32
            if (s32(self.B) < 0) != (s32(self.A) < 0):
                q = -q
            self.A = q & M32
        self.B = old_c

    def _op_rem(self):
        # ACWG p135 erratum removes the MinInt/-1 remainder error term.
        old_c = self.C
        if self.A == 0:
            self.error = True
            self.A = self.B  # silicon's undefined error-result compatibility
        else:
            remainder = abs(s32(self.B)) % abs(s32(self.A))
            self.A = (remainder if s32(self.B) >= 0 else -remainder) & M32
            self.C = remainder  # unsigned silicon C, even for negative A
        self.B = old_c

    def _op_wcnt(self):
        self.C = self.B
        self.B = self.A & 3
        self.A = (s32(self.A) >> 2) & M32          # arithmetic shift

    def _op_ccnt1(self):
        if self.B == 0 or self.B > self.A:         # unsigned compare
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_clrhalterr(self):
        self.halterr = False

    def _op_sethalterr(self):
        self.halterr = True

    def _op_testhalterr(self):
        self.push(MACHINE_TRUE if self.halterr else MACHINE_FALSE)

    def _op_xword(self):
        # Part-word sign extension: A is a positive power-of-two sign bit
        # in the defined domain. UnSign in t414b.occ means reinterpret as
        # unsigned, not absolute value. Measured T425A uses this bit-fill
        # behavior also for noncanonical B; negative A evidence is MININT.
        a, b = self.A & M32, self.B & M32
        # T425C TVS2 noncanonical A captures a -2*A fill mask.
        # This is unchanged for power-of-two bounds with their sign bit set.
        self.A = (b | ((-2 * a) & M32)) if (b & a) else b
        self.B = self.C

    def _op_cword(self):
        # o.cword (t414b.occ 1775): UnSign(Areg); error unless B is in the
        # valid signed range [-|A|, |A|-1], i.e. error iff |A| <= B < 2^32-|A|.
        # This is the AND-shape correction of the published OR (FINDINGS F2).
        au = self.A if not (self.A & 0x80000000) else ((-self.A) & M32)
        bu = self.B & M32
        if au <= bu < ((-au) & M32):
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_xdble(self):
        self.C = self.B
        self.B = 0xFFFFFFFF if s32(self.A) < 0 else 0

    def _op_csngl(self):
        if (s32(self.A) < 0 and self.B != 0xFFFFFFFF) or \
           (s32(self.A) >= 0 and self.B != 0):
            self.error = True
        self.B = self.C

    def _op_ladd(self):
        t = s32(self.B) + s32(self.A) + (self.C & 1)
        self.A = self._overflow(t)

    def _op_lsub(self):
        t = s32(self.B) - s32(self.A) - (self.C & 1)
        self.A = self._overflow(t)

    def _op_lsum(self):
        total = (self.B & M32) + (self.A & M32) + (self.C & 1)
        self.B = total >> 32
        self.A = total & M32

    def _op_ldiff(self):
        total = (self.B & M32) - (self.A & M32) - (self.C & 1)
        if total >= 0:
            self.B = 0
        else:
            total += 0x100000000
            self.B = 1
        self.A = total & M32

    def _op_lmul(self):
        # C is formally undefined. Measured T425A leaves the high result
        # there, matching B, after consuming the original C as the addend.
        prod = (self.B & M32) * (self.A & M32) + (self.C & M32)
        self.B = (prod >> 32) & M32
        self.A = prod & M32
        self.C = self.B

    def _op_ldiv(self):
        au, bu, cu = self.A & M32, self.B & M32, self.C & M32
        if cu >= au:
            self.error = True                      # quotient would overflow
            self.A, self.B = bu, cu  # silicon's unspecified error-result tail
        else:
            temp = (cu << 32) + bu
            self.B = (temp % au) & M32
            self.A = (temp // au) & M32
            self.C = self.B  # observed silicon repeats the remainder in C

    def _op_lshl(self):
        # C and counts >64 are undefined formally. Match measured T425A:
        # C duplicates result B; out-of-domain counts clear A/B/C, not Error.
        if self.A <= 64:
            temp = (((self.C & M32) << 32) | (self.B & M32)) << self.A
            self.A = temp & M32
            self.B = (temp >> 32) & M32
            self.C = self.B
        else:
            self.A = self.B = self.C = 0

    def _op_lshr(self):
        # Same T425A compatibility policy as lshl.
        if self.A <= 64:
            temp = ((self.C & M32) << 32) | (self.B & M32)
            temp >>= self.A
            self.A = temp & M32
            self.B = (temp >> 32) & M32
            self.C = self.B
        else:
            self.A = self.B = self.C = 0

    def _preempt_pending(self):
        """Copy checkpoint: service transport and observe high-priority wakes.

        ReadyRequest merely wakes an ALT; only an input consumes EventReq.
        Pending requests are dispatched by the shared boundary scheduler.
        """
        self._service_event_level()
        self.engine.pump()
        if self.Priority == 0:
            return False
        return ((self.TEnabled[0] and self.TimerIntEnabled[0]
                 and ((self.ClockReg[0] - self.TNextReg[0]) & M32) < 0x80000000)
                or self.engine.pending_hc(0) is not None
                or (self.event_req and self.event_req_seen_low
                    and self.event_pri == 0
                    and (self.event_waiting or
                         (self.event_enabled and not self.event_notified))))

    def _block_move_run(self):
        """Advance the in-flight block move one byte per step.

        Mirrors BlockMoveFirstStep/MiddleStep: one byte at a time (the golden
        model's byte-sequential policy, matching StMove/StChCopy), ticking the
        clocks per step (a move takes 2w+8 cycles, so a hi-priority timer can
        expire during it - t425.pdf 11.5 "a block move instruction can be
        interrupted by a high priority process"). On preemption the move is
        left suspended with MoveBit still set; `_block_move_finish` runs when
        the count reaches zero.
        """
        while self.bm_len > 0:
            if self._preempt_pending():
                # suspend: SaveRegisters journals the cursor + Ereg
                self.StatusReg |= MOVE_BIT
                return
            b = self.mem.r8(self.bm_src & M32)
            self.wbyte(self.bm_dst & M32, b)
            self.bm_src = (self.bm_src + 1) & M32
            self.bm_dst = (self.bm_dst + 1) & M32
            self.bm_len = (self.bm_len - 1) & M32
            self._tick_clocks()
        self._block_move_finish()

    def _block_move_finish(self):
        """BlockMoveFinalStep: clear MoveBit (and IOBit) and, for a channel
        rendezvous, Run(Ereg) afterwards (t414b.occ 847-860)."""
        if self.StatusReg & IO_BIT:
            self.StatusReg &= ~MOVE_BIT & M32
            self.StatusReg &= ~IO_BIT & M32
            self._run(self.Ereg)
        else:
            self.StatusReg &= ~MOVE_BIT & M32
            # T425C MOVE scratch-register compatibility, outside the defined
            # instruction results. Publish only after the copy completes,
            # including a resumed copy; private byte cursors stay unchanged.
            if s32(self.A) > 0:
                self.B = (self.B + ((self.A - 1 + (self.B & 3)) & ~3)) & M32
                self.C = (self.C + ((self.A - 1 + (self.C & 3)) & ~3)) & M32

    def _op_move(self):
        # Copy A bytes from C to B. Completion publishes measured T425C B/C
        # scratch tails; A stays unchanged. These are compatibility outcomes,
        # not additional guarantees for programs using destroyed registers.
        # The copy is interruptible: `_block_move_run` journals the cursor in
        # bm_* and suspends on a hi-priority event, resuming via
        # StartNextProcess (BlockMoveFirstStep). Byte-sequential; overlapping
        # regions follow the read-as-you-go order (non-overlapping is tested).
        length = s32(self.A)
        if length <= 0:
            return                          # BlockMoveFinalStep: nothing to do
        self.StatusReg |= MOVE_BIT
        self.bm_src = self.C & M32          # .occ: source = Creg
        self.bm_dst = self.B & M32          # .occ: dest   = Breg
        self.bm_len = length & M32
        self._block_move_run()

    def _op_norm(self):
        v = ((self.B & M32) << 32) | (self.A & M32)
        if v == 0:
            self.C = 64
        else:
            self.C = 0
            while not (v & 0x8000000000000000):
                v = (v << 1) & 0xFFFFFFFFFFFFFFFF
                self.C += 1
            self.B = (v >> 32) & M32
            self.A = v & M32

    # -- scheduler ops (t414b.occ 1469-1502, 1297-1306, 1239-1253) ----------
    def _op_startp(self):
        # start process: A=workspace, B=byte offset from the next instruction
        temp = (self.Iptr + s32(self.B)) & M32     # AtByte(Iptr, Breg)
        self.wword(self.A + 4 * IPTR_S, temp)
        self._run(self.A | self.Priority)

    def _op_endp(self):
        # end process: A = {loop-Iptr, count} record
        temp = self.rword(self.A + 4)
        if temp == 1:
            self.Iptr = self.rword(self.A)         # continue after the PAR
            self._update_wdesc(self.A | self.Priority)
        else:
            self.wword(self.A + 4, (temp - 1) & M32)
            self.StatusReg |= GOTO_SNP_BIT         # this process ends

    def _op_runp(self):
        # run process: A = full descriptor (priority in bit 0)
        self._run(self.A)

    def _op_stopp(self):
        # stop process: save Iptr and deschedule
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self.StatusReg |= GOTO_SNP_BIT

    def _op_ldpri(self):
        self.C, self.B, self.A = self.B, self.A, self.Priority

    def _op_stoperr(self):
        # stop on error: if the error flag is set, behave like stopp
        if self.error:
            self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
            self.StatusReg |= GOTO_SNP_BIT

    def _op_lend(self):
        # loop end: replicated-loop bookkeeping; B = {loop-Iptr, count} record,
        # A = loop-body byte length. Re-enter the loop while the count stays > 0.
        # github:pahihu/t4 p.c case 0x21 calls D_check() only on the continue
        # branch; the loop-finished branch does NOT timeslice.
        creg = (self.rword(self.B + 4) - 1) & M32
        self.wword(self.B + 4, creg)
        if s32(creg) > 0:
            creg = (self.rword(self.B) + 1) & M32
            self.wword(self.B, creg)
            self.Iptr = (self.Iptr - s32(self.A)) & M32   # AtByte(Iptr, -Areg)
            self._timeslice()

    # -- queue-pointer stores (t425.pdf table 11.10 "Processor initialisation
    # operation codes"). Despite FINDINGS F13's "FP register" naming, these
    # store A into the scheduler queue front/back registers and pop the stack:
    #   sthf (0x18) = store high-priority front, sthb (0x50) = high back,
    #   stlf (0x1C) = store low-priority front,  stlb (0x17) = low back.
    # Verified against the pahihu t4 emulator (p.c cases 0x17/0x18/0x1c/0x50:
    # FPtrReg[0|1] = A / BPtrReg[0|1] = A; A := B; B := C).
    def _op_sthf(self):
        self.FptrReg[0] = self.A
        self.pop()

    def _op_sthb(self):
        self.BptrReg[0] = self.A
        self.pop()

    def _op_stlf(self):
        self.FptrReg[1] = self.A
        self.pop()

    def _op_stlb(self):
        self.BptrReg[1] = self.A
        self.pop()

    def _op_roundsn(self):
        """Round/pack single, ties to even (t414b.occ 2010–2031).

        B/C are formally undefined; preserve measured T425A results for
        register-test compatibility, including its intermediate value in C.
        """
        guard, fraction, exponent = self.A, self.B, self.C
        if s32(exponent) < 255:
            packed = ((s32(exponent) << 23) +
                      ((fraction & 0x7FFFFFFF) >> 8)) & M32
            if (fraction & 0x80) and (guard or (fraction & 0x7F) or (packed & 1)):
                packed = (packed + 1) & M32
            self.A = self.B = packed
            self.C = (exponent & M32) >> 9
        else:
            self.A = 0x7F800000
            self.C = (fraction << 1) & M32

    def _op_unpacksn(self):
        """Unpack and classify a single (t414b.occ 1979–2008).

        Normal fractions include bit 31, contrary to ACWG 7.11.1 prose.
        Silicon vectors correct the sketch fraction shift from nine to eight.
        """
        exponent = (self.A >> 23) & 0xFF
        fraction = (self.A & 0x007FFFFF) << 8
        kind = 1
        if exponent == 0:
            if fraction == 0:
                kind = 0
            else:
                exponent = 1
        elif exponent == 0xFF:
            kind = 2 if fraction == 0 else 3
        else:
            fraction |= 0x80000000
        self.C = ((self.B << 2) + kind) & M32
        self.A, self.B = fraction, exponent

    def _op_cflerr(self):
        """Set sticky Error for either infinity or any NaN; preserve stack.

        ACWG 7.11.3; t414b.occ 2069–2074.
        """
        if (self.A & 0x7F800000) == 0x7F800000:
            self.error = True

    def _op_ldinf(self):
        """Push positive IEEE single infinity (t414b.occ 2063–2067)."""
        self.push(0x7F800000)

    def _op_fptesterr(self):
        """fptesterr (0x9C): on the T425 (no FPU) this loads TRUE
        (t425.pdf table 11.30 "load value true (FPU not present)"). Push,
        matching the pahihu emulator case 0x9c (A := 1; C := B; B := A).
        With the T805 FPU gate, ACWG p.157 instead pushes !FP_Error and
        clears FP_Error independently of the CPU error flag.
        """
        if self.include_t805_fpu:
            self.push(int(not self.fp_error))
            self.fp_error = False
            self.fpu.rounding = ROUND_NEAREST
        else:
            self.push(MACHINE_TRUE)

    def _op_fpchkerror(self):
        """T805 section 12.6: propagate FP_Error to sticky CPU Error."""
        if self.fp_error:
            self.error = True
        self.fpu.rounding = ROUND_NEAREST

    _FP_ROUND_SELECTORS = {
        0x22: ROUND_NEAREST, 0x06: ROUND_ZERO,
        0x04: ROUND_POSITIVE, 0x05: ROUND_NEGATIVE,
    }

    def _op_fpentry(self):
        """ACWG pp. 150, 157: controls consume their selector in A.

        C is undefined after fpentry; preserve it as the deterministic model
        convention. Unknown selectors remain explicitly unimplemented.
        """
        selector = self.A
        if selector == T805_FPENTRY_SELECTORS['fpuseterr']:
            self.fp_error = True
        elif selector == T805_FPENTRY_SELECTORS['fpuclrerr']:
            self.fp_error = False
        elif selector in self._FP_ROUND_SELECTORS:
            self.fpu.rounding = self._FP_ROUND_SELECTORS[selector]
            self.pop()
            return
        elif selector in (0x01, 0x02, 0x03):
            self._fp_sqrt_sequence(selector)
        elif selector in self._FP_NUMERIC_SELECTORS:
            self._fp_unary(self._FP_NUMERIC_SELECTORS[selector])
        else:
            raise NotImplementedError(f"fpentry selector {selector:#x}")
        self.fpu.rounding = ROUND_NEAREST
        self.pop()

    _FP_NUMERIC_SELECTORS = {
        0x07: 'r32tor64', 0x08: 'r64tor32', 0x09: 'expdec32',
        0x0A: 'expinc32', 0x0B: 'abs', 0x0D: 'noround',
        0x0E: 'chki32', 0x0F: 'chki64', 0x11: 'divby2', 0x12: 'mulby2',
    }

    def _fp_unary(self, operation):
        result, error = fp_ops.unary(operation, self.fpu.fa, self.fpu.rounding)
        self.fpu.fa = result
        self.fp_error |= error
        self.fpu.rounding = ROUND_NEAREST

    def _fp_binary(self, operation):
        result, error = fp_ops.binary(operation, self.fpu.fb, self.fpu.fa,
                                      self.fpu.rounding)
        self.fpu.pop()
        self.fpu.fa = result
        self.fp_error |= error
        self.fpu.rounding = ROUND_NEAREST

    def _fp_sqrt_sequence(self, selector):
        """ACWG 7.5.4: retain unspecified intermediate register values.

        Save the original operand and count legal steps. Only last applies
        rounding; FB/FC are undefined after the sequence and retain their
        previous encodings as the model's deterministic convention.
        """
        state = self.fpu.sqrt_state
        if selector == 0x01:
            # First establishes a new sequence even after an interrupted
            # or inherited partial result (other uses are unspecified).
            self.fpu.sqrt_state = {'operand': self.fpu.fa, 'steps': 0}
        elif state is None:
            raise NotImplementedError('FP square-root step/last without first')
        elif selector == 0x02:
            required = 2 if state['operand'].precision == 32 else 5
            if state['steps'] >= required:
                raise NotImplementedError('too many FP square-root steps')
            state['steps'] += 1
        else:
            required = 2 if state['operand'].precision == 32 else 5
            if state['steps'] != required:
                raise NotImplementedError('incomplete FP square-root sequence')
            result, error = fp_ops.unary('sqrt', state['operand'], self.fpu.rounding)
            self.fpu.fa = result
            self.fp_error |= error
            self.fpu.sqrt_state = None
        self.fpu.rounding = ROUND_NEAREST

    def _fp_complete_remainder(self, left, right):
        result, error = fp_ops.binary('rem', left, right, self.fpu.rounding)
        quotient = fp_ops.remainder_quotient(left, right)
        self.fpu.fa, self.fpu.fb = result, quotient
        self.fp_error |= error
        self.fpu.remainder_state = None
        self.push(1)
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpremfirst(self):
        """ACWG 7.5.4: completion pushes one, continuation pushes zero.

        Iteration counts and intermediate register contents are unspecified.
        Outside the guaranteed quotient range this model retains inputs and
        completes on one step; other cases complete at first. FC retains its
        encoding as the deterministic policy for an undefined register.
        """
        # First restarts an unfinished/inherited sequence by model policy.
        self.fpu.remainder_state = None
        left, right = self.fpu.fb, self.fpu.fa
        if left.precision != right.precision:
            raise NotImplementedError('FP arithmetic precision mismatch')
        if fp_ops.remainder_needs_step(left, right):
            self.fpu.remainder_state = {'left': left, 'right': right}
            self.push(0)
            self.fpu.rounding = ROUND_NEAREST
        else:
            self._fp_complete_remainder(left, right)

    def _op_fpremstep(self):
        state = self.fpu.remainder_state
        if state is None:
            raise NotImplementedError('FP remainder step without active iteration')
        self._fp_complete_remainder(state['left'], state['right'])

    def _fp_integer_load(self, precision, unsigned=False):
        if self.A & 3:
            raise NotImplementedError('unaligned FP memory address')
        integer = self.rword(self.A)
        if not unsigned:
            integer = s32(integer)
        result, error = fp_ops.int_to_fp(integer, precision, self.fpu.rounding)
        self.fpu.push(result)
        self.fp_error |= error
        self.pop()
        self.fpu.rounding = ROUND_NEAREST

    def _fp_load_operate(self, precision, operation):
        if self.A & 3:
            raise NotImplementedError('unaligned FP memory address')
        if self.fpu.fa.precision != precision:
            raise NotImplementedError('FP load-and-operate precision mismatch')
        bits = self.rword(self.A)
        if precision == 64:
            bits |= self.rword((self.A+4) & M32) << 32
        result, error = fp_ops.binary(operation, self.fpu.fa,
                                      FpValue(bits, precision), self.fpu.rounding)
        self.fpu.fa = result
        # Combined load-and-operate destroys FC. T805G TVS fused-operation
        # packets observe old FB in this undefined tail, matching the
        # conceptual load push followed by the binary pop.
        self.fpu.fc = self.fpu.fb
        self.fp_error |= error
        self.pop()
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpstnli32(self):
        if self.A & 3:
            raise NotImplementedError('unaligned FP memory address')
        self.wword(self.A, fp_ops.truncate(self.fpu.fa) & M32)
        self.pop()
        self.fpu.pop()
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpadd(self):
        self._fp_binary('add')

    def _op_fpsub(self):
        self._fp_binary('sub')

    def _op_fpmul(self):
        self._fp_binary('mul')

    def _op_fpdiv(self):
        self._fp_binary('div')

    def _op_fpint(self):
        self._fp_unary('int')

    def _op_fprtoi32(self):
        self._fp_unary('rtoi32')

    def _op_fpi32tor32(self):
        self._fp_integer_load(32)

    def _op_fpi32tor64(self):
        self._fp_integer_load(64)

    def _op_fpb32tor64(self):
        self._fp_integer_load(64, unsigned=True)

    def _op_fpldnladdsn(self):
        self._fp_load_operate(32, 'add')

    def _op_fpldnladddb(self):
        self._fp_load_operate(64, 'add')

    def _op_fpldnlmulsn(self):
        self._fp_load_operate(32, 'mul')

    def _op_fpldnlmuldb(self):
        self._fp_load_operate(64, 'mul')

    def _fp_load(self, precision, indexed=False):
        """ACWG p.52 indexed-load prose: single words, double word pairs.

        For double indexing this follows the wsubdb equivalence, rather
        than Appendix G's conflicting word-scaled Index expression.
        """
        address = ((self.A + (precision // 8) * self.B) & M32
                   if indexed else self.A)
        # Appendix G requires word alignment. Reject the undefined domain
        # explicitly, rather than inheriting sparse memory's align-down.
        if address & 3:
            raise NotImplementedError('unaligned FP memory address')
        bits = self.rword(address)
        if precision == 64:
            bits |= self.rword((address + 4) & M32) << 32
        self.fpu.push(FpValue(bits, precision))
        self.pop()
        if indexed:
            self.pop()
        self.fpu.rounding = ROUND_NEAREST

    def _fp_store(self, precision):
        """Store matching precision without numerical conversion.

        The specification requires the matching tag; silicon does not check
        it. Reject the undefined mismatched domain as implementation policy,
        without inventing a conversion or a hardware precision exception.
        """
        if self.fpu.fa.precision != precision:
            raise NotImplementedError('FP store precision mismatch')
        address, bits = self.A, self.fpu.fa.bits
        if address & 3:
            raise NotImplementedError('unaligned FP memory address')
        self.wword(address, bits & M32)
        if precision == 64:
            self.wword((address + 4) & M32, bits >> 32)
        self.pop()
        self.fpu.pop()
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpldnlsn(self):
        self._fp_load(32)

    def _op_fpldnldb(self):
        self._fp_load(64)

    def _op_fpldnlsni(self):
        self._fp_load(32, indexed=True)

    def _op_fpldnldbi(self):
        self._fp_load(64, indexed=True)

    def _op_fpstnlsn(self):
        self._fp_store(32)

    def _op_fpstnldb(self):
        self._fp_store(64)

    def _op_fpldzerosn(self):
        self.fpu.push(FpValue(0, 32))
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpldzerodb(self):
        self.fpu.push(FpValue(0, 64))
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpdup(self):
        self.fpu.push(self.fpu.fa)
        self.fpu.rounding = ROUND_NEAREST

    def _op_fprev(self):
        self.fpu.fa, self.fpu.fb = self.fpu.fb, self.fpu.fa
        self.fpu.rounding = ROUND_NEAREST

    def _fp_compare(self, greater):
        result = compare(self.fpu.fb, self.fpu.fa, greater)
        self.fp_error |= self.fpu.fa.not_finite or self.fpu.fb.not_finite
        self.fpu.pop()
        self.fpu.pop()
        self.push(int(result))
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpgt(self):
        self._fp_compare(True)

    def _op_fpeq(self):
        self._fp_compare(False)

    def _op_fpordered(self):
        self.push(int(not (self.fpu.fa.is_nan or self.fpu.fb.is_nan)))
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpnan(self):
        self.push(int(self.fpu.fa.is_nan))
        self.fpu.rounding = ROUND_NEAREST

    def _op_fpnotfinite(self):
        self.push(int(self.fpu.fa.not_finite))
        self.fpu.rounding = ROUND_NEAREST

    def _op_lddevid(self):
        """lddevid (0x17C): push the product identity (t425.pdf table 11.10;
        tn61). T425 identities are 0..9 inclusive (table 11.3)."""
        self.push(self.device_id)

    def _op_ldmemstartval(self):
        """ldmemstartval (0x7E): push MemStart = #80000070 (t425.pdf 4 and
        table 11.10)."""
        self.push(MEM_START)

    def reset(self, *, analyse=None, bootfromrom=None, boot_iptr=None,
              boot_wptr=None, boot_c=None):
        """External reset/bootstrap lifecycle (t425 section 3.8, Table 3.3).

        RAM, including timer heads, is preserved. Software must initialize
        stale heads before re-enabling alarms; reset disables both alarms.
        ROM execution remains held until Analyse goes low. Link bootstrap
        supplies W/C independently of the retained halted I/W snapshot.
        """
        if analyse is not None:
            self.analyse = bool(analyse)
        if bootfromrom is not None:
            self.bootfromrom = bool(bootfromrom)
        self.analysed = self.analyse
        self.fpu.invalidate_auxiliary()
        self._halt_snapshot_valid = False
        self.A = self._analyse_iptr if self.analyse else 0
        self.B = self._analyse_wdesc if self.analyse else 0
        self.C = 0 if boot_c is None else boot_c & M32
        self.Iptr = (ROM_ENTRY if self.bootfromrom else
                     (self._reset_iptr if boot_iptr is None else boot_iptr)) & M32
        self._update_wdesc((MEM_START if self.bootfromrom else
                            (self._reset_wptr if boot_wptr is None else boot_wptr)) | 1)
        self.FptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]
        self.BptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]
        self.StatusReg = (self.StatusReg & (ERROR_FLAG | HALT_ON_ERROR_BIT)
                          if self.analyse else 0)
        if not self.analyse:
            self.j0break = False
        self.error_halt = False
        self.halted = False
        self.debug_stopped = False
        self.TEnabled = [False, False]
        self.TimerIntEnabled = [True, True]
        self.TNextReg = [0, 0]
        self.ClockReg = [0, 0]
        self._phase = 0
        self.SliceCount = 0
        self._slice_ticks = 0
        self.event_ack = False
        self.event_waiting = False
        self.event_enabled = False
        self.event_notified = False
        self.event_req_seen_low = not self.event_req

    def assert_bootstrap_reset(self, *, analyse=False):
        """Assert real external reset, capturing context once per assertion.

        An ordinary warm reset captures live I/W and clears flags; Analyse
        uses the stopped snapshot and preserves Error/HaltOnError/J0Break.
        Cold power-on snapshots are unspecified and intentionally untested.
        """
        if self._bootstrap_reset_held:
            return
        if not self.bootstrap_polling:
            raise ValueError('real bootstrap reset requires bootstrap_polling')
        if self.bootfromrom:
            raise ValueError('real bootstrap reset currently models link boot only')
        stopped_snapshot = self.halted and self._halt_snapshot_valid
        context = ((self._analyse_iptr, self._analyse_wdesc)
                   if stopped_snapshot else (self.Iptr, self.WdescReg))
        held_registers = (self.A, self.B, self.C, self.WdescReg)
        self.reset(analyse=analyse)
        self._bootstrap_context = context
        # Reset assertion freezes the context but does not execute the reset
        # bootstrap's register transfer. That occurs once on release.
        self.A, self.B = held_registers[:2]
        # Match the RTL's link-bootstrap scratch policy; C timing is not a
        # retained-context guarantee in the source contract.
        self.C = 0
        self.Iptr = context[0]
        self._update_wdesc(held_registers[3])
        self.bootstrap_waiting = not self.bootfromrom
        self._bootstrap_reset_held = True

    def release_bootstrap_reset(self):
        """Release reset; a link-booted processor still waits for count-load."""
        if not self._bootstrap_reset_held:
            return
        self.A, self.B = self._bootstrap_context
        self.C = 0
        self._update_wdesc(MEM_START | 1)
        self._bootstrap_reset_held = False

    def complete_bootstrap(self, image, *, link=0):
        """Finish a real link count-load without replacing retained A/B.

        Transport performs peek/poke independently; this instruction model
        models the atomic completed load rather than individual wire bytes.
        """
        if not self.bootstrap_waiting or self._bootstrap_reset_held:
            raise ValueError('processor is not waiting for a released bootstrap')
        if not 2 <= len(image) <= 255 or not 0 <= link < 4:
            raise ValueError('invalid bootstrap count or link')
        self.mem.load(MEM_START, image)
        self.Iptr = MEM_START
        self._update_wdesc(((MEM_START + len(image) + 3) & ~3) | 1)
        self.C = 0x80000010 + 4 * link
        self.bootstrap_waiting = False

    def _op_start(self):
        """START bootstrap handoff (Harriman appendix, section 6).

        The bootstrap inherits the caller's next Iptr and Wdesc in A/B.
        ROM selects ResetCodePtr/MemStart; link bootstrap selects its entry,
        loaded workspace and input-channel identity. Error, HaltOnError and
        EnableJ0Break survive. The committed trace precedes this handoff.
        """
        self._start_trace = (self.A, self.B, self.C, self.Wptr)
        self.fpu.invalidate_auxiliary()
        self._halt_snapshot_valid = False
        self.A, self.B = self.Iptr, self.WdescReg
        if not self.bootfromrom:
            # C is bootstrap scratch while polling; count-load supplies the
            # selected input channel before the first instruction executes.
            self.C = 0 if self.bootstrap_polling else 0x80000010
        if self.bootstrap_polling:
            self.analysed = self.analyse
        if self.bootfromrom:
            entry = ROM_ENTRY
            desc = MEM_START | 1
        else:
            entry = self.Iptr if self.bootstrap_polling else self._reset_iptr
            desc = MEM_START | 1 if self.bootstrap_polling else self._reset_wptr | 1
            self.bootstrap_waiting = self.bootstrap_polling
        self._update_wdesc(desc)
        self.Iptr = entry & M32
        # This model enters the already-loaded image directly. The transport
        # harness separately exercises polling, peek/poke and count-load.
        self.FptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]
        self.BptrReg = [NOT_PROCESS_P, NOT_PROCESS_P]
        self.StatusReg &= ERROR_FLAG | HALT_ON_ERROR_BIT
        self.error_halt = False
        self.debug_stopped = False
        self.halted = False
        self.TEnabled = [False, False]
        self.TNextReg = [0, 0]
        self.ClockReg = [0, 0]
        self._phase = 0
        self.SliceCount = 0
        self._slice_ticks = 0

    # -- timer and ALT ops (t414b.occ 1541-1762, 1971) ------------------------
    def _op_ldtimer(self):
        self.C, self.B, self.A = self.B, self.A, self.ClockReg[self.Priority]

    def _op_sttimer(self):
        self.ClockReg[0] = self.A
        self.ClockReg[1] = self.A
        self.A = self.B
        self.B = self.C               # StartTimer() is a stub in the ucode

    def _op_tin(self):
        # timer input: wait until the clock exceeds Areg (wrap-safe)
        if self._later(self.ClockReg[self.Priority], self.A):
            return                    # deadline already passed: SKIP
        self.A = (self.A + 1) & M32   # ready when clock EXCEEDS the deadline
        self._insert_timer(self.A)

    def _op_alt(self):
        self.wword(self.Wptr + 4 * STATE_S, ENABLING_P)

    def _op_talt(self):
        self.wword(self.Wptr + 4 * TLINK_S, TIME_NOT_SET_P)
        self.wword(self.Wptr + 4 * STATE_S, ENABLING_P)

    def _op_altwt(self):
        self.wword(self.Wptr, NONE_SELECTED)
        temp = self.rword(self.Wptr + 4 * STATE_S)
        # T425C ready-path capture preserves A, unlike T414 pseudo-code.
        if temp != READY_P:
            self.A = temp
            self._wait()

    def _op_altend(self):
        temp = self.rword(self.Wptr)
        self.Iptr = (self.Iptr + s32(temp)) & M32

    def _op_enbs(self):
        if self.A != MACHINE_FALSE:
            self.wword(self.Wptr + 4 * STATE_S, READY_P)

    def _op_diss(self):
        if self.B != MACHINE_FALSE:
            self._is_this_selected_process()
        else:
            self.A = MACHINE_FALSE
        self.B = self.C

    def _is_this_selected_process(self):
        # shared by the disable instructions (t414b.occ 775-787)
        temp = self.rword(self.Wptr)
        if temp == NONE_SELECTED:
            self.wword(self.Wptr, self.A)
            self.A = MACHINE_TRUE
        else:
            self.A = MACHINE_FALSE

    def _wait(self):
        # Wait(): deschedule the current process (t414b.occ 553-558)
        self.wword(self.Wptr + 4 * STATE_S, WAITING_P)
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self.StatusReg |= GOTO_SNP_BIT

    def _op_taltwt(self):
        self.wword(self.Wptr, NONE_SELECTED)
        state = self.rword(self.Wptr + 4 * STATE_S)
        self.C = state
        if state == READY_P:
            # a channel guard is ready: record the wake time
            self.wword(self.Wptr + 4 * TIME_S, self.ClockReg[self.Priority])
            return
        tlink = self.rword(self.Wptr + 4 * TLINK_S)
        self.B = tlink
        if tlink == TIME_NOT_SET_P:
            self._wait()
        elif tlink == TIME_SET_P:
            self.A = self.rword(self.Wptr + 4 * TIME_S)
            if self._later(self.ClockReg[self.Priority], self.A):
                self.wword(self.Wptr + 4 * STATE_S, READY_P)
                self.wword(self.Wptr + 4 * TIME_S, self.ClockReg[self.Priority])
            else:
                self.A = (self.A + 1) & M32
                self._insert_timer(self.A)
        else:
            # TLink.s is a real queue link: the process is already linked in
            # its priority timer queue. t414b.occ's IF (1687-1708) has no TRUE
            # guard for this case, so the reference is silent; the deterministic
            # reading is Wait() - the process is already waiting, so deschedule
            # it. Unreachable in valid programs: o.talt resets TLink.s and only
            # the process itself can insert its own node.
            self._wait()

    def _op_enbt(self):
        if self.A != MACHINE_FALSE:
            tlink = self.rword(self.Wptr + 4 * TLINK_S)
            if tlink == TIME_NOT_SET_P:
                # first timer guard encountered
                self.wword(self.Wptr + 4 * TLINK_S, TIME_SET_P)
                self.wword(self.Wptr + 4 * TIME_S, self.B)
            elif tlink == TIME_SET_P:
                temp = self.rword(self.Wptr + 4 * TIME_S)
                if self._later(temp, self.B):
                    self.wword(self.Wptr + 4 * TIME_S, self.B)
        self.B = self.C

    def _op_dist(self):
        if self.B != MACHINE_FALSE:
            tlink = self.rword(self.Wptr + 4 * TLINK_S)
            if tlink == TIME_NOT_SET_P:
                self.A = MACHINE_FALSE
            elif tlink == TIME_SET_P:
                fire_time = self.rword(self.Wptr + 4 * TIME_S)
                if self._later(fire_time, self.C):
                    self._is_this_selected_process()
                else:
                    self.A = MACHINE_FALSE
            else:
                # Process is still linked in the timer queue (TLink.s holds
                # the successor node, or NotProcess.p when it is the tail):
                # remove it. Reachable when a process descheduled on a timer
                # guard is woken by a channel before the timer fires (valid
                # occam cancels the stale timer with `dist`).
                self._delete_timer()
                self.A = MACHINE_FALSE
        else:
            self.A = MACHINE_FALSE

    # -- channels (Phase 4a; t414b.occ Input/Output 998-1085) ---------------

    def _chan_num(self, chan):
        """ChanOffset: hard-channel decode on the channel OPERAND (<8 = link)."""
        return ((chan - MIN_INT) & M32) >> 2

    def _engine_consume(self, pri):
        """Drain every pending engine event targeted at `pri` (hc order, the
        replicated ALT's scan order, t414b.occ 2172-2188) through
        HandleChannelRequest. Returns True when anything was serviced."""
        acted = False
        while True:
            ch = self.engine.pending_hc(pri)
            if ch is None:
                return acted
            self._handle_channel_request(ch.evt, ch.hc)
            acted = True

    def _handle_channel_request(self, token, hc):
        """HandleChannelRequest (t414b.occ 632-665): the scheduler's answer
        to an engine event. Ack first, then the channel word decides. The
        event channel (hc 8) has no engine to ack; its wake is sourced from
        EventReq and is dispatched by _event_consume."""
        word_addr = PORT_BASE + 4 * hc
        if token == RUN_REQUEST:
            if hc < LINK_CHANS:
                self.engine.cpu_token(hc, ACK_RUN)
            content = self.rword(word_addr)
            if content != NOT_PROCESS_P:      # after Reset: nothing to run
                self.wword(word_addr, NOT_PROCESS_P)
                self._run(content)
        elif token == READY_REQUEST:
            if hc < LINK_CHANS:
                self.engine.cpu_token(hc, ACK_READY)
            content = self.rword(word_addr)
            if content != NOT_PROCESS_P:
                # (the microcode omits this guard and would read outside
                # RAM; unreachable in valid programs - see docs/reference-errata.md)
                proc_ptr = content & 0xFFFFFFFE
                status = self.rword(proc_ptr + 4 * POINTER_S)
                if status == ENABLING_P:
                    # ALT still between enbc and altwt: guard armed only
                    self.wword(proc_ptr + 4 * POINTER_S, READY_P)
                elif status == READY_P:
                    pass
                elif status == WAITING_P:
                    # parked at altwt: mark ready and run the ALT
                    self.wword(proc_ptr + 4 * POINTER_S, READY_P)
                    self._run(content)
        else:
            raise ValueError(f"unexpected engine event token {token}")

    def _service_event_level(self):
        """EventReq level effect (t425.pdf section 6): a low input re-arms the
        'seen low' edge latch and takes EventAck low. Called at each boundary;
        the wake itself is _event_consume."""
        if not self.event_req:
            self.event_req_seen_low = True
            self.event_ack = False
            self.event_notified = False

    def _event_consume(self, pri):
        """The hardware event channel wake (t425.pdf section 6; convention in
        FINDINGS): EventReq high while a process is parked on hc 8 is a
        RunRequest on hc 8, served like an engine event - clear the word and
        Run the descriptor. EventAck rises with the wake; EventWaiting drops.
        `pri` gates which scheduler slot services it (the parked descriptor's
        priority bit), mirroring the engine's per-priority events."""
        if not (self.event_req and self.event_req_seen_low
                and (self.event_waiting or
                     (self.event_enabled and not self.event_notified))):
            return False
        word = self.rword(EVENT_WORD)
        if word == NOT_PROCESS_P or (word & 1) != pri:
            return False
        if not self.event_waiting:
            self.event_notified = True
            self._handle_channel_request(READY_REQUEST, EVENT_CHAN)
            return True
        self.event_enabled = False
        self.event_req_seen_low = False
        self.event_ack = True
        self.event_waiting = False
        self._handle_channel_request(RUN_REQUEST, EVENT_CHAN)
        return True

    def _hard_chan_io(self, chan, chan_num):
        """HardChannelInputOutputAction (t414b.occ 986-990): store this
        process's Wdesc into the channel word, park Iptr, and hand
        {priority, pointer, count} to the engine as a PerformIO token. No
        Pointer.s write: the engine owns the transfer's count/pointer
        (o.testhardchan's Count/Pointer/Data registers). The caller then
        deschedules via GotoSNP."""
        self.wword(chan, self.WdescReg)
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self.engine.cpu_token(chan_num, PERFORM_IO, pri=self.Priority,
                              ptr=self.C, cnt=self.A)
        self.StatusReg |= GOTO_SNP_BIT

    def _save_soft_io(self, chan):
        """SaveRegsPendingSoftIO: park this process on the channel + deschedule."""
        self.wword(chan, self.WdescReg)
        self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
        self.wword(self.Wptr + 4 * POINTER_S, self.C)
        self.StatusReg |= GOTO_SNP_BIT

    def _soft_block_move(self, peer):
        """Input/Output use interruptible BlockMoveFirstStep (occ 1019ff)."""
        self.Ereg = peer
        self.StatusReg |= MOVE_BIT | IO_BIT
        self.bm_src = self.C & M32
        self.bm_dst = self.B & M32
        self.bm_len = max(0, s32(self.A))
        self._block_move_run()

    def _op_in(self):
        chan = self.B
        chan_num = self._chan_num(chan)
        if chan_num < LINK_CHANS:
            self._hard_chan_io(chan, chan_num)      # link channel
            return
        if chan_num == EVENT_CHAN:
            # Hardware event channel `in` (t425.pdf section 6; convention in
            # FINDINGS): always park. Exactly the hard-channel park shape
            # (word := Wdesc, Iptr.s := Iptr, GotoSNP) but with no PerformIO
            # token and no data copy: the event is a pure synchronisation.
            # EventWaiting is raised here; EventAck/wake come from EventReq.
            self.wword(EVENT_WORD, self.WdescReg)
            self.wword(self.Wptr + 4 * IPTR_S, self.Iptr)
            self.event_waiting = True
            self.event_pri = self.Priority
            self.StatusReg |= GOTO_SNP_BIT
            return
        word = self.rword(chan)
        if word == NOT_PROCESS_P:
            self._save_soft_io(chan)
        else:
            self.wword(chan, NOT_PROCESS_P)          # .occ clears word first
            peer = word & 0xFFFFFFFE
            source = self.rword(peer + 4 * POINTER_S)
            self.B = self.C                          # .occ: Breg := Creg
            self.C = source                          # .occ: Creg := sourcePtr
            self._soft_block_move(word)              # BlockMoveFinalStep: Run(Ereg)

    def _op_out(self):
        chan = self.B
        chan_num = self._chan_num(chan)
        if chan_num < LINK_CHANS:
            self._hard_chan_io(chan, chan_num)      # link channel
            return
        if chan_num == EVENT_CHAN:
            # out/outword/outbyte on the event channel are undefined (it is an
            # input-only hardware channel; its word is the event word). Take
            # the ordinary unimplemented path, never the soft rendezvous.
            raise NotImplementedError("output on the event channel is undefined")
        word = self.rword(chan)
        if word == NOT_PROCESS_P:
            self._save_soft_io(chan)
            return
        peer = word & 0xFFFFFFFE
        dest = self.rword(peer + 4 * POINTER_S)
        if dest == ENABLING_P:
            self.wword(peer + 4 * POINTER_S, READY_P)
            self._save_soft_io(chan)                 # word := outputter Wdesc
        elif dest == WAITING_P:
            self.wword(peer + 4 * POINTER_S, READY_P)
            self._save_soft_io(chan)
            self._run(word)                          # after SaveRegs (order matters)
        elif dest == READY_P:
            self._save_soft_io(chan)                 # no Run
        else:                                        # valid pointer: plain inputter
            self.wword(chan, NOT_PROCESS_P)
            self.B = dest                            # .occ: Breg := destPtr (C unchanged)
            self._soft_block_move(word)

    def _op_outword(self):
        self.wword(self.Wptr, self.A)                # datum parked at Wptr[0]
        self.A = 4                                   # BytesPerWord
        self.C = self.Wptr
        self._op_out()

    def _op_outbyte(self):
        self.wword(self.Wptr, self.A)
        self.A = 1
        self.C = self.Wptr
        self._op_out()

    def _op_enbc(self):
        if self.A != MACHINE_FALSE:
            chan = self.B
            chan_num = self._chan_num(chan)
            if chan_num < LINK_CHANS:
                # o.enbc hard path (t414b.occ 1617-1629): ask the engine
                # whether a byte is waiting. ReadyRequest fires the guard
                # outright; ReadyFALSE arms Enable and claims the channel
                # word for this ALT (the engine then raises ReadyRequest
                # asynchronously when a byte arrives).
                reply = self.engine.cpu_token(chan_num, STATUS_ENQUIRY,
                                              pri=self.Priority)
                if reply == READY_REQUEST:
                    self.wword(self.Wptr + 4 * STATE_S, READY_P)
                else:
                    self.engine.cpu_token(chan_num, ENABLE,
                                          pri=self.Priority)
                    self.wword(chan, self.WdescReg)
            elif chan_num == EVENT_CHAN:
                self.event_pri = self.Priority
                self.event_notified = False
                self.event_enabled = not (self.event_req and self.event_req_seen_low)
                if self.event_enabled:
                    self.wword(chan, self.WdescReg)
                else:
                    self.wword(self.Wptr + 4 * STATE_S, READY_P)
            else:
                word = self.rword(chan)
                if word == NOT_PROCESS_P:
                    self.wword(chan, self.WdescReg)
                elif word == self.WdescReg:
                    pass
                else:                                # communicator parked
                    self.wword(self.Wptr + 4 * STATE_S, READY_P)
        self.B = self.C

    def _op_disc(self):
        if self.B != MACHINE_FALSE:
            chan = self.C
            chan_num = self._chan_num(chan)
            if chan_num < LINK_CHANS:
                # o.disc hard path (t414b.occ 1654-1666): clear the channel
                # word FIRST, then ask the engine. A buffered byte means
                # this guard fired the ALT (ReadyRequest). Breg is NOT
                # written on the hard path (unlike the soft path below).
                self.wword(chan, NOT_PROCESS_P)
                reply = self.engine.cpu_token(chan_num, STATUS_ENQUIRY,
                                              pri=self.Priority)
                if reply == READY_REQUEST:
                    self._is_this_selected_process()
                else:
                    self.A = MACHINE_FALSE
                return
            if chan_num == EVENT_CHAN:
                self.wword(chan, NOT_PROCESS_P)
                self.event_enabled = False
                self.event_notified = False
                if self.event_req and self.event_req_seen_low:
                    self._is_this_selected_process()
                else:
                    self.A = MACHINE_FALSE
                return
            word = self.rword(chan)
            self.B = word                            # .occ: RIndexWord(Creg, 0, Breg)
            if word == NOT_PROCESS_P:
                self.A = MACHINE_FALSE
            elif word == self.WdescReg:
                self.wword(chan, NOT_PROCESS_P)
                self.A = MACHINE_FALSE
            else:
                self._is_this_selected_process()
        else:
            self.A = MACHINE_FALSE                   # B unchanged (.occ: no write)

    def _op_resetch(self):
        temp = self.rword(self.A)
        self.wword(self.A, NOT_PROCESS_P)
        chan_num = self._chan_num(self.A)
        if chan_num < LINK_CHANS:
            # o.resetch hard path (t414b.occ 1524-1539): ResetRequest and
            # the engine's AckReset handshake (priority-blind HandShake)
            self.engine.cpu_token(chan_num, RESET_REQUEST,
                                  pri=self.Priority)
        self.A = temp

    # -- T425 32-bit-only completions + debugger support (Phase 6) ----------
    def _op_dup(self):
        """dup (0x5A): duplicate top of stack; C:=B, B:=A, A unchanged
        (t425.pdf table 11.13; TIS-sum table 12.13; pahihu p.c case 0x5a)."""
        self.C, self.B, self.A = self.B, self.A, self.A

    def _op_pop(self):
        """pop (0x79): discard A; A:=B, B:=C, C:=old A (tn61 'pop'
        specification). The prose note in tn61 calls C undefined, but the
        formal spec and the register-rotation datapath give C:=old A."""
        self.A, self.B, self.C = self.B, self.C, self.A

    def _op_wsubdb(self):
        """wsubdb (0x81): form double word subscript; A := A + 8*B, B := C
        (t425.pdf table 11.14 'form double word subscript'; pahihu p.c
        case 0x81: AReg := index(AReg, 2*BReg))."""
        self.A = (self.A + 8 * s32(self.B)) & M32
        self.B = self.C

    # -- ACWG additional (T800) non-FP instructions (F.4) -------------------
    @staticmethod
    def _revbits(x):
        return int('{:032b}'.format(x & M32)[::-1], 2)

    def _crc(self, bits):
        """MSB-first CRC/feedback recurrence over {B:A} (ACWG 8.2, F.4):
        shift the 64-bit B:A left one place, XOR the generator into B if the
        bit shifted out of B was set. github:pahihu/t4 p.c 0x74/0x75 epilogue:
        A := CRC, B := generator (old C), C := CRC."""
        a = self.A & M32
        b = self.B & M32
        c = self.C & M32
        for _ in range(bits):
            out = (b >> 31) & 1
            b = ((b << 1) | (a >> 31)) & M32
            if out:
                b ^= c
            a = (a << 1) & M32
        self.A = b
        self.B = c
        self.C = b

    def _op_crcword(self):
        """crcword (0x74): CRC of Areg with generator Creg, accumulator Breg."""
        self._crc(32)

    def _op_crcbyte(self):
        """crcbyte (0x75): CRC of the top byte of Areg."""
        self._crc(8)

    def _op_bitcnt(self):
        """bitcnt (0x76): A := B + number of set bits in A, B := C."""
        self.A = (bin(self.A & M32).count('1') + self.B) & M32
        self.B = self.C

    def _op_bitrevword(self):
        """bitrevword (0x77): A := reversed bit pattern of A; B/C unchanged."""
        self.A = self._revbits(self.A)

    def _op_bitrevnbits(self):
        """bitrevnbits (0x78): A := bottom Areg bits of Breg reversed, B := C.
        n > 32 is undefined per ACWG; adopt the github:pahihu/t4 Bruestle
        convention (n >= 64 -> 0, else reverse << (n-32))."""
        n = self.A & M32
        if n == 0:
            res = 0
        elif n <= 32:
            res = self._revbits(self.B) >> (32 - n)
        elif n >= 64:
            res = 0
        else:
            res = (self._revbits(self.B) << (n - 32)) & M32
        self.A = res
        self.B = self.C

    # -- 2D block move (ACWG 8.1/D.5.1/F.4; INCLUDE_T800_OPS) ----------------
    M2D_ALL, M2D_NONZERO, M2D_ZERO = 0, 1, 2

    def _m2d_ws(self):
        return M2D_WS_LOW if self.Priority == 1 else M2D_WS_HIGH

    def _op_move2dinit(self):
        """move2dinit (0x5B): store the 3 parameters for the next 2D move.
        A=length (rows), B=destination stride, C=source stride (ACWG 8.1).
        A/B/C are undefined afterwards per ACWG; kept unchanged here (this
        model's convention, matching `move`)."""
        ws = self._m2d_ws()
        self.wword(ws + 0, self.A)      # length (rows)
        self.wword(ws + 4, self.B)      # destination stride
        self.wword(ws + 8, self.C)      # source stride

    def _op_move2d(self, variant):
        """move2dall/nonzero/zero (0x5C/0x5D/0x5E): copy a width x length
        block from C to B with the strides set by move2dinit (ACWG 8.1). No
        effect if width or length is <= 0 (signed); undefined if negative.
        Interruptible like `move`: a hi-priority timer suspends it and it
        resumes from the save area (MOVE2D_BIT selects the cursor layout)."""
        ws = self._m2d_ws()
        length = self.rword(ws + 0)
        dstr = self.rword(ws + 4)
        sstr = self.rword(ws + 8)
        width = self.A & M32
        if s32(width) <= 0 or s32(length) <= 0:
            return
        self.StatusReg = (self.StatusReg | MOVE_BIT | MOVE2D_BIT) & M32
        self.StatusReg = ((self.StatusReg & ~M2D_VAR_MASK)
                          | (variant << M2D_VAR_SHIFT))
        self.m2d_width = width
        self.m2d_sstr = sstr & M32
        self.m2d_dstr = dstr & M32
        self.m2d_src = self.C & M32
        self.m2d_dst = self.B & M32
        self.m2d_rows = length & M32
        self.m2d_col = 0
        self._move2d_run()

    def _move2d_run(self):
        """Advance the in-flight 2D move one byte per step, ticking the clocks
        (a 2D row is width bytes; the row advance adds stride-width). On
        preemption the move is left suspended with MOVE2D/MOVE_BIT set; the
        cursor is journalled by _save_registers and restored by
        _restore_registers. Width is re-derived from Areg (kept unchanged);
        the strides are re-read from the workspace, which the save slots do
        not touch."""
        ws = self._m2d_ws()
        self.m2d_width = self.A & M32
        self.m2d_sstr = self.rword(ws + 8)
        self.m2d_dstr = self.rword(ws + 4)
        variant = (self.StatusReg & M2D_VAR_MASK) >> M2D_VAR_SHIFT
        while self.m2d_rows != 0:
            if self._preempt_pending():
                return                  # suspended; flags stay set
            b = self.rbyte(self.m2d_src & M32)
            take = (variant == self.M2D_ALL
                    or (variant == self.M2D_NONZERO and b != 0)
                    or (variant == self.M2D_ZERO and b == 0))
            if take:
                self.wbyte(self.m2d_dst & M32, b)
            self.m2d_src = (self.m2d_src + 1) & M32
            self.m2d_dst = (self.m2d_dst + 1) & M32
            self.m2d_col += 1
            self._tick_clocks()
            if self.m2d_col == self.m2d_width:
                self.m2d_src = (self.m2d_src + self.m2d_sstr
                                - self.m2d_width) & M32
                self.m2d_dst = (self.m2d_dst + self.m2d_dstr
                                - self.m2d_width) & M32
                self.m2d_col = 0
                self.m2d_rows = (self.m2d_rows - 1) & M32
        self.StatusReg &= ~(MOVE_BIT | MOVE2D_BIT) & M32

    def _op_move2dall(self):
        self._op_move2d(self.M2D_ALL)

    def _op_move2dnonzero(self):
        self._op_move2d(self.M2D_NONZERO)

    def _op_move2dzero(self):
        self._op_move2d(self.M2D_ZERO)

    def _op_saveh(self):
        """saveh (0x3E): mem[A] := FPtr[0], mem[A+4] := BPtr[0], A := B,
        B := C (t425.pdf table 11.10; t414b.occ 1933-1938)."""
        self.wword(self.A, self.FptrReg[0])
        self.wword((self.A + 4) & M32, self.BptrReg[0])
        self.pop()

    def _op_savel(self):
        """savel (0x3D): mem[A] := FPtr[1], mem[A+4] := BPtr[1], A := B,
        B := C (t425.pdf table 11.10; t414b.occ 1940-1945)."""
        self.wword(self.A, self.FptrReg[1])
        self.wword((self.A + 4) & M32, self.BptrReg[1])
        self.pop()

    def _op_testpranal(self):
        """testpranal (0x2A): C:=B, B:=A, A:= analysed ? 1 : 0 (t414b.occ
        1921-1931; pahihu p.c case 0x2a). "Analysed" is true after a reset
        with Analyse asserted (Phase 7; t425.pdf 3.8)."""
        self.push(MACHINE_TRUE if self.analysed else MACHINE_FALSE)

    # -- undocumented register-test instructions (Harriman, Transputer
    # Instruction Set Appendix, Nov 1988, section 6). Identical semantics to
    # t414b.occ's o.testld*/o.testst* (2094-2127): the load forms rotate the
    # stack and push the internal register (C:=B, B:=A, A:=reg); the store
    # forms write A into the register and pop (A:=B, B:=C, C unchanged).
    def _op_testldd(self):
        """testldd (0x25): C:=B, B:=A, A:=Dreg."""
        self.push(self.Dreg)

    def _op_testlde(self):
        """testlde (0x24): C:=B, B:=A, A:=Ereg."""
        self.push(self.Ereg)

    def _op_testlds(self):
        """testlds (0x23): C:=B, B:=A, A:=StatusReg."""
        # TVS2 raw J0-enable readback; internal scheduler bits remain separate.
        self.push(self.StatusReg | (0x7f800000 if self.j0break else 0))

    def _op_teststd(self):
        """teststd (0x28): Dreg:=A, A:=B, B:=C (C unchanged)."""
        self.Dreg = self.A
        self.pop()

    def _op_testste(self):
        """testste (0x27): Ereg:=A, A:=B, B:=C (C unchanged)."""
        self.Ereg = self.A
        self.pop()

    def _op_teststs(self):
        """teststs (0x26): StatusReg:=A, A:=B, B:=C (C unchanged)."""
        self.StatusReg = self.A
        self.pop()

    def _op_testhardchan(self):
        """testhardchan (0x2D): select the channel addressed by A, push B into
        its channel stack (Count/Ptr/DBuff shift down), and pop the old DataReg
        into A (Harriman Appendix, "#2D"; t414b.occ 2113-2127). B := C. Only
        valid while no Links are active; selects like ChanOffset (the low three
        bits, matching the RTL's chan_idx), a non-link operand being out of
        contract."""
        chan = self._chan_num(self.A) & (LINK_CHANS - 1)
        ch = self.engine.chans[chan]
        old_dbuff = ch.dbuff
        ch.dbuff = ch.ptr
        ch.ptr = ch.cnt
        ch.cnt = self.B
        self.A = old_dbuff
        self.B = self.C

    def _break_swap(self):
        """Breakpoint context swap, shared by break (0xB1) and j0 with
        EnableJ0BreakFlag set (tn61 'Breakpoint instructions' / table 11.20).
        The current Wptr and Iptr are exchanged with the words above MemStart:
        offsets 0/1 for high priority, 2/3 for low, so the four words are
        0=WPtr(hi), 1=IPtr(hi), 2=WPtr(lo), 3=IPtr(lo)."""
        off = 2 if self.Priority else 0
        base = (MEM_START + 4 * off) & M32
        saved_w = self.rword(base)
        saved_i = self.rword(base + 4)
        self.wword(base, self.Wptr)
        self.wword((base + 4) & M32, self.Iptr)
        self._update_wdesc((saved_w & 0xFFFFFFFE) | self.Priority)
        self.Iptr = saved_i

    def _op_break(self):
        """break (0xB1): force the context swap regardless of the j0 flag."""
        self._break_swap()

    def _op_clrj0break(self):
        """clrj0break (0xB2): clear EnableJ0BreakFlag."""
        self.j0break = False

    def _op_setj0break(self):
        """setj0break (0xB3): set EnableJ0BreakFlag."""
        self.j0break = True

    def _op_testj0break(self):
        """testj0break (0xB4): C:=B, B:=A, A:= flag set ? 1 : 0."""
        self.push(MACHINE_TRUE if self.j0break else MACHINE_FALSE)

    def _op_timerdisableh(self):
        """timerdisableh (0x7A): stop the hi-priority timer queue from waking
        processes (tn61; the clock keeps counting)."""
        self.TimerIntEnabled[0] = False

    def _op_timerdisablel(self):
        """timerdisablel (0x7B): stop the lo-priority timer queue waking."""
        self.TimerIntEnabled[1] = False

    def _op_timerenableh(self):
        """timerenableh (0x7C): re-enable the hi-priority timer interrupt."""
        self.TimerIntEnabled[0] = True

    def _op_timerenablel(self):
        """timerenablel (0x7D): re-enable the lo-priority timer interrupt."""
        self.TimerIntEnabled[1] = True

    _SEC_HANDLERS = {
        'rev': _op_rev, 'ldpi': _op_ldpi, 'gajw': _op_gajw, 'gcall': _op_gcall,
        'mint': _op_mint, 'bsub': _op_bsub, 'wsub': _op_wsub, 'bcnt': _op_bcnt,
        'lb': _op_lb, 'sb': _op_sb, 'and': _op_and, 'or': _op_or, 'xor': _op_xor,
        'not': _op_not, 'shl': _op_shl, 'shr': _op_shr, 'add': _op_add,
        'sub': _op_sub, 'mul': _op_mul, 'diff': _op_diff, 'sum': _op_sum,
        'prod': _op_prod, 'fmul': _op_fmul, 'postnormsn': _op_postnormsn, 'gt': _op_gt, 'csub0': _op_csub0,
        'testerr': _op_testerr, 'seterr': _op_seterr,
        'ret': _op_ret, 'div': _op_div, 'rem': _op_rem, 'wcnt': _op_wcnt,
        'ccnt1': _op_ccnt1, 'clrhalterr': _op_clrhalterr,
        'sethalterr': _op_sethalterr, 'testhalterr': _op_testhalterr,
        'xword': _op_xword, 'cword': _op_cword, 'xdble': _op_xdble,
        'csngl': _op_csngl, 'ladd': _op_ladd, 'lsub': _op_lsub,
        'lsum': _op_lsum, 'ldiff': _op_ldiff, 'lmul': _op_lmul,
        'ldiv': _op_ldiv, 'lshl': _op_lshl, 'lshr': _op_lshr,
        'move': _op_move, 'norm': _op_norm,
        'startp': _op_startp, 'endp': _op_endp, 'runp': _op_runp,
        'stopp': _op_stopp, 'ldpri': _op_ldpri, 'stoperr': _op_stoperr,
        'lend': _op_lend,
        'sthf': _op_sthf, 'sthb': _op_sthb, 'stlf': _op_stlf, 'stlb': _op_stlb,
        'roundsn': _op_roundsn,
        'unpacksn': _op_unpacksn,
        'cflerr': _op_cflerr,
        'ldinf': _op_ldinf,
        'fptesterr': _op_fptesterr,
        'fpchkerror': _op_fpchkerror,
        'fpentry': _op_fpentry,
        'fpldnlsn': _op_fpldnlsn, 'fpldnldb': _op_fpldnldb,
        'fpldnlsni': _op_fpldnlsni, 'fpldnldbi': _op_fpldnldbi,
        'fpstnlsn': _op_fpstnlsn, 'fpstnldb': _op_fpstnldb,
        'fpldzerosn': _op_fpldzerosn, 'fpldzerodb': _op_fpldzerodb,
        'fpdup': _op_fpdup, 'fprev': _op_fprev,
        'fpgt': _op_fpgt, 'fpeq': _op_fpeq, 'fpordered': _op_fpordered,
        'fpnan': _op_fpnan, 'fpnotfinite': _op_fpnotfinite,
        'fpadd': _op_fpadd, 'fpsub': _op_fpsub, 'fpmul': _op_fpmul,
        'fpdiv': _op_fpdiv, 'fpint': _op_fpint, 'fprtoi32': _op_fprtoi32,
        'fpi32tor32': _op_fpi32tor32, 'fpi32tor64': _op_fpi32tor64,
        'fpb32tor64': _op_fpb32tor64, 'fpstnli32': _op_fpstnli32,
        'fpldnladdsn': _op_fpldnladdsn, 'fpldnladddb': _op_fpldnladddb,
        'fpldnlmulsn': _op_fpldnlmulsn, 'fpldnlmuldb': _op_fpldnlmuldb,
        'fpremfirst': _op_fpremfirst, 'fpremstep': _op_fpremstep,
        'lddevid': _op_lddevid, 'ldmemstartval': _op_ldmemstartval,
        'start': _op_start,
        'ldtimer': _op_ldtimer, 'tin': _op_tin, 'sttimer': _op_sttimer,
        'alt': _op_alt, 'altwt': _op_altwt, 'altend': _op_altend,
        'enbs': _op_enbs, 'diss': _op_diss, 'talt': _op_talt,
        'taltwt': _op_taltwt, 'enbt': _op_enbt, 'dist': _op_dist,
        'in': _op_in, 'out': _op_out,
        'outword': _op_outword, 'outbyte': _op_outbyte, 'resetch': _op_resetch,
        'enbc': _op_enbc, 'disc': _op_disc,
        # Phase 6: T425 32-bit completions + debugger support
        'dup': _op_dup, 'pop': _op_pop, 'wsubdb': _op_wsubdb,
        'crcword': _op_crcword, 'crcbyte': _op_crcbyte, 'bitcnt': _op_bitcnt,
        'bitrevword': _op_bitrevword, 'bitrevnbits': _op_bitrevnbits,
        'move2dinit': _op_move2dinit, 'move2dall': _op_move2dall,
        'move2dnonzero': _op_move2dnonzero, 'move2dzero': _op_move2dzero,
        'saveh': _op_saveh, 'savel': _op_savel, 'testpranal': _op_testpranal,
        # undocumented register-test group (Harriman Appendix; INCLUDE_TEST_OPS)
        'testlds': _op_testlds, 'testlde': _op_testlde, 'testldd': _op_testldd,
        'teststs': _op_teststs, 'testste': _op_testste, 'teststd': _op_teststd,
        'testhardchan': _op_testhardchan,
        'break': _op_break, 'clrj0break': _op_clrj0break,
        'setj0break': _op_setj0break, 'testj0break': _op_testj0break,
        'timerdisableh': _op_timerdisableh, 'timerdisablel': _op_timerdisablel,
        'timerenableh': _op_timerenableh, 'timerenablel': _op_timerenablel,
    }
