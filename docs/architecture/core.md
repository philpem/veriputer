# Core microarchitecture

## Source organisation

`rtl/t425/core/` contains the CPU FSM and registers. Arithmetic units,
memory controllers and links have separate `arithmetic/`, `memory/` and
`links/` directories. Public T425 tops live in `rtl/t425/wrappers/`.
`rtl/adapters/` contains independent C011/C012 adaptors, and `rtl/simulation/`
contains simulation tops. The headers and FuseSoC manifest remain in
`rtl/t425/`, so the include directory stays `-Irtl/t425`.

The directory layout preserves module names, ports and parameters.
`scripts/rtl_sources.py` supplies explicit source inventories for Python
runners and regression builds; `Makefile` and `rtl/t425/t425.core` retain
explicit hardware source lists.

`DEVICE_ID` configures the value pushed by `lddevid`. Processor wrappers and
multicore simulation tops pass it to the core; all nodes in a simulation top
share the configured value. `rtl/t425/t425_device_ids.vh` supplies named
constants to RTL and the Python identity parser. Identity selection does not
change instruction availability, timing or revision behaviour; see
[Device identity and diagnostic scope](../design/device-identity.md).

## Block diagram

The interactive [T425 execution and memory diagram](../diagrams/architecture-t425-core-20261028-234800/t425-core.html)
shows the core, link engine and memory ownership. The
[attached external-memory diagram](../diagrams/architecture-t425-memory-20261028-234800/t425-memory.html) follows the
optional pin-controller path through the bridge and startup owner. Both
diagrams describe the RTL at commit 7c2303e; board timing and pad integration
remain unqualified.

![T425 composition: CPU data on RAM port A, fetch and engine DMA on port B, and separate external arbitration](../diagrams/t425-top.svg)

[Editable diagram source](../diagrams/t425-top.dot). Regenerate with
`dot -Tsvg docs/diagrams/t425-top.dot -o docs/diagrams/t425-top.svg`.

- `mem_core` holds the internal user RAM (default 1024 words = 4 KB).
  Its registered port A serves CPU data accesses; port B serves instruction
  fetch and link DMA, with the engine taking priority over fetch. Fast CPU
  accesses issue from decode; routed accesses use the memory sequencer's
  request/ready handshake. Same-word accesses on both ports involving a
  write are serialised in the CPU's favour: engine readiness is withheld so
  its transfer retries. `mem_bram` remains a standalone backend.
  Reset clears pending responses and port ownership without clearing the
  user RAM array. All writes use ordinary CPU or engine memory ports.
  Storage uses a generic word-wide array with byte write enables, or four
  `mem_tdp_byte` banks when Quartus selects its banked form. Both use
  synchronous true-dual-port WRITE_FIRST inference templates. Raw reads update
  on every clock; `mem_core` selects accepted reads and holds the last public
  read value outside storage. This preserves response latency and read-data
  holding while allowing Quartus II 13 to infer Cyclone II M4K blocks. The
  storage has zero initial contents and no reset input.
  Verilator builds expose the read-only `peek_word(index)` function for
  on-demand inspection of the selected storage form; synthesis builds omit it.
- Requests outside the configured internal window, after reserved-register
  decoding, pass through the external-only `mem_arb`. `MEMORY_NATIVE` captures
  its payload and exposes a stable external request until completion.
  `t425_hw` selects this interface by default. `t425_top` defaults to
  `MEMORY_LEGACY_STUB`, which acknowledges transfers, returns zero for reads
  and stores no data. An explicit attached wrapper provides the configuration/pin path and external DMA ownership;
  physical board qualification remains outstanding.
  A routed store retains its request, data and byte mask while background
  prefetch occupies the sequencer. The pending request stalls further FSM
  work and coupled decode accesses until capture; architectural write
  observations remain single-cycle pulses. This preserves stores with
  variable external latency.

- The reserved low page (`0x80000000..#6F`) is **not** RAM and never appears
  on the memory bus: the eight link channel words live in `link_engine` and
  the Event + scheduler words in a core register bank, reached through
  CPU-to-engine and engine-to-core register ports.
- `t425_core` is the machine. Everything below describes it.

## The instruction stream

The transputer instruction stream is a sequence of *bytes*, each holding a
4-bit function and a 4-bit operand contribution:

| Bits 7–4 | Bits 3–0 |
| --- | --- |
| Function nibble | Operand contribution |

- Thirteen direct functions select their operation (j, ldlp, ldnl, ldc, ldnlp, ldl,
  adc, call, cj, ajw, eqc, stl, stnl) plus `opr`, which executes the
  *secondary* instruction whose number has accumulated in `Oreg`.
- Two functions are prefixes. First combine the operand nibble with `Oreg`
  using bitwise OR. `pfix` shifts that result left by four bits; `nfix`
  complements that result before shifting it left by four bits. Values wrap
  to 32 bits. `Oreg` clears after every non-prefix instruction.
- Bytes fetch lowest-address-first from little-endian words. An instruction
  may span word boundaries freely.

CPU stores that modify the current instruction word refresh its remaining bytes
before the next instruction is decoded. The executing store commits once with
its original operand; its changed bytes are not re-executed. Successor-word
prefetch invalidation wins over same-cycle prefetch completion. These rules
follow the project's per-byte fetch model (`BuildNextInstruction` in
[Brüstle (n.d.)](../reference.md#inmos-microcode), lines 1097–1117). [Inmos (1988)](../reference.md#inmos-acwg) section 11.1 describes silicon prefetch
without specifying this interlock; model parity does not establish a measured
silicon self-modifying-code guarantee.

In native builds with the hardware FPU disabled, a direct `STL` on the last
byte of an instruction word checks the word-aligned local store address before
adopting a buffered successor. The direct-store decode already identifies the
store source. The shared same-word check still invalidates prefetch on every
store source. Accurate timing and FPU builds also use that shared check for
successor adoption.

Normal code loading should target an inactive buffer. Wait for the receiving
operation to complete before transferring control to its entry point. Do not
rely on concurrent DMA modification of instructions already executing: its
silicon behaviour is unqualified, and the RTL does not snoop DMA writes into
its current instruction word. Engine activity still invalidates the speculative
word. Supporting live-code modification would require a separately justified
coherence policy and its hardware cost.

The encoding rules live in `tools/tp_isa.py`. For `nfix`, complement the
accumulated operand before shifting it left four bits. Independent assembler
vectors check this correction to the published microcode sketch.


## The core FSM

`t425_core.v` implements the machine as one state machine. Its state groups
cover fetch/decode, routed memory access, arithmetic, moves, channels,
scheduling and timer queues. The following states are examples; the complete
state definitions live in the RTL.

![Simplified instruction execution flow from bootstrap through fetch, decode, execution and retirement](../diagrams/t425-execution.svg)

This is an overview of execution flow, not an exhaustive FSM. Scheduler
continuations, interrupted copies and deferred timing have additional states.
The prefetch path described below can supply the next word without a demand
read. Public tracing is optional; architectural retirement is functional.
[Editable diagram source](../diagrams/t425-execution.dot). Regenerate with
`dot -Tsvg docs/diagrams/t425-execution.dot -o docs/diagrams/t425-execution.svg`.

| State | Role |
|-------|------|
| `StFetch` | Fetch an instruction word |
| `StDecode` | Consume a prefix or decode and execute an instruction |
| `StRead` | Complete a memory read, including a fast internal load |
| `StWrite` | Complete a routed memory write |
| `StCallw` / `StCallFast` | Routed / direct internal-RAM call-frame writes |
| `StError` | Halt on an unsupported secondary instruction |

Fetch position lives in three registers: `ibase` (word address of `ireg`),
`ibyte` (next byte within that word, 0-3) and `insn_pc` (the byte address of
the current instruction's first byte, used to identify trace records). The
next-instruction address is `ibase + ibyte + 1`; `j`, `cj` (taken) and `call`
compute their target from it and restart the fetch at the new `Iptr`, which
may be byte-granular within a word.

### Fetch, execution and memory ownership

The core is a multicycle FSM with overlapped instruction fetch. It has a current
instruction word (`ireg`) and one speculative word (`pf_word`, `pf_addr`,
`pf_valid`), rather than an instruction queue or a general execute pipeline.
Register-only operations can retire from decode; routed operations retain their
operands and continuation state across later FSM states.

The following paths have different ownership rules:

| Path | Implementation and completion |
| --- | --- |
| CPU internal data | `mem_core` port A; eligible `ldl`/`ldnl` reads issue during decode and complete in `StRead`; `lb` also uses this path when accurate instruction timing is disabled; eligible `stl`/`stnl` writes use the direct write strobe |
| Instruction words | Demand fetch and speculative fetch use the dedicated fetch interface on RAM port B |
| Link-engine internal DMA | Shares port B and has priority over instruction fetch; a same-word write collision with port A defers the engine transfer |
| External CPU/engine requests | The external-only `mem_arb` selects a master; native request payload remains stable until completion |
| Reserved registers | Dedicated core/link register-bank interfaces bypass user RAM and the external bus |

Fast data accesses require an internal user-RAM address, an available data port
and an idle engine. A fetch occupying port B does not itself occupy port A.
Direct byte loads retain the original address's byte lane and adopt a completed
sequential prefetch at word boundaries. With accurate instruction timing enabled,
byte loads retain their routed path and its existing alignment-dependent timing.
Other data operations use the registered memory sequencer. Its single outstanding
transfer records address, read/write direction and fetch classification. A
background prefetch can overlap decode; a foreground request waits for that
transfer to drain. `body_en` combines this memory progress with command-interface
readiness, so a stall preserves the architectural operation.

Speculative reads are restricted to internal user RAM. An unused successor
must not issue an external read that can have side effects or wait indefinitely.
Demand fetch still reaches external code, including code spanning the end of
internal RAM. This is an integration policy; the references do not establish
the silicon's exact boundary-prefetch behaviour.

Sequential prefetch targets the next word. Direct `j`, taken `cj` and `gcall`
can request their target word. A native internal CALL can prefetch its target on
port B during the final frame write on port A. If the target is the word that
receives the return address, CALL fetches it after the write. The normal fetch
boundary adopts the prefetched word when available. Native address selection
precedes the request strobe. Prefetch issue is conditional on instruction
routing, address, engine state and outstanding requests. It may be skipped without changing
instruction results. Store/coherence checks reject stale instruction data,
including a prefetch completing on a conflicting write. Engine activity also
suppresses speculative adoption.

In accurate timing mode, some secondary instructions that normally retire
in decode enter a padding state. The timing decode supplies a flag for these
instructions so prefetch issue and adoption can check whether decode will
retire the instruction on that edge. Instructions that already route to a
later state keep their own routing conditions. This keeps the prefetch
decision independent of the arithmetic that calculates the cycle budget for
operations such as `prod`.

Foreground read completion selects data using the registered transfer's address
and classification (`completion_rdata`). Read-only completion views of the core
and link banks prevent a new speculative address from selecting the preceding
transfer's result. Scheduler fast reads select their own explicit address.
These views add no write port or architectural register.

Source: `rtl/t425/core/t425_core.v` (fetch controls, `body_en`,
`completion_rdata` and retirement registers), `rtl/t425/wrappers/t425_top.v`
(memory routing), and `rtl/t425/memory/mem_core.v` (port arbitration).
Relevant regressions include `tests/test_throughput.py`,
`tests/test_current_word_coherence.py`, `tests/test_native_store_order.py`,
`tests/test_memory_reset.py` and `tests/test_observation_equivalence.py`.

### The commit-path checklist

Every path that finishes an instruction must complete these steps. The trace
comparison checks the resulting instruction record:

1. Clear `oreg` (the operand register resets after use).
2. Record architectural retirement internally. With `ENABLE_OBSERVATION=1`,
   expose the retirement through `trace_valid_o`, with *post*-execution register
   values, `insn_pc` for `pc`, and the executed function/operand. With observation
   disabled, public trace outputs are zero; functional retirement still runs.
3. Set `insn_first <= 1`, so the next decode latches a fresh `insn_pc`.
4. Advance `ibyte`, or restart the fetch on a word boundary or jump target.

Interrupted moves follow the interrupted-move trace convention described below: resuming
an already recorded move does not emit another instruction record.

### Explicit write selection

The A, B and C registers, instruction-fetch address and registered memory
address/data outputs each have one final nonblocking writeback case. Original
write sites select a narrow source ID using blocking assignments in the same
clocked process. Every ID defaults to zero (hold), and the last selected source
wins, including reset handling and late fetch adoption. No instruction cycle
or pipeline stage is added.

These IDs are temporary mux controls, not architectural registers or FSM
states. Data expressions still read the values from before the clock edge.
The FP memory-commit task captures its local indexed choice before returning;
the ternary preserves four-state bit merging as well as ordinary binary input
behaviour.

The workspace descriptor, MOVE source/destination and both priorities'
queue head/tail registers use the same hold-by-default source selection.
Their final cases retain old-value sampling when a scheduler or MOVE state
updates several dependent registers on one edge.

The operand prefix, latched operand, E register, channel descriptor, instruction
base, padding snapshots and MOVE length/cursors also select whole-word writes
this way. Their dependent expressions still sample the previous values on the
same edge. The further instruction-word/PC, Analyse/scheduler and timer-list
selector bundle from PR23 was not adopted. The serial SHL/SHR decoder retains
its existing generic expressions. The [FPGA findings](../decisions.md#fpga-implementation)
summarise the measured trade-offs and disposition.

The link engine stores its eight reserved words in four byte banks. Each byte
lane selects its write address and data before storage, with CPU, boot and DMA
priority in that order. Unselected CPU byte lanes may accept a different
source's write to another word on the same edge. Reset retains the bank and
does not gate these storage writes.

## Control priority and completion ownership

The clocked controller retains these phases in source order. They are part of
the design contract: moving a phase can change the result on the same edge.

| Phase | Ownership and priority |
| --- | --- |
| Reset or START | Cancels pending execution and monitoring ownership; ordinary execution is excluded |
| Autonomous updates | Timer ticks, Event level handling and FP completion can progress independently of the FSM body; later explicit writes retain their existing priority |
| Memory sequencer | Captures or completes the registered transaction; an architectural transfer controls whether the body may advance |
| FSM body | Runs when `body_en` permits it; `decode_byte_accept` identifies a byte admitted after decode diversion checks |
| Sequential fetch adoption | `sequential_fetch_adopt`, inside the body gate, may override the state's ordinary word-boundary fetch transition |
| Final writeback | Named source selectors choose one nonblocking update per selected register; the last selected source wins and operands retain their pre-edge values |

`architectural_read_complete` and `architectural_write_complete` name the
owned completions which release a waiting body step. Retirement remains a
separate architectural event: neither accepting a byte nor adopting a word
creates an additional instruction record. Prefixes and interrupted MOVE retain
their existing trace conventions.

Memory data selection follows this precedence:

| Consumer path | Completion owner and data |
| --- | --- |
| Fast ENDP, dequeue or activation | An issued fixed-latency port-A read; the saved fast-path flag selects RAM data |
| Scheduler core-bank read | The explicit `rd_addr` bank view, without a routed transaction |
| Fast LDL/LDNL/LB | An issued port-A read selected by `fast_ld_wait` |
| Captured read | `mem_rdone` selects `mem_rdata_r` from the preceding read phase |
| Sequenced completion | `mem_xaddr`, direction and fetch classification select the owned response |

The shared `scheduler_ram_bypass` predicate keeps both fetch and execution
views consistent. Their bank and transaction taps remain distinct: execution
uses completion ownership; fetch retains its live request view. The original
precedence is preserved, including four-state conditional merging. This
organisation keeps simultaneous port-A data and port-B fetch access.

Simulation-only monitors check stable payloads throughout an owned wait,
fixed-latency bypass reads before consumption, and the state/address/word
installed after sequential adoption. Each temporary writeback selector also
rejects an unrecognised non-hold value. These monitors are excluded by both
synthesis pragmas and `SYNTHESIS`; they add no hardware storage. They check
specific contracts, rather than proving every scheduler or retirement path.

### Execution policies

The public `SELF_TICK` selection also selects execution policy through the
core's existing `VIRTUAL_TICK` parameter. Internal names expose each dependency;
no new public combinations or runtime policy registers are introduced.

| Policy | Virtual (`SELF_TICK=1`) | Real time (`SELF_TICK=0`) |
| --- | --- | --- |
| `TRANSPORT_BOUNDED` | Drain transport to quiescence | Bound newly issued transport passes |
| `COPY_WORDS_ENABLED` | Byte-copy checkpoints | Eligible aligned internal copies use words |
| `TIMER_WALK_INTERRUPTIBLE` | Atomic timer-list walks | Private continuation permits interruption and resume |

Virtual execution is therefore a different policy from merely applying a
slower external tick. `tests/test_move_words.py` checks both copy policies;
transport fairness and timer-resume tests exercise the real-time contract,
while golden/corpus tests retain virtual behaviour. Qualification of one
profile does not establish another profile's timing or checkpoint behaviour.

## Architectural state

| Register | Meaning |
|----------|---------|
| `A`, `B`, `C` | The evaluation stack (A is the top) |
| `Wptr` | Workspace pointer: the current process's local memory base |
| `Iptr` | Instruction pointer (implicit in `ibase`/`ibyte`) |
| `Oreg` | Operand register for prefix chains |
| `err_flag` | Architectural error flag (set by `adc` overflow; read by `testerr`) |

Normal corpus and link-boot code begins at MemStart (`0x80000070`);
simulation entry and workspace addresses are configurable. Link count-load sets
the workspace above the rounded loaded image and C to the boot link's
input-channel word. BootFromROM starts the instruction stream at byte
`0x7FFFFFFE`, with workspace `MemStart` and low priority (T425 datasheet §3.5).
The first bus read fetches the aligned word at `0x7FFFFFFC`; execution starts
at its byte offset 2. The two entry bytes normally contain a backward jump
into ROM. The top-level wrapper samples the boot selection at reset and START
and holds it during execution. Present the selection on the synchronous reset
or START clock edge. After the first ROM access, BootFromROM may go
low; after the final link bootstrap byte it may go high without
changing the active execution mode (T425 datasheet §3.5). A subsequent reset or
START samples the current pin for the next bootstrap. A native backend can supply ROM contents through the public external
ports. The explicit attached wrapper supplies pin configuration and the bus
controller with external DMA; physical board qualification remains open.

The [simulation ROM harness](../verification/boot.md#booting-a-cpu-test-from-simulation-rom)
uses these native ports. A software startup program
establishes workspace and timer queues before entering the payload. Parallel
links between cores remain the production on-chip communication path; serial
transport is composed at external physical boundaries. The `link_serial`
receiver uses three samples centred on each bit when `OVERSAMPLE >= 3`, with
spacing `CLKS_PER_BIT / OVERSAMPLE`. The final stop-bit sample precedes the
next start edge, so DATA and ACK frames can follow each other without extra
idle clocks. `OVERSAMPLE` values one and two retain the single-sample path;
the default `4/4` configuration retains its sample positions. The
[serial protocol tests](../verification/links.md#serial-link-tests)
check framing, backpressure and the sampling window.

The shared simulation link bootstrap similarly uses ordinary instructions for
software setup. A primary receives a second stage in upper internal RAM; that
stage loads the payload at MemStart before jumping to it. The model's temporary
loader reservation and timing limits are documented in the
[verification guide](../verification/boot.md#booting-a-cpu-test-from-simulation-rom).

CPU integration fixtures use ROM or parallel-link boot and validate the state
at payload entry before applying their instruction scoreboard. Arithmetic
fixtures preserve accepted-decode probes and independent external-tick
accounting. Reset/reload cases repeat bootstrap on the existing processor.
The [verification guide](../verification.md) documents the shared runners and
[Maintenance](../maintenance/harnesses.md#maintaining-booted-control-fixtures) explains
how to preserve these contracts when extending a fixture.

Scheduler fixtures execute stores, queue-pointer instructions, `gajw` and
`runp` to establish their measured process state. A high-priority Event waiter
is prepared by running a real `in` before returning to the low-priority setup.
The fixture then checks registers, status, queues and the exact accepted-decode
entry before starting its original instruction scoreboard. Reserved-bank
workspaces, including `0x80000060`, use the same architectural operations.
Synthetic NotProcess subcases remain labelled explicitly; software installs
that descriptor with `gajw` to exercise the dispatcher helper branches.

With link boot selected, reset during execution returns the core to `StStart`
(the link-bootstrap waiting state, encoded as 110). Reset assertions must retain
cancellation, ownership and write-suppression checks.
The migration changes test entry and stimulus; it does not change the CPU's
instruction or reset semantics.

FP integration uses the general CPU driver so asynchronous issue and completion
observations retain their existing ownership queue. Boot instructions contribute
to global commit indices while payload limits count only body retirements.
Integer startup preserves the architectural FP bank; payload software establishes
known values before numerical comparisons. Reset/START cancels pending work
without clearing the retained bank. A warm link bootstrap preserves that state
until the payload explicitly initialises it.

## The harness contract

The top level exposes two observation channels that the C++ harness records:

- *Commit trace*: one pulse per recorded instruction carrying
  `pc, fn, op, A, B, C, Wptr`. `op` is the full accumulated operand.
- *CPU write channel*: address, byte enables and new data for CPU writes.
  The harness maintains a memory mirror to attach old and new values
  to trace records. `wr_copy_word_o` marks MOVE and MOVE2D word writes, which
  the harness expands into ascending byte tuples for the enabled lanes.
  Ordinary word stores remain word tuples. Engine DMA writes do not appear
  on this channel.

The core's `retire_valid_r` and `retire_deschedules_r` retain the functional
retirement event and its Analyse classification. The class is captured from the
original instruction operands on the same edge as metadata. Virtual timer quanta
and Analyse admission read these internal registers. Scheduler deferral uses
`sched_retire_pending_r` to retain outgoing-process classification until the
existing retirement edge; it does not add a pipeline or a second commit detector.

Fast accesses, arithmetic-unit launches and branch speculation share the
`dec_op_ok` acceptance predicate. `retire_metadata` centralises opcode metadata
and unmasked Analyse classification. Retirement pulses, scheduler deferral,
prefix clearing, PC/register snapshots and continuation updates stay at their
original execution states; calling the helper adds no clock or register.

`ENABLE_OBSERVATION=1` retains CPU/write/FP metadata and public outputs for
simulation. Zero makes those observations constant zero while functional
retirement, write byte enables, FP jobs and saved FP contexts remain active.
The production modules `t425_core`, `t425_top` and `t425_memory_top` default
`ENABLE_OBSERVATION` to zero, and `t425_hw` fixes observation to zero.
Trace-consuming fixtures and simulation compositions explicitly enable it.
The simulation-only boot harness retains an enabled observation default and
passes that choice explicitly to its processor instance.

An interrupted move emits one instruction record when it suspends. It
resumes without a second move record; resumed writes accumulate into the
next emitted instruction record. Scheduler switches emit no records. This
is the project's interrupted-move trace convention, shared by the RTL and golden model.

`t425_hw` is the hardware integration boundary. It omits trace fanout and
exposes parallel link lanes, core service and timer signals, and defaults to
external timer ticks (`SELF_TICK=0`). Transport
inputs use the processor clock domain. Both production hardware wrappers
synchronise EventReq through two marked registers before it reaches the core;
the reusable `t425_top` and `t425_core` interfaces require a same-clock level.
The core handles edge detection, rearming and acknowledgement, and
`SYNC_TICK=1` synchronises an external tick source. `errorpin_o` combines the
sticky Error flag with ErrorIn, while `error_o` reports the fatal
unimplemented-opcode state. Board clock/reset conditioning, serialisers and
physical memory remain integration work.

The ISPY simulation drivers observe physical fast-RAM engine-write acceptance
before the rising edge (`!rst_i && bram.b_acc_wr`), snapshot its payload and apply
it to the memory mirror once after that edge. A held request, a canceled request
or an external stub acknowledgement is insufficient. Reserved-bank writes use
a separate observer because those ports are not gated by reset; their CPU/engine
lane precedence remains intact. Both observers read selective Verilator signals
through const pointers and add no RTL ports. Missing observations for elaborated
nodes fail instead of manufacturing memory contents.

## Multi-core

Multiple cores communicate through parallel links: each core owns its RAM, and the standalone link engine supports
on-chip parallel links. Historical resource budgets were planning targets;
BRAM mapping checks do not establish logic area, device fit or achievable
clock frequency. Device capacity and timing depend on the selected core configuration;
board operation requires separate validation.
