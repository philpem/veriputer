# Architecture

This page explains how the core fits together. It assumes you know roughly
what a transputer is; the [Glossary](glossary.md) defines the Inmos terms.

## Block diagram

```
                    +--------------------------------------------------+
                    |                  t425_top                        |
                    |                                                  |
 program image ---> | load_en/load_widx/load_data                      |
 (harness / boot)   |                                                  |
                    |  +------------+  +-----------+  +-----------+  |
                    |  | t425_core  |  | mem_bram  |  | mem_ext   |  |
                    |  |  fetch/    |  | 1K x 32   |  | (outside  |  |
                    |  |  decode/   |<=| block RAM |  |  the 4KB  |  |
                    |  |  execute   |  | (4KB)     |  |  window)  |  |
                    |  +------------+  +-----------+  +-----------+  |
                    |        |           |                             |
                    |   commit trace   write channel                   |
                    |   (per insn)     (per word write)                |
                    +--------------------------------------------------+
```

- `mem_core` holds the internal user RAM (default 1024 words = 4 KB).
  Its registered port A serves CPU data accesses; port B serves instruction
  fetch and link DMA, with the engine taking priority over fetch. Fast CPU
  accesses issue from decode; routed accesses use the memory sequencer's
  request/ready handshake. `mem_bram` remains a standalone backend.
  Reset clears pending responses and port ownership without clearing the
  user RAM array. The simulation load port has priority over control reset.
- `mem_ext` is the external-window stub: any address outside
  `[0x80000000, 0x80000000 + INT_RAM_WORDS*4)` completes with `mem_ready_i`
  and `rdata = 0`. The authentic T425 T-state memory controller lands here in
  Phase 8.
- The reserved low page (`0x80000000..#6F`) is **not** RAM and never appears
  on the memory bus: the eight link channel words live in `link_engine` and
  the Event + scheduler words in a core register bank, reached through
  CPU-to-engine and engine-to-core register ports (Phase 6, stage B1).
- `t425_core` is the machine. Everything below describes it.

## The instruction stream

The transputer instruction stream is a sequence of *bytes*, each holding a
4-bit function and a 4-bit operand contribution:

```
byte:  [ function (high nibble) | operand (low nibble) ]
```

- Fourteen functions execute immediately (j, ldlp, ldnl, ldc, ldnlp, ldl,
  adc, call, cj, ajw, eqc, stl, stnl) plus `opr`, which executes the
  *secondary* instruction whose number has accumulated in `Oreg`.
- Two functions are prefixes: `pfix` shifts `Oreg` left 4 bits after adding
  its operand; `nfix` does the same but sign-extends, which is how negative
  operands form. `Oreg` clears after every non-prefix instruction.
- Bytes fetch lowest-address-first from little-endian words. An instruction
  may span word boundaries freely.

The encoding ground truth and the nfix subtlety live in `tools/tp_isa.py`
(and in `FINDINGS.md` - see the errata for the published microcode sketch).

### Undocumented test instructions

The register-test group (`testlds`/`testlde`/`testldd` #23..#25,
`teststs`/`testste`/`teststd` #26..#28, `testhardchan` #2D) is present on every
transputer but is omitted from the `t425.pdf` opcode tables; the authoritative
source is Guy Harriman's *Transputer Instruction Set Appendix* (see
`FINDINGS.md` F31). The load forms rotate the stack and push an internal
register (`StatusReg`, `Ereg`, or `Dreg`); the store forms write `A` into the
register and pop. `testhardchan` reads and pushes the link engine's
per-channel `Count`/`Ptr`/`DBuff` stack through a dedicated CPU-to-engine
port. `testpranal` (#2A) is documented and separate.

`t425_core`/`t425_top` carry an `INCLUDE_TEST_OPS` parameter (default `1`) that
decodes this group. Set it to `0` to omit the decode and handlers: the opcodes
then take the ordinary unimplemented-secondary path (`StError`) rather than
mis-executing. `testpranal` is unaffected.

## The core FSM

`t425_core.v` implements the machine as one state machine:

| State | Role |
|-------|------|
| `S_FETCH` | Capture one instruction word from RAM at `fetch_addr` |
| `S_DECODE` | Consume the next byte: prefix, or latch and execute |
| `S_READ` | Complete an `ldl`/`ldnl` load (one RAM read cycle) |
| `S_WRITE` | Complete an `stl`/`stnl` store (RAM write visible this cycle) |
| `S_CALLW` | `call`: four push cycles (C, B, A, return address) |
| `S_ERROR` | Fatal halt: unimplemented `opr` in Phase 2a, or an off-RAM access |

Fetch position lives in three registers: `ibase` (word address of `ireg`),
`ibyte` (next byte within that word, 0-3) and `insn_pc` (the byte address of
the current instruction's first byte, used for traces and relative jumps).
The next-instruction address is `ibase + ibyte + 1`; `j`, `cj` (taken) and
`call` compute their target from it and restart the fetch at the new
`Iptr`, which may be byte-granular within a word.

### The commit-path checklist

Every path that finishes an instruction must do all of the following. This
is the invariant that Phase 2a testing kept enforcing - get it wrong and the
trace-diff catches it immediately:

1. Clear `oreg` (the operand register resets after use).
2. Assert `trace_valid` for one cycle with the *post*-execution register
   values, `insn_pc` for `pc`, and the function/operand as executed.
3. Set `insn_first <= 1`, so the next decode latches a fresh `insn_pc`.
4. Advance `ibyte`, or restart the fetch on a word boundary or jump target.

## Architectural state

| Register | Meaning |
|----------|---------|
| `A`, `B`, `C` | The evaluation stack (A is the top) |
| `Wptr` | Workspace pointer: the current process's local memory base |
| `Iptr` | Instruction pointer (implicit in `ibase`/`ibyte`) |
| `Oreg` | Operand register for prefix chains |
| `err_flag` | Architectural error flag (set by `adc` overflow; read by `testerr`) |

Entry conventions for Phase 2a simulation: code loads at the RAM base
`0x80000000`, the entry `Iptr` is `0x80000000`, and `Wptr` starts at the RAM
top `0x80001000` and grows down. The real boot convention (first workspace
pushes landing below `MinInt`, in external memory) arrives with
boot-from-link in Phase 4 - the entry points are parameters, not constants.

## The harness contract

The top level exposes two observation channels that the C++ harness records:

- *Commit trace*: one pulse per executed instruction carrying
  `pc, fn, op, A, B, C, Wptr`. `op` is the full 32-bit accumulated operand.
- *Write channel*: one pulse per RAM word write, carrying address and new
  data. The harness keeps a software mirror of the RAM so it can attach the
  *old* value to the instruction that caused the write - matching the golden
  model's trace format exactly.

Phase 2c adds a real external-memory interface behind an internal
`mem_req` request interface; the plan lists the pluggable backends (BRAM,
T425-style external bus, SDRAM, Zynq AXI) in `PLAN.md`.

## Multi-core

The end goal runs several cores per FPGA. The architecture supports this by
construction: each core owns its RAM; the link engine is a standalone module
(Phase 4) reusable for on-chip "synthetic" links; and the resource budget
aims at roughly 2-3K LUTs plus eight M4K blocks per core (two cores on an
EP2C5, three to four on an EP2C8).


## Shared RAM port safety

Two reads of the same word are safe. When a mixed-port access includes a
write, the CPU data port wins and the second port retries. This includes
fast CPU reads against DMA writes and CPU writes against instruction fetch.
The engine holds its address, data and byte enables until ready; conflicting
requests are delayed rather than dropped.


## Hardware event guards

The event channel at `0x80000020` has a dedicated handshake. `enbc` arms an
ALT guard without raising EventWaiting or EventAck. An asserted, unconsumed
EventReq reports readiness; a parked ALT is woken through its State.s slot
at Wptr - 12. `disc` disables the guard and participates in selection.
Only the selected `in` consumes the event and raises EventAck. A held request
cannot be consumed twice; EventReq must go low before the next event.


## Interrupted copies

Low-priority moves and soft-channel rendezvous copies check high-priority
timers, links and events at byte checkpoints. The optional 2D operations use
the same service decision and retain their row/column cursor and strides.
Context save records the cursor before running the high-priority process;
the interrupted process resumes at the first byte still to copy.
A soft-channel peer becomes runnable only after the copy finishes.


## Analyse bootstrap state

Analyse retains the halted Iptr and workspace descriptor for bootstrap A/B
(T425 section 3.8, Table 3.3). The bootstrap adopts its own entry and workspace
without replacing those snapshots. Analyse reset retains Error/HaltOnError
and clears transient scheduling flags. ROM entry waits until Analyse goes
low; link bootstrap can proceed while it remains high.

Analyse and `start` preserve low-page memory. Cold timer-head values are not
specified; software initializes both heads before using timer queues. Reset
disables alarms so stale heads do not trigger a timer walk during bootstrap.


### Link output ownership across restart

An offered output byte remains owned by its transport until ACK. Boot
handover retains it per port while accepted memory work drains. Its ACK
cannot retire a new boot reply or program byte, and other ports can progress.
The parallel API supplies no capture or cancellation indication, so the
interface treats an offer as irrevocable. This policy does not establish
silicon cancellation timing during software restart.


## Hardware integration boundary

`rtl/t425/t425_hw.v` exposes clock, control and parallel-link interfaces with
the simulation loader tied off and trace outputs disconnected. Use this
boundary for hardware synthesis so the image loader does not turn internal
RAM into registers. Board wrappers provide serial adaptors, clock generation
and the external memory backend; the current external backend remains a stub.

Control and parallel-link inputs belong to the processor clock domain.
`SYNC_TICK=1` synchronizes a tick source from another domain. The default
hardware configuration uses external ticks (`SELF_TICK=0`).


### Stores into the current instruction word

A CPU store that changes the current buffered instruction word marks it dirty.
Decode and prefetch pause until the completed store is visible, then fetch
resumes at the next undecoded byte. Already consumed prefixes and the store
itself are not executed again. Stores into other words keep their fast path.
This follows the project byte-fetch model; silicon self-modification timing
has not been established from ACWG section 11.1.


### Link output ownership across restart

An offered output byte remains owned by its transport until ACK. Boot
handover retains it per port while accepted memory work drains. Its ACK
cannot retire a new boot reply or program byte, and other ports can progress.
The parallel API supplies no capture or cancellation indication, so the
interface treats an offer as irrevocable. This policy does not establish
silicon cancellation timing during software restart.


### Continuation after a link wake

A high-priority link wake saves the running process at its actual next PC,
including a taken branch target. Interrupted copies retain their existing
cursor and successor convention. The scheduler switch emits no instruction
record of its own.


### CPU commands to the link engine

The core keeps one command outstanding. A command is submitted on the edge
that advances its issuing state, then the core waits for `cmd_done` before
using the reply or executing another instruction. Memory wait states cannot
resubmit the token. A completed StatusEnquiry may immediately issue Enable.
