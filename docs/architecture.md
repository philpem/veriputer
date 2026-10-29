# Architecture

This page explains how the core fits together. It assumes you know roughly what
a transputer is; the [glossary](glossary.md) defines the Inmos terms. For
module ports, parameters and integration examples, see the [HDL user
guide](hdl-user-guide.md). Source citations link to [References](reference.md);
[Source errata](reference-errata.md) explains corrected readings and evidence.

## Reading this page

| Question | Start here |
| --- | --- |
| How does the RTL execute instructions? | [Core FSM and memory ownership](#the-core-fsm) |
| How are RAM, links and external memory connected? | [Block diagram](#block-diagram) and [attached memory](#attached-memory-configuration-and-boot) |
| What happens at reset or during process changes? | [Architectural state](#architectural-state), [Analyse](#analyse-bootstrap-state) and [scheduler timing](#scheduler-priority-and-queue-timing-contract) |
| How does optional floating point overlap integer work? | [T805 FPU execution](#gated-t805-fpu-execution) |
| What timing is supported? | [Current audited coverage](#current-audited-timing-coverage) and the algorithm sections |
| How do I observe execution? | [Harness contract](#the-harness-contract) |

Historical timing tables identify the measured revision. Use current contracts
and their linked tests when integrating or changing the design.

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
[Device identity and diagnostic scope](design/device-identity.md).

## Block diagram

The interactive [T425 execution and memory diagram](diagrams/architecture-t425-core-20261028-234800/t425-core.html)
shows the core, link engine and memory ownership. The
[attached external-memory diagram](diagrams/architecture-t425-memory-20261028-234800/t425-memory.html) follows the
optional pin-controller path through the bridge and startup owner. Both
diagrams describe the RTL at commit 7c2303e; board timing and pad integration
remain unqualified.

```text
                    +-----------------------------------------------+
                    |                  t425_top                     |
                    | BootFromROM selects ROM or link bootstrap     |
                    |                                               |
                    | t425_core <-- port A --> mem_core             |
                    |    |                     dual-port user RAM   |
                    |    +--- fetch ---------> port B <--- link DMA |
                    |                                      |        |
 parallel links <-> | link_engine / reserved register ports         |
                    |                                               |
                    | CPU/engine external requests                  |
                    |    +----> mem_arb ----> selected backend         |
                    |                                               |
                    | CPU commit trace + write channel              |
                    +-----------------------------------------------+
```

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

## Direct parallel host link

`rtl/adapters/c012_parallel.v` connects a C012-compatible host register bus
to a processor's existing parallel byte lane. It reuses `c011_mode2` for
register selection, data/status registers and interrupts, following
[SGS-Thomson Microelectronics (1995b)](reference.md#sgs-thomson-c012),
sections 5.1–5.8. The core's link engine and boot receiver need no changes.

The bridge converts the register front end's transmit pulse into data and
valid held until core acknowledgement. Output-ready therefore records remote
consumption. In the opposite direction, reading input data clears the
front-end flag, but the bridge delays acknowledgement until host chip select
returns high. The next core byte cannot overwrite the current host read.
Both directions retain one outstanding byte and independent backpressure.
The receive bridge also gives the edge-triggered register front end a fresh
offer after each acknowledgement when the boot receiver streams replies
without lowering valid between bytes.

All ports share one clock and the adaptor and core reset together. The path
omits serial framing and rate dividers; an asynchronous host bus or a complete
host card needs its own bus bridge and board controls. See the
[parallel host integration example](hdl-user-guide.md#direct-c012-parallel-host-interface)
for wiring and the sampled bus contract.

## The instruction stream

The transputer instruction stream is a sequence of *bytes*, each holding a
4-bit function and a 4-bit operand contribution:

```
byte:  [ function (high nibble) | operand (low nibble) ]
```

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
[Brüstle (n.d.)](reference.md#inmos-microcode), lines 1097–1117). [Inmos (1988)](reference.md#inmos-acwg) section 11.1 describes silicon prefetch
without specifying this interlock; model parity does not establish a measured
silicon self-modifying-code guarantee.

The encoding rules live in `tools/tp_isa.py`. For `nfix`, complement the
accumulated operand before shifting it left four bits. Independent assembler
vectors check this correction to the published microcode sketch.

### Gated T805 FPU execution

`INCLUDE_T805_FPU=1` selects all 34 secondary FP opcodes and 19 `fpentry`
selectors from the T805 instruction tables and requires `INCLUDE_T800_OPS=1`.
`DEVICE_ID` remains independent. The gate excludes the T425 `unpacksn`,
`postnormsn`, `roundsn`, `ldinf` and `cflerr` handlers. The default retains
those helpers and the T425 `fptesterr` result of true. Integer `fmul` remains
available in both configurations.

`rtl/t805/fpu/t805_fp_stack.v` holds three tagged values. The arithmetic,
conversion and special-value engines are `t805_fp_arith.v`,
`t805_fp_convert.v` and `t805_fp_special.v` in the same directory. The exact
integer/rational model lives in `tools/fp_ieee.py` and `tools/fp_ops.py`.
Arithmetic, comparisons, conversions, scaling, square-root/remainder sequences
and combined memory operations are integrated. The
[numerical contract](design/t805-fpu-numerics.md) records operand domains,
NaN payload/sign conventions, signed zeros and observed compatibility policies.
All 432 FP-related TVS1 T805G cases pass in full with byte-exact, unmasked
comparison in the historical qualification described in [Verification](verification.md).
Numerical and concurrency qualification remain separate from
instruction-cycle timing and physical T805 compatibility.

FP_Error is separate from CPU Error. `fptesterr` pushes its inverse and clears
it; `fpchkerror` propagates it to sticky CPU Error without clearing FP_Error.
Numerical operations combine new causes with the old FP flag. Underflow and
inexact alone do not set it. Rounding selectors persist across integer work;
the next FP operation restores nearest. Raw movement preserves NaN payloads
and FP_Error ([Inmos (1988)](reference.md#inmos-acwg), chapter 7 and appendix G).

No-round conversion retains a 53-bit significand behind its visible
single-length encoding until subsequent arithmetic rounds once. Stack moves,
sequence contexts and the auxiliary priority bank preserve that hidden value.
The version 1 observer continues to show stored-format bits and precision
only; it does not expose the hidden significand.

The CPU owns FP memory transfers. Double loads and stores retain their first
word and commit once after the second response. Reset cancels an incomplete
CPU transfer; an already completed store word remains visible. Numerical
execution has one outstanding job with captured PC, opcode and process owner.
Pure numerical operations release the CPU after issue, so independent integer
arithmetic and stores can progress. A following FP instruction waits. FP stores,
predicates, error transfers and remainder control results synchronise before
returning their CPU-visible result. Completion can update FP state while the
CPU is held for memory startup or an observation drain.

Scheduler activation and restore conservatively wait for an outstanding job
before changing FP ownership. Low-to-high activation copies values, tags,
rounding, FP_Error, hidden no-round bits and sequence continuation state into
an internal auxiliary bank. High-to-high dispatch leaves that saved low bank
intact; actual low resumption restores it. Ordinary process switches do not
save a per-process FP stack, and FP_Error can carry to the next process
(Inmos, 1988, sections 7.10 and 9.5.2). This implementation preserves the
required state but does not claim the T805's exact interrupt-cycle profile.

FP registers and controls have no reset initialisation. Deterministic model
constructor values are not hardware guarantees. Warm reset and software START
retain the live bank while invalidating saved auxiliary ownership; stronger
in-flight Reset/Analyse guarantees remain qualified in the numerical contract.
START cancels outstanding numerical work on its reset edge. A job still pending
at that boundary has no completion frame; an already valid same-edge completion
remains observable. Bootstrap FP operations receive fresh observation metadata.

The separate FP observer reports live state at completion. Its version 1
`commit` identifies the issuing CPU instruction even when later integer
instructions have already committed. Public issue and completion hints let
`tb/tb_t425.cpp` match metadata without changing the ordinary CPU JSONL keys.
See [Verification](verification.md#t805-fpu-numerical-execution-and-overlap) for
focused checks and qualification against the full corpus, and the
[FP numerical contract](design/t805-fpu-numerics.md) for arithmetic scope and limits.

#### FPU range and sticky helpers

Integer-bound checks compare the unscaled significand against an exact power
of two. After the unchanged exponent guards, the supported 32/64-bit bounds
need only a signed nine-bit power and a 64-bit limit. The negative bound is
inclusive; the positive bound is exclusive.

Shift-jam uses seven fixed-distance stages. Each selected stage puts any
nonzero discarded bits into bit zero before a later stage shifts again.
This preserves rounding information while avoiding a second wide variable
shift solely for sticky reduction. Job sequencing and completion cycles are
unchanged.

For four-state simulation, unknown helper inputs select the original wide
mathematical operations. These reference functions are excluded from hardware
with both `SYNTHESIS` and synthesis translation guards. They preserve X/Z
propagation without adding FPGA datapath logic.

#### FPU arithmetic selection and rounding

Finite add/subtract selects aligned operands and an add/subtract control before
a common 128-bit modular result. The captured sign already incorporates the
subtraction opcode. The original procedural guard order, result sign and
exponent selection remain intact, including cancellation and unknown inputs.
This changes combinational selection without adding a clocked stage.

The rounding increment uses the guard bit, lower sticky bits and retained LSB
from the original work value, before the final significand increment:

| Format | Guard | Sticky | Retained LSB |
| --- | --- | --- | --- |
| Binary64 | `work_q[2]` | reduction of `work_q[1:0]` | `work_q[3]` |
| Binary32 | `work_q[31]` | reduction of `work_q[30:0]` | `work_q[32]` |

Nearest-even increments when the guard is set and either sticky or retained LSB
is set. Directed rounding uses the same discarded-bit inexactness and sign;
the other mode/default retains zero increment. The precision-dependent right
shift, final increment, Pack/Round states, error/quotient outputs and completion
cycles are unchanged. Unknown arguments use the original wide rounding
expression in simulation, excluded by both hardware guards described above.

#### Converter right-shift parts

The converter obtains a full 64-bit shifted value, guard bit and sticky bit
from the private `right_shift_parts` helper. For positive counts below 64,
a 66-bit staged shift carries the data and guard while accumulating shifted-out
bits into sticky. Count 64 returns zero data, the original top bit as guard
and the reduction of the remaining bits as sticky. Larger positive counts
return zero data and guard, with sticky equal to the reduction of the value.
The complete shifted result is retained.

The hardware contract covers positive signed 32-bit counts. Integral and
RoundCheck32 negate a negative unpacked exponent, whose bound is `[-1074, 972]`
for arbitrary raw visible and hidden-shadow encodings, tags and operation
values. Its negation at this caller is positive and at most 1074. The packing
caller retains an explicit `shift_count > 0` guard; nonpositive packing shifts
keep the existing left-shift path.

Unknown arguments and nonpositive private calls use the original extraction
expression in simulation, excluded from hardware by both `SYNTHESIS` and
synthesis translation guards. Nonpositive calls have no hardware-equivalence
claim. Function-local defaults keep temporary values defined on every path;
they add no clocked state. Conversion formats, rounding and range/error
policies, and interface timing remain unchanged.

The source-specific qualification history for these implementations is recorded
in [verification](verification.md#historical-selector-and-fpu-qualification).
Fresh acceptance of their combined integration with the later PR32 core passed
full regression, synthesis and all five TVS profiles. See the
[findings and decisions](decisions.md#fpga-implementation).
Current enabled-FPU Virtex-6/Cyclone V physical performance is unmeasured.

### Software floating point support

`ldinf` (#71) pushes the IEEE 754 single-precision positive-infinity bit
pattern (#7F800000), moving the previous `A` to `B` and `B` to `C`. It leaves
the Error flag unchanged and works without an FPU ([Inmos (1988)](reference.md#inmos-acwg) section 7.11.3;
[Brüstle (n.d.)](reference.md#inmos-microcode), lines 2063–2067).

`cflerr` (#73) checks the packed single-precision value in `A`. Either sign of
infinity and every NaN set the sticky Error flag; finite values leave it
unchanged. The instruction preserves `A`, `B`, and `C` and uses the normal
HaltOnError behaviour ([Inmos (1988)](reference.md#inmos-acwg) section 7.11.3; [Brüstle (n.d.)](reference.md#inmos-microcode), lines 2069–2074).

`unpacksn` (#63) discards the sign, returns the fraction in `A` and biased
exponent in `B`, and puts four times the previous `B` plus an operand class in
`C` (zero 0, finite nonzero 1, infinity 2, NaN 3). A subnormal gets exponent 1;
a finite normal gets the implied leading fraction bit at bit 31. The Error flag
is unchanged. This follows [Brüstle (n.d.)](reference.md#inmos-microcode), lines 1979–2008, and silicon vectors;
[Inmos (1988)](reference.md#inmos-acwg) section 7.11.1 incorrectly omits the implied bit.

The `unpacksn` sketch shifts the fraction by nine bits. T425A vectors for
1.0 and the smallest subnormal discriminate an eight-bit shift instead;
the implementation follows those silicon results.

`roundsn` (#6D) packs an exponent in `C` and fraction in `B`, using `A` as
guard information. It rounds to nearest with ties to even and returns positive
infinity for exponents at least 255; the Error flag is unchanged ([Inmos (1988)](reference.md#inmos-acwg) section
7.11.2; [Brüstle (n.d.)](reference.md#inmos-microcode), lines 2010–2031). Although the formal instruction
contract leaves `B` and `C` undefined, their values follow measured T425A
behaviour for compatibility with the register-test interface.

### Long shift compatibility

`lshl` and `lshr` shift the unsigned double word `C:B` by the count in `A` and
return its low word in `A` and high word in `B`. Counts from 0 through 64
follow the documented arithmetic. The formal contract leaves `C` and
out-of-domain counts undefined; the implementation follows measured T425A
behaviour: `C` duplicates the result `B`, and counts above 64 clear all three
registers. Neither instruction changes Error. External TVS1 comparisons cover
84,480 records for each instruction, with 65 as the measured out-of-domain
count. Clearing other counts above 64 is the project policy.

`lmul` returns the unsigned double-word product `B*A + C` in `B:A`, without
changing Error. Its formally undefined `C` follows measured T425A behaviour and
duplicates the high result in `B`; the original `C` remains the input addend.
External TVS1 comparisons cover 204,800 records.

`xword` extends a part-word sign bit: when `B & A` is nonzero it returns
`B | ~((2*A)-1)` in `A`; otherwise it returns `B` unchanged. It pops the previous
`C` into `B`, preserves `C`, and leaves Error unchanged. In the defined
domain, `A` is a positive power-of-two sign-bit bound and `B` is the unsigned
part-word value. The bit-fill policy also matches all 40,960 external TVS1
records, including high bits outside the part word. TVS2 further discriminates
the mask with a non-power-of-two input; see
[findings and decisions](decisions.md#reset-and-silicon-compatibility). Evidence for negative `A`
covers #80000000 only. The microcode's `UnSign` operation reinterprets an
unsigned value; it does not compute an absolute value.

### Undocumented test instructions

The register-test group (`testlds` / `testlde` / `testldd` #23..#25, `teststs`
/ `testste` / `teststd` #26..#28, `testhardchan` #2D) is implemented here but is omitted from the T425 data sheet opcode tables; the authoritative
source is [Harriman (1988), *Transputer Instruction Set Appendix*](reference.md#harriman). The load forms rotate the stack and push an internal
register (`StatusReg`, `Ereg`, or `Dreg`); the store forms write `A` into
the register and pop. `testhardchan` reads and pushes the link engine's
per-channel `Count` / `Ptr` / `DBuff` stack through a dedicated CPU-to-engine
port. `testpranal` (#2A) is documented and separate.

`t425_core` / `t425_top` carry an `INCLUDE_TEST_OPS` parameter (default `1`)
that decodes this group. Set it to `0` to omit the decode and handlers: the
opcodes then take the ordinary unimplemented-secondary path (`StError`)
rather than mis-executing. `testpranal` is unaffected.

## The core FSM

`t425_core.v` implements the machine as one state machine. Its state groups
cover fetch/decode, routed memory access, arithmetic, moves, channels,
scheduling and timer queues. The following states are examples; the complete
state definitions live in the RTL.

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
| CPU internal data | `mem_core` port A; eligible `ldl`/`ldnl` reads issue during decode and complete in `StRead`; eligible `stl`/`stnl` writes use the direct write strobe |
| Instruction words | Demand fetch and speculative fetch use the dedicated fetch interface on RAM port B |
| Link-engine internal DMA | Shares port B and has priority over instruction fetch; a same-word write collision with port A defers the engine transfer |
| External CPU/engine requests | The external-only `mem_arb` selects a master; native request payload remains stable until completion |
| Reserved registers | Dedicated core/link register-bank interfaces bypass user RAM and the external bus |

Fast data accesses require an internal user-RAM address, an available data port
and an idle engine. A fetch occupying port B does not itself occupy port A.
Other data operations use the registered memory sequencer. Its single outstanding
transfer records address, read/write direction and fetch classification. A
background prefetch can overlap decode; a foreground request waits for that
transfer to drain. `body_en` combines this memory progress with command-interface
readiness, so a stall preserves the architectural operation.

Sequential prefetch targets the next word. Direct `j`, taken `cj` and `gcall`
can request their target word; CALL retains its separate frame-write and demand
fetch path. Prefetch issue is conditional on instruction routing, address,
engine state and outstanding requests. It may be skipped without changing
instruction results. Store/coherence checks reject stale instruction data,
including a prefetch completing on a conflicting write. Engine activity also
suppresses speculative adoption.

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
its existing generic expressions. The [FPGA findings](decisions.md#fpga-implementation)
summarise the measured trade-offs and disposition.

The link engine stores its eight reserved words in four byte banks. Each byte
lane selects its write address and data before storage, with CPU, boot and DMA
priority in that order. Unselected CPU byte lanes may accept a different
source's write to another word on the same edge. Reset retains the bank and
does not gate these storage writes.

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

The [simulation ROM harness](verification.md#booting-a-cpu-test-from-simulation-rom)
uses these native ports. A software startup program
establishes workspace and timer queues before entering the payload. Parallel
links between cores remain the production on-chip communication path; serial
transport is composed at external physical boundaries. The `link_serial`
receiver uses three samples centred on each bit when `OVERSAMPLE >= 3`, with
spacing `CLKS_PER_BIT / OVERSAMPLE`. The final stop-bit sample precedes the
next start edge, so DATA and ACK frames can follow each other without extra
idle clocks. `OVERSAMPLE` values one and two retain the single-sample path;
the default `4/4` configuration retains its sample positions. The
[serial protocol tests](verification.md#serial-link-tests)
check framing, backpressure and the sampling window.

The shared simulation link bootstrap similarly uses ordinary instructions for
software setup. A primary receives a second stage in upper internal RAM; that
stage loads the payload at MemStart before jumping to it. The model's temporary
loader reservation and timing limits are documented in the
[verification guide](verification.md#booting-a-cpu-test-from-simulation-rom).

CPU integration fixtures use ROM or parallel-link boot and validate the state
at payload entry before applying their instruction scoreboard. Arithmetic
fixtures preserve accepted-decode probes and independent external-tick
accounting. Reset/reload cases repeat bootstrap on the existing processor.
The [verification guide](verification.md) documents the shared runners and
[Maintenance](maintenance.md#maintaining-booted-control-fixtures) explains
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

### Observed discarded-register values

The core and golden model reproduce measured T425C register tails exposed by
TVS2 memory snapshots. STNL copies the old C into both A and B. SB leaves
A=old C, B=the stored byte address and C=0. Completed scalar MOVE retains A
and advances B/C independently to their final touched words: for positive
count, each advance is `(count - 1 + (pointer & 3)) & ~3`. Copy cursors and
interruption checkpoints remain separate. Ready ALTWT preserves A/B/C.
These discarded values are compatibility policies, not additional live-stack
guarantees. Original discriminating tests and qualification limits are listed
in [Source errata](reference-errata.md#tvs2-register-and-bootstrap-observations).

TESTLDS exposes the measured J0-break enable pattern `0x7f800000` while keeping
that representation separate from internal scheduler flags. Raw TESTSTS
restoration of the J0 flag is not qualified.

## Analyse bootstrap state

Analyse retains the halted Iptr and workspace descriptor for bootstrap A/B
(T425 section 3.8, Table 3.3). The bootstrap adopts its own entry and workspace
without replacing those snapshots. Analyse reset retains Error/HaltOnError
and clears transient scheduling flags. ROM entry waits until Analyse goes
low; link bootstrap can proceed while it remains high.

Analyse and `start` preserve low-page memory. Cold timer-head values are not
specified; software initialises both heads before using timer queues. Reset
disables alarms so stale heads do not trigger a timer walk during bootstrap.

START preserves the caller context for bootstrap A/B, the Error/HaltOnError
flags and J0-break enable, following
[Harriman (1988)](reference.md#harriman), section 6. Its commit record precedes
the handoff; link count-load supplies C with the input-channel identity.
In genuine boot-from-link mode, external Reset holds the live Iptr/Wdesc;
release copies them into A/B once and installs polling Wdesc `MemStart | 1`.
The instruction pointer remains the retained caller pointer during polling;
count-load completion installs MemStart and the first-free workspace before
fetching. Ordinary Reset clears Error/HaltOnError and J0-break enable; Analyse
retains them. Power-on Iptr/Wdesc are unspecified. `bootfromrom_i` selects
ROM entry or this link-bootstrap lifecycle. The public simulation entry
overrides and preload ports have been removed. The opt-in golden bootstrap model
tracks genuine halt-snapshot validity independently of TESTPRANAL reset-mode
reporting, so a later scheduler-empty STOPP reset captures live idle context. The
[findings and decisions](decisions.md#reset-and-silicon-compatibility)
records the reference and published-loader evidence.

## Link commands and ownership

The core keeps one command outstanding. A command is submitted on the edge
that advances its issuing state, then the core waits for `cmd_done` before
using the reply or executing another instruction. Memory wait states cannot
resubmit the token. A completed StatusEnquiry may immediately issue Enable.

An offered output byte remains owned by its transport until ACK. Software
reset preserves the offer; boot handover retains it per port while accepted memory work drains. Its ACK
cannot retire a new boot reply or program byte, and other ports can progress.
The parallel API supplies no capture or cancellation indication, so the
interface treats an offer as irrevocable. This policy does not establish
silicon cancellation timing during software restart.

Output valid and data remain independent of the receiver's combinational
ACK during handover. If ACK is high on the stopping edge, the old producer
retires that byte directly; otherwise the engine saves the offer until ACK.
This keeps a parallel bootstrap receiver's valid-to-ACK response from feeding
back into valid, and prevents an acknowledged byte from being saved and sent
again after re-arm.

A high-priority link wake saves the running process at its actual next PC,
including a taken branch target. Interrupted copies retain their existing
cursor and successor convention. The scheduler switch emits no instruction
record of its own.

The handover candidate for a losing input byte does not depend on memory
completion. The port captures it on the handover edge, preserving ownership
without a combinational ready/activity/request loop.

For an already-requested input, an empty receive buffer can capture a fresh
wire byte and launch its DMA write on the same permitted transport step.
The engine latches the byte, address and byte enables; the port retains the
byte until the write completes. ACK still follows memory retirement. CPU
tokens, an occupied buffer and active DMA exclude this path; retained boot
bytes use their existing capture path. This removes the separate write-launch
clock without adding buffering or extending a transport pass.

For Quartus, the tiny link-register byte arrays request ordinary logic with
`ramstyle="logic"`. The existing `link_engine engine` instance in `t425_top`
also disables `INFER_RAMS_FROM_RAW_LOGIC`, preventing the later recognizer
from rebuilding those arrays as dedicated RAM. The option applies to that
explicit instance, rather than the module definition or project. Global RAM
recognition remains enabled, and the sibling `mem_core bram` user-RAM
instance keeps its original inference settings and parameters.

Both assignments are guarded by `ALTERA_RESERVED_QIS`. Other tools receive
the original functional tokens and inferred-memory default. The live and
registered-completion views still read the same eight words, with unchanged
initial MinInt values, per-byte CPU/boot/DMA write priority, reset retention
and pre-edge read data. No state, transfer or instruction cycle is added.
The measured resource and clock trade-off is recorded in the verification
comparison; the policy does not establish a board clock or an outcome for
other device families or future memories added to the engine hierarchy.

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
inputs use the processor clock domain; the core synchronises EventReq, and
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

## Fractional multiplication

`fmul` (secondary `0x72`) multiplies signed Q1.31 operands in A and B using
the selected multiplier. It rounds the scaled product to nearest, choosing an
even result at an exact half-step, then pops B from C. C retains the unrounded
signed product shifted right by 31, matching the silicon reference outputs even
though [Inmos (1988)](reference.md#inmos-acwg) leaves C undefined. Only MinInt times MinInt overflows; the wrapped
result is MinInt and Error is set. Existing Error remains sticky, with the
normal HaltOnError transition rule.

[Inmos (1988)](reference.md#inmos-acwg) section 5.3.6 specifies fractional multiplication. The corresponding
[Brüstle (n.d.)](reference.md#inmos-microcode) sketch uses off-by-one shift constants: the scaling and halfway
thresholds are `1 << 31` and `1 << 30`, respectively.

<a id="single-length-post-normalization"></a>

## Single-length post-normalisation

`postnormsn` (`0x6c`) reads workspace word zero through the normal memory
handshake and subtracts signed C using a wide intermediate. Exponents below −23
clear A/B/C; exponents from −23 through zero shift unsigned B:A right by one
minus the exponent, preserving the original A through an OR with the shifted
low word. Positive exponents retain A/B and clamp C at 255. W[0] and Error
remain unchanged. The microcode's sticky representation is kept literally
rather than replaced by a single sticky bit ([Brüstle (n.d.)](reference.md#inmos-microcode), lines 2033–2061,
with Range interpreted as 2^32).

## Division compatibility results

DIV and REM retain their defined signed results and Error rules, including
valid MinInt remainder −1. Undefined register tails follow the silicon
reference: successful DIV leaves C as the unsigned remainder minus the absolute
divisor when the unsigned quotient is even; successful REM leaves C as the
unsigned remainder. Successful LDIV repeats its remainder in B/C. On DIV error,
A keeps the divisor and B/C keep old C. Zero-divisor REM returns the old
dividend in A and old C in B/C. Invalid LDIV returns old B in A and old C in
B/C. These choices preserve Error and HaltOnError behaviour; they are
compatibility observations, not additional architectural guarantees.

## Simulation host timing

The ISPY socket harnesses use a monotonic processor-cycle counter and a nominal
processor frequency to enforce host read deadlines. Reset clocks advance this
counter. `tb/ispy_read_protocol.h` owns the shared deadline and output queue
for single-node, two-node and parameterised network harnesses. The harness
captures and acknowledges link output bytes, then retains them until a
negotiated host read requests them. One deadline covers the requested count;
bytes beyond that count or after its deadline remain available to a later read.
Every read ends with a completion or expiry reply.

Wall-clock execution speed does not set semantic expiry. The C host adapter
uses a separate monotonic wall watchdog for a stalled or broken socket
exchange. See [Verification](verification.md) for protocol fields, nominal
clock settings and watchdog configuration.

## Selectable single-word shifter

`SHIFT_ALGORITHM` selects SHL/SHR and LSHL/LSHR; their serial timing rules
differ. For single-word operations, the default, `SHIFTER_SERIAL` (`0`), uses
`t425_shift` to shift one bit per processor clock. `SHIFTER_BARREL` (`1`)
executes in one decode clock. The final opcode decode latches the operands,
exactly `n` clocks shift the value, and one completion clock commits the
instruction. These `n + 2` execution clocks follow T425 table 11.11; prefix
decoding and instruction-fetch waits are additional. Counts are unsigned 32-bit
values. Counts of 32 or more produce zero, but the iterative implementation
continues for the full count.

A and B update together at completion; C and Error remain unchanged. Reset
cancels an unfinished shift. External timer ticks continue while it runs.
Engine pumping and scheduler dispatch retain the existing instruction-boundary
policy used by multiply and divide. The reference appendix's interruptible
instruction list omits shifts; a resumable shift has not been implemented.
The datasheet's 58-clock high-priority Event latency bound has not been
established for unusually large shift counts.

LSHL/LSHR use the same selector with the word-skip implementation described
below. Multiply and divide have separate algorithm selectors. These individual
timing contracts do not establish whole-processor cycle accuracy. `SELF_TICK`
remains an independent timer selection: virtual ticks advance on execution
events, while `SELF_TICK=0` accepts a free-running microsecond tick derived
from the processor clock.


## Selectable CRC implementation

`CRC_ALGORITHM=CRC_SERIAL` (`0`, the default) processes one bit per clock in
a shift register. `crcword` takes 35 execution clocks and `crcbyte` takes 11,
measured from final opcode acceptance through commit, excluding prefixes and
fetch waits (T425 table 11.22). A supplies the data, B the initial CRC, and C
the generator; completion puts the CRC in A and C and the generator in B. Error
is unchanged. Reset cancels an unfinished calculation, and external timer ticks
continue during it.

`CRC_PARALLEL` (`1`) computes the same result in one decode clock. CRC
remains behind `INCLUDE_T800_OPS`. Named constants come from
`t425_algorithms.vh`, included inside each module. Both selectors pass through
the hardware and network wrappers. Selecting a faster algorithm intentionally
changes latency; it is not padded back to the serial algorithm's count. These
blocks alone do not establish timing accuracy for the complete processor.


## Multiplier execution

The serial multiplier samples operands on the accepted final-opcode edge and
exposes its final sum before the last iteration edge. The core commits on that
edge, giving `lmul` 33 execution clocks: setup plus 32 iterations. Prefixes and
fetch waits remain additional. A and B receive the low and high words of
unsigned `B*A+C`; C retains the measured silicon high-word result. Error is
unchanged.

`prod` scans the absolute value of signed A and stops when that short operand
is exhausted. MinInt has magnitude 2,147,483,648; magnitude is not truncated to
a signed 32-bit value. Its low-word result wraps without setting Error. Native
execution takes `max(1, bit_length(abs(A))) + 1` clocks. With
`ACCURATE_INSTRUCTION_TIMING=1`, instruction overhead matches T425's positive
`b+4` and negative `m+5`. For nonzero operands, b and m are zero-based
highest-set-bit indices in positive A and abs(signed A), respectively. A
positive A=3 therefore has a published five-clock cost; that is not a fixed
PROD cost.

`mul` and `fmul` use all 32 iterations and take 33 native execution clocks.
Accurate timing mode adds instruction overhead: MUL takes 38 clocks and FMUL
takes 35 or 40, depending on whether rounding increments the result. Signed
overflow and fractional rounding rules are unchanged. Architectural registers
and Error update only at completion; external timer ticks continue, and reset
cancels unfinished multiplication.


## Aligned internal-RAM MOVE

With external ticks (`SELF_TICK=0`), positive word-multiple MOVE lengths and
aligned source/destination ranges wholly inside internal user RAM use one read
clock and one write clock per word. Setup and completion add eight clocks,
giving `2*w+8` basic execution clocks (T425 table 11.14). A 16-byte copy takes
16 clocks instead of the byte path's 80. Prefixes, fetch refill and contention
remain additional. The reserved register page, unaligned ranges, partial words,
nonpositive counts and external ranges retain the existing byte path.

Reads follow the preceding word write, preserving forward overlap for aligned
ranges. The read/write pair is atomic; high-priority timer, link and pin-event
wakes are checked before the next read. Cursor journals advance only after a
completed write. Resume retains the existing single-record trace convention,
and the write marker preserves byte-ordered old/new values even when remaining
writes attach to the next instruction's record. Self-modifying writes invalidate
both the current instruction word and the prefetch buffer.

`SELF_TICK=1` retains byte checkpoints and virtual per-byte timer quanta.
It does not measure elapsed processor-clock time and does not use this word
path. Unaligned overlapping MOVE semantics and the reference's last-word rewrite
on interruption remain separate compatibility questions; this repair preserves
the existing byte path and resume policy.


## Accurate instruction timing coverage

`ACCURATE_INSTRUCTION_TIMING=1` enables the audited computational timing below;
its default is `0`. The core latches results and Error actions, then commits
at the reference clock count. Registers and Error remain unchanged during
padding, reset cancels it, and external ticks continue. Costs count accepted
final opcode through architectural commit, excluding prefixes and fetch waits.

| Instruction | Basic execution clocks in accurate mode, stock selectors |
|---|---:|
| EQC, GT, LADD, LSUB, CSUB0 | 2 |
| LSUM, LDIFF, CCNT1 | 3 |
| TESTERR, Error clear / set | 2 / 3 |
| MUL / LMUL | 38 / 33 |
| PROD, positive / negative A | b+4 / m+5 |
| PROD, A=0 | 3, inferred from the recovered T425C path |
| FMUL, no rounding increment / increment | 35 / 40 |
| DIV / REM / LDIV | 39 / 37 / 35 |
| LSHL/LSHR, count n in 0..64 | n+3 below 32; n-28 otherwise |
| NORM, normalisation shift n | n+5 below 32; n-26 for 32..63; zero input 3 |
| BITREVWORD / BITREVNBITS, count n in 0..32 | 36 / n+4 |
| BITCNT, nonzero A | highest set-bit index+2 |

Bit and CRC operations retain their `INCLUDE_T800_OPS` feature gate. Serial
SHL/SHR and CRC already supply their reference counts. Selecting barrel
SHL/SHR, barrel LSHL/LSHR or parallel CRC still gives one-clock execution with
accurate mode on. Aligned MOVE's independent `2*w+8` path requires
`SELF_TICK=0`; virtual timer compatibility retains byte copying. Use external
ticks to relate execution clocks to physical timer time.

Timing coverage remains partial. The audited internal-RAM control paths are
summarised below; LB/SB, other memory operations, channel/queue subcases and
unaligned MOVE still require separate timing evidence. BITCNT zero and
out-of-domain counts have no published timing claim. Functional TVS1/ISPY
passes do not prove whole-ISA timing accuracy. Native external transfers may
use backend-dependent latency. The implemented attached T425 controller
emits pin cycles through a clock bridge; its pin-cycle duration and
processor-visible transaction latency are different quantities. See
[external pin timing](#standalone-external-pin-timing-foundation).

## Historical control-flow and scheduler timing assessment

A fresh internal-RAM assessment at revision `4cc22cc` measured both timing
modes. The table below counts clocks from acceptance of the final opcode byte
until acceptance of the first successor byte, excluding the successor's
execution edge. Prefixes are measured separately and cost one accepted decode
edge each. This includes target refill, whereas the architectural trace may
commit before refill finishes. Datasheet section 11.1.3 defines basic operation
costs plus one clock per prefix; it does not define our trace commit point.

| Control operation | Baseline clocks to successor byte | T425 basic clocks |
|---|---:|---:|
| J | 2 | 3 |
| CJ taken | 2 | 4 |
| CJ not taken | 1; 3 at instruction-word end | 2 |
| CALL | 11 | 7 |
| RET | 5 | 5 |
| GCALL | 2 | 4 |
| LEND continuing | 13 | 10 |
| LEND exiting | 8 | 5 |

The measurements cover all final-opcode byte alignments and all direct-transfer
target byte alignments. At that revision, accurate mode left these paths
unchanged. These are historical measurements; use the tracked control-timing
tests to check the current contract.

At that revision, J, CJ and GCALL needed accurate-mode overhead with explicit
successor-fetch accounting. RET already matched the basic cost when its target
fetch is counted; padding its three-clock trace latency to five would add
unnecessary delay. CALL needed an optimisation: four routed stack writes
consume two edges each, then demand target fetch consumes another two. Fast
internal-RAM writes and overlapping target fetch were candidates. The physical
fetch port is separate, but the shared `mem_busy` sequencer still serialises
routed accesses; adding CALL to branch prefetch alone does not solve this.
Stack/code aliasing, fetch invalidation and engine ownership must remain
correct.

LEND had avoidable routed-memory overhead and refetched even a sequential
same-word successor on exit. The recommendation was to optimise its count/index
accesses and successor handling before adding accurate-mode overhead. Prefix
word-boundary refill also needs its own throughput checks: accepted prefix cost
alone does not account for refill bubbles.

### Historical scheduler measurements

The scheduler assessment uses controlled initial queue/save registers, internal
code and workspaces, no transport traffic, and external-timer mode. These are
deterministic isolated measurements, rather than end-to-end workload timings.
At that revision, both accurate-mode settings gave the same scheduling costs.
Using the same final-opcode-to-next-byte metric:

| Scheduler path | Baseline clocks | T425 basic instruction clocks |
|---|---:|---:|
| STOPP, one / two queued low processes | 9 / 11 | 11 |
| STOPP, high process restoring saved low context | 18 | 11 |
| RUNP, low process starting high process | 18 | 10 |
| RUNP, enqueue at current priority, empty / nonempty queue | 1 / 2 | 10 |
| STARTP, enqueue child | 3 | 12 |
| ENDP, count greater than one, one queued successor | 11 | 13 |
| ENDP, last process continuing parent | 7 | 13 |

The reference column is the basic instruction table, not a separately published
cost for every queue/save subcase. Prefixes remain additional clocks. Queue
length and priority make blanket padding inappropriate: some paths already
exceed the reference while enqueue paths finish much earlier.

At that revision, an already armed high-priority Event waiter reached its first
handler byte 23 elapsed clocks after a synchronous request at a clean
instruction boundary. A request immediately after accurate DIV started took 61
clocks; SHL by 32 takes 56. Datasheet section 6 specifies typical Event latency
of 19 and maximum 58 processor clocks with internal accesses. The isolated DIV
result therefore identified a timing gap for repair. The harness bypasses
physical pin synchronisation and does not certify pin-level timing or bound
engine traffic. It records first accepted handler byte, separately from the
earlier EventAck.

The assessment recommended reducing save/restore and activation overhead in
`StSaveW`, `StSnpRstN` and `StActR`. At that revision, saved registers used
routed low-page transfers; queue links and saved Iptr used routed memory. The
subsequent repairs below introduced faster register-bank transfers and safe
internal-RAM access before assigning overhead to enqueue, stop and end paths.
They preserve atomic instruction completion, MOVE checkpoints,
Error/HaltOnError state, queue order and invisible scheduler switches.

External timer clocks already advance through instruction and scheduler waits.
Existing tests confirm timer rate, workload-independent low-priority time
slices, and correct instruction-prefix adoption when an Event diverts decode.
The assessment found timing improvements to make, without demonstrating a new
functional scheduling failure. Long serial shifts still execute the full count;
these isolated Event samples do not establish a universal interrupt bound.
The tracked scheduler timing tests check the current implementation.

The assessment identified two further paths addressed by subsequent repairs. At
that revision, StEngPump ran transport work to quiescence before timer/Event
arbitration; sustained traffic was excluded from these measurements. Timer
insertion (StInsT/StInsC) and deletion (StDistD1) walked linked lists without
high-priority service checkpoints. The [Brüstle (n.d.)](reference.md#inmos-microcode) main loop services high
requests between InsertMiddleStep/DeleteMiddleStep iterations. Reproducing that
behaviour required a resumable timer-walk context to preserve the cursor.
Queue-length-sensitive latency tests should distinguish this reference
difference from unavoidable memory wait states.

### Register-bank save and restore

Scheduler register transfers now use the existing core-bank CPU port directly
when no routed transaction or armed write owns it. StSaveW writes one saved
slot per processor clock; StSnpRst/StSnpRstN consume combinational bank reads.
Other transactions retain their routed sequencing. In `core_regs`, an engine
write wins a same-byte CPU collision; unselected byte lanes retain their
CPU updates. There is no simulation preload port. Each save retains its architectural write
metadata; scheduler switches emit no instruction record.

This reduces the isolated accurate-mode Event response after DIV from 61 to 54
clocks, after MUL from 60 to 53, after SHL32 from 56 to 49, and during the
aligned MOVE16 sample from 35 to 24. Low-to-high RUNP occupancy falls from 18
to 11 and interrupted-low restore from 18 to 12. These measurements exclude
physical Event synchronisation and transport traffic. Independent tests check
arithmetic results before preemption, saved continuation/registers/flags, MOVE
cursors, queue sizes 0/1/2, restore with zero registers, and reset during save.
A universal Event response bound is still not claimed.

### Resumable timer walks

In real-time mode (`SELF_TICK=0`), low-priority timer insertion and deletion
now permit high-priority service after an unsuccessful queue comparison. Final
linking/unlinking and deadline rearming complete atomically. These are the
InsertMiddleStep/DeleteMiddleStep boundaries of [Brüstle (n.d.)](reference.md#inmos-microcode). A/B/C and
TimeIns/TimeDel publish the reference cursor; DIST has already cleared A at
that boundary. The standard six save words preserve those registers, flags and
successor Iptr. A private suspended-low frontend bank preserves the initiating
instruction's trace metadata while high timer operations use the live scratch
registers. Restore resumes the walk before fetching another instruction, and
completion emits the original timer instruction once.

Writes from the unfinished low instruction can therefore precede high-process
commits in real-time mode. The write channel remains ordered and each completed
instruction gets one record. `SELF_TICK=1` retains atomic timer operations and
the deterministic instruction-level golden trace grouping. Real-time fixtures
use ordinary memory sequencing and check actual interleaving independently.
Reset clears the private continuation, and resumed fetch invalidates cached
instruction words in case the high process changed code. Normal high/low timer
queues are separate; arbitrary writes into another process's queue do not
provide an additional cursor-consistency guarantee.

A high task's edit to public SaveBase.Iptr remains authoritative on timer
resume. The private bank preserves original trace identity, while completion
uses the restored successor for the low workspace Iptr and subsequent fetch.
This is checked with a redirected continuation whose prefixes cross a word
boundary, alongside unchanged-successor cases.

### Bounded transport service


Real-time transport pumping now alternates bounded bursts with CPU work.
A burst issues at most four registered transport steps, and a pending high
request stops further issue immediately. The core then waits for the current
complete DMA pass to retire before granting one instruction or copy checkpoint.
The credit survives prefix decoding and scheduler service so a newly activated
high task can execute while a long low-priority transfer is still actionable.
The next CPU boundary permits another burst. Idle and MOVE/copy pumping use
the same retirement rule. Virtual mode retains drain-to-quiescence ordering.

link_engine exports `dma_idle_o`; the core requires both DMA idle and the old
registered step pulse low before yielding. This prevents a same-edge launch
from being overlooked and never cancels a held memory request. The four-step
quantum is an arbitration policy, not a claimed Inmos microcode count. External
memory response time and physical Event synchronisation remain separate. A
sustained low-priority TX/RX fixture checks ordered 256-byte transfers, handler
progress before completion, stable outstanding requests and reset. With an
Event raised just after accurate DIV starts under this traffic, the first
handler marker arrives after 56 synchronous processor clocks.

### Activation and control-flow improvements


The final register-save edge can also read a new process's internal-RAM Iptr
on the existing user-memory port. Activation consumes that synchronous response
instead of issuing a second routed read. STOPP and active STOPERR write an
internal workspace Iptr in decode. Busy ports, engine activity, reserved
addresses and external addresses retain routed access. Reset discards the
activation response and blocks the fast store; stores still invalidate cached
instruction words and report their architectural writes.

Before the queue-path timing repair, these changes reduced low-to-high RUNP
occupancy to 10 clocks and high STOPP restoring low context to 11. Native
mode retains those accelerated paths. The earlier isolated Event responses were
53 clocks after DIV, 52 after MUL, 48 after SHL32 and 23 during MOVE16.
The priority/queue contract below replaces those selected-path accurate costs
with recovered branch-specific budgets. Asynchronous Event service retains its
separate caller path.


Internal-RAM CALL now writes C, B, A and return Iptr on consecutive port-A
edges, preserving their write-trace order. Commit and ordinary target refill
bring basic occupancy to seven clocks. LEND uses synchronous count/index
accesses through the same port; accurate mode gives ten clocks on continuation
and five on exit, including successor fetch. Native mode retains its faster
execution. The entire record must be user RAM; reserved or external records
use routed access. After selecting a fast path, its memory update finishes
atomically before boundary service. All fast control stores invalidate cached
instruction words and prefetches on an address match.


Accurate direct-control timing now includes target refill: J takes three basic
clocks, CJ takes four when taken and two when not taken, and GCALL takes four.
RET remains five. Delayed branch commit keeps its register result and trace
record together. A completed prefix prefetch can be adopted on its ready edge;
the two-byte NFIX/J loop takes four clocks in accurate mode, including its
word-crossing placement. Native mode retains faster branch execution. These
are isolated internal-RAM costs; externally stalled fetches add latency.

## Current audited timing coverage

The following summary covers implemented control paths. Final external
validation passes full TVS1 and the 33-case ISPY matrix. Costs run from
final-opcode acceptance to first successor-byte acceptance, including refill
and excluding prefixes.

| Internal-RAM operation | Accurate basic clocks |
|------------------------|-----------------------|
| J | 3 |
| CJ taken / not taken | 4 / 2 |
| CALL / RET / GCALL | 7 / 5 / 4 |
| LEND continuing / exiting | 10 / 5 |

Final-opcode and direct-target byte alignments are covered. The accurate
NFIX/J loop takes four clocks per iteration, including a prefix crossing a
word boundary. Cold instruction-fetch waits are separate. CALL/LEND and safe
activation mechanisms are described above; this table does not broaden their
internal-memory timing claim to routed external accesses.

The scheduler contract below defines recovered priority and queue budgets;
paths outside that contract still need separate reference reconciliation.
Additional targeted coverage for records crossing an internal/reserved or
internal/external boundary and later CALL reset edges would strengthen the
audit; these coverage gaps are not observed defects. Whole-processor cycle
accuracy and a universal physical Event bound remain unvalidated.


Memory completion uses the pending transfer's latched address and read/write
type. Request routing still uses the candidate address. The external-memory
arbiter returns ready only to its latched owner, so an idle backend response
cannot acknowledge a fresh ungranted request. These changes separate request
selection from completion and remove the virtual-timer/prefetch dependency
cycle found by the flattened FPGA check. They add no state or transfer cycle;
the native backend retains its two-edge request/response protocol.

Foreground completion data also uses the pending transfer's registered source
classification. A private asynchronous read-only port observes the same
20-word core register bank, addressed by `mem_xaddr` or the explicit scheduler
fast-read address. The original CPU/engine ports, writes, byte priority and
retained storage are unchanged. Coupled fast loads retain their existing data
overrides. StFetch and speculative capture/adoption retain the original live
data view, including unusual direct-core boot-control combinations. This
separates data routing without adding a pipeline or memory-handshake cycle.

The fixed core-register window accepts every byte address from
`0x80000020` through `0x8000006f`, including unaligned accesses. Its binary
decoder checks the fixed high address prefix and the low window bits rather
than subtracting the base. The link-page decoder, user-RAM bounds and all
five consuming qualifications remain unchanged. This function is independent
of `INT_RAM_WORDS`; it adds no state, port or memory/instruction cycle.

For a simulation address containing any X or Z, the decoder evaluates the
exact original unsigned subtraction/comparison. The fallback is excluded
from hardware by both the synthesis pragma and SYNTHESIS guard. Unknown
low bits retain the original comparator's behaviour even though binary
bits 1:0 do not affect membership. Bounded function verification is separate
from full-core functional qualification and physical timing evidence.

An idle `!mem_rdone` does not prove foreground ownership: a prefetch can
complete with both busy and rdone clear. Other architectural consumers use a
busy transaction, a captured word or an explicit fast-read path; `arch_start`
blocks an unowned `rd_act` until its request edge. The original live
link-register input remains available to request and fetch paths;
architectural completion uses the dedicated view below.

The engine also exposes a private asynchronous link-bank completion view.
`cpu_eng_completion_hc_o` carries `mem_xaddr[4:2]` from the core;
`t425_top` connects it to `link_engine.completion_hc_i` and returns
`completion_rdata_o` to `cpu_eng_completion_rdata_i`. Architectural link-page
completion uses this data. The live CPU register index and read value still
serve the original request and fetch paths. Direct-core protocol fixtures
connect both data inputs to their existing synthetic endpoint; standalone
engine fixtures explicitly bind the unused tap.

Both views read the same eight words before a simultaneous write. The
original per-byte CPU, boot and DMA arbitration, initial MinInt contents,
writes during reset and subsequent updated values remain unchanged. The
new view adds no request, state or transfer cycle. An earlier Cyclone V fit
replicated the bank into four additional M10Ks. The current Quartus logic-bank
policy described under [link ownership](#link-commands-and-ownership) prevents
that tiny-bank RAM inference. The [mapping record](verification.md#quartus-tiny-link-bank-mapping)
separates the earlier cost from the subsequent implementation.


Fetch suppression requires a matching outstanding speculative transfer or a
valid buffered word. Branch and sequential wait markers can survive the
invalidation of their word during engine activity; a marker alone cannot
suppress the demand read. Fetch waits for a matching outstanding transfer
through additional memory wait states, even after its original marker clears.
If the speculative word was discarded, the core reads the target again before
decoding it. Clean branch timing remains unchanged.

## Scheduler priority and queue timing contract

Accurate mode uses the following path-specific timing contract for clean
internal-RAM
scheduler opcodes without due timer/link requests or suspended MOVE/IO/timer
walk context. Prefixes are excluded. Occupancy starts at accepted final opcode
and ends at the first accepted successor **byte**, including target refill.
Native mode retains its accelerated sequencing.

| Clean path | Accurate contract clocks |
|------------|--------------------------|
| RUNP high caller enqueueing high, empty / nonempty | 8 / 9 |
| RUNP low caller enqueueing low, empty / nonempty | 9 / 10 |
| RUNP high caller enqueueing low, empty / nonempty | 8 / 9 |
| STARTP high-priority enqueue, empty / nonempty | 10 / 11 |
| STARTP low-priority enqueue, empty / nonempty | 11 / 12 |
| RUNP low to high, active / idle context | 18 / 10 |
| RUNP low to low idle / STARTP low idle | 8 / 10 |
| STOPP own queue, singleton / multiple | 10 / 11 |
| ENDP nonlast own queue, singleton / multiple | 11 / 12 |
| STOPP high restoring low / ENDP nonlast high restoring low | 18 / 19 |
| ENDP last, either priority | 7 |
| STOPP high with saved NotProcess, low queue singleton / multiple | 14 / 15 |
| ENDP nonlast with saved NotProcess, low queue singleton / multiple | 15 / 16 |

These budgets are inferred from recovered T425 Rev C control paths, checked
against raw ROM branches and calibrated with published internal-memory control
costs. They are not silicon timing captures. The RTL contains no ROM words.
An internal read/write is an action within its microword, not another clock;
the final Next flag is not a separate clock. A late Iptr change needs one
refill clock, while an early change can overlap the remaining restore tail.

Published Table 11.18 lists ENDP as 13 without queue-subcase detail. Recovered
Rev C clean nonlast own-queue paths instead give 11/12, and last gives 7.
The implementation follows the stated recovered-path contract; it does not
claim an independently measured correction to the published table. Preserve
both readings and the calibration discrepancy when documenting timing changes.

Empty-queue STOPP/ENDP enters idle, so there is no finite successor-byte
budget. Count entry into the first idle state separately: low STOPP 3, low
nonlast ENDP 4, high saved-NotProcess STOPP 7 and nonlast ENDP 8 clocks.
Including the first executed idle iteration adds one. NotProcess execution
fixtures are synthetic branch coverage, not ordinary running programs.

The core defers each opcode commit until the selected budget and successor
refill are ready. The coupled internal RAM port reads queue links and ENDP
records on consecutive edges; native and unsupported addresses retain routed
access. Reset clears pending timing and suppresses new direct memory strobes.
STARTP/ENDP retain their existing Analyse eligibility: an early request commits
and halts before dispatch; a later request completes an already-started atomic
dispatch and preserves the initiating instruction context.

Asynchronous Event/timer/link callers have separate activation/save entry
paths; RUNP's 18 clocks is not a shared interrupt latency budget. MOVE/IO and
resumable timer continuations require additional branch-specific cursor, memory
and engine work. Supported bounded checkpoints are described below. External
waits and physical input synchronisation remain separate; complete ISA cycle
accuracy and a universal Event bound are not established.

## Bounded scheduler continuation checkpoints

Accurate mode times the initial continuation checkpoint separately
from clean successor-byte occupancy. For an inclusive N-execution checkpoint,
execution occurs at accepted-relative offset D(N-1); a clean N-clock successor
budget instead ends at D(N). Do not combine these metrics.

| Resumed path | STOPP inclusive execution | ENDP nonlast inclusive execution |
|--------------|---------------------------|----------------------------------|
| Stock 1D MOVE entry | 20 (D19) | 21 (D20) |
| First MOVE source read | 21 (D20) | 22 (D21) |
| TimeIns first middle TLink read | 21 (D20) | 22 (D21) |
| TimeDel first middle TLink read | 20 (D19) | 21 (D20) |

Eligibility is narrow: stock 1D MOVE has exactly the Move flag, allowing Error
and HaltOnError, with internal first source/destination accesses. Real-time
timer resume requires the private saved bank, matching workspace descriptor
and internal cursor. IO, 2D, mixed flags and external fallbacks retain their
existing sequencing without these timing claims. Native timing stays unchanged.

`StSchedResumePad` emits the deferred high scheduler opcode
record once before low cursor work. Original low trace identity, restored
public SaveBase.Iptr and ordered writes remain authoritative. Padding covers
only this initial checkpoint, not the whole MOVE or timer walk. Reset discards
the continuation and pending opcode; an eligible Analyse request commits its
original END record and halts before a resumed memory request. These inferred
reference budgets do not establish a universal latency bound or whole-ISA
cycle accuracy.


## Selectable multiplication

`MUL_ALGORITHM` selects `MULTIPLIER_SHIFT_ADD=0` (the stock default),
`MULTIPLIER_BOOTH_RADIX4=1` or `MULTIPLIER_INFERRED_DSP=2`. The DSP pipeline
is described below. The two iterative options implement unsigned 32-by-32
multiplication with a 32-bit addend; the core retains signed MUL overflow
handling, PROD's low-word result, LMUL carry and FMUL rounding and error
behaviour.

Booth recodes two multiplier bits per step. Full unsigned multiplication uses
17 groups, including the leading-zero group needed when bit 31 is set.
PROD retains early exit: its absolute operand needs
`floor(bit_length(abs(A))/2)+1` groups, including one group for zero.
Requests while busy are ignored and reset cancels an operation.

A non-zero arithmetic algorithm bypasses artificial instruction timing padding
even when `ACCURATE_INSTRUCTION_TIMING=1`. Booth MUL, LMUL and FMUL therefore
take 18 execution clocks; PROD takes its group count plus one. Stock algorithms
retain reference timing when enabled. Prefixes and fetch stalls are separate
from these execution counts. Selecting a faster block does not disable timing
for unrelated instructions.


## Selectable division

`DIV_ALGORITHM` selects three implementations of the same unsigned 64-by-32
non-restoring recurrence, producing quotient and remainder together:

| Value | Named constant | Steps per clock | Iteration clocks | Native execution clocks |
|---|---|---:|---:|---:|
| 0 | `DIVIDER_NONRESTORING` | 1 | 32 | 35 |
| 1 | `DIVIDER_NONRESTORING_2BIT` | 2 | 16 | 19 |
| 2 | `DIVIDER_NONRESTORING_4BIT` | 4 | 8 | 11 |

The core retains signed DIV/REM correction, LDIV overflow checks, register
results and Error/HaltOnError behaviour. Stock accurate execution remains 39
clocks for DIV, 37 for REM and 35 for LDIV. Non-zero algorithms skip artificial
padding in both timing modes; operand capture, arithmetic completion and
architectural retirement still require their actual clocks. Prefixes and fetch
stalls are separate from these execution counts.

At a common clock frequency, two-step division uses 45.7% fewer execution
clocks than native stock; four-step uses 68.6% fewer. More cascaded arithmetic
lengthens the combinational path, so these counts do not establish physical
elapsed-time improvement. Eight-step division is deferred: it would save only
four more execution clocks while increasing area and dependent arithmetic
depth substantially. Four steps is the selected upper bound for this batch.


## Inferred DSP multiplication

`MUL_ALGORITHM=MULTIPLIER_INFERRED_DSP` (2) selects a portable pipeline using
four unsigned 16-by-16 Verilog multiplies. The pipeline captures operands,
registers the four partial products, registers their 64-bit reconstruction,
and commits the addend and optional sign correction. MUL, PROD, LMUL and FMUL
take four execution clocks in either instruction timing mode; PROD uses fixed
latency for this option. Tiny PROD operands can finish sooner on an iterative
option because of early exit. Prefix and fetch stalls remain separate.

Private operand and partial-product registers have no reset, allowing FPGA
synthesis to pack them into DSP blocks. Reset clears the phase state and public
result, cancelling pending work and masking stale datapath values until a new
operation finishes. Starts while busy, including the completion edge, remain
ignored. This is one outstanding operation, not a stream accepting one request
per clock. The core retains its instruction-specific overflow and FMUL rounding
logic. The RTL instantiates no manufacturer-specific primitives.


## Selectable long shifts

`SHIFT_ALGORITHM=SHIFTER_SERIAL` (0) uses `t425_longshift` for LSHL/LSHR.
For counts from 32 through 64, operand capture first transfers a whole word
and supplies zeros; subsequent clocks shift one bit each. Smaller counts shift
the complete double word one bit per clock. Native serial execution takes
`n+2` clocks below 32 and `(n-32)+2` clocks otherwise. Accurate stock execution
retains T425 table 11.12: `n+3` below 32 and `n-28` for 32 through 64.
The additional stock overhead uses the existing deferred commit path.

`SHIFTER_BARREL` (1) commits directly on decode in one execution clock in
either timing mode. It skips reference padding. Both choices retain the
measured low/high/high stack result, sticky Error and all-zero result for
unsigned counts above 64. Those invalid counts commit directly in one clock.
Reset cancels pending serial work or padding; ticks continue throughout.

<a id="selectable-normalization"></a>

## Selectable normalisation

`NORM_ALGORITHM` selects normalisation of the unsigned double word `B:A`.
`NORMALIZER_SERIAL` (0) checks the upper word for zero, transfers the lower
word when needed, then shifts one bit per clock until bit 63 is set. It returns
the normalised low/high words in A/B and total shift count in C. Zero leaves
A/B unchanged and sets C to 64. Error and HaltOnError are unchanged.

Native serial execution takes `n+2` clocks for fewer than 32 shifts, `n-30` for
32 through 63, and two clocks for zero. Accurate stock mode retains T425 table
11.12: `n+5`, `n-26` and three clocks respectively. The completed serial count
selects the additional stock overhead; the default path needs no combinational
leading-zero detector. `NORMALIZER_CLZ_BARREL` (1) uses leading-zero detection
and a barrel shift, committing in one execution clock with either timing
setting and without reference padding.


## Selectable bit count

`BITCNT_ALGORITHM=BITCOUNTER_SERIAL` (0) consumes one bit of A per clock,
adding each set bit to the original B modulo 32 bits. It stops when the
remaining A becomes zero and commits on the final bit. Nonzero A takes
`bit_length(A)+1` execution clocks; zero commits in one clock. This natural
serial timing matches the reference with either instruction-timing setting.

`BITCOUNTER_PARALLEL` (1) uses a balanced population-count tree and commits
in one execution clock with either timing setting. Both choices pop the
stack: A becomes the sum, B becomes the original C, and C is retained.
Error and HaltOnError remain unchanged, including on accumulator wrap.
Reset cancels serial work; timer ticks continue while it executes.

## Bit reversal

BITREVWORD reverses all 32 bits of A and preserves B/C. BITREVNBITS uses the
count in A to reverse the low bits of B, puts the result in A and pops C into
B. Both instructions preserve Error and require `INCLUDE_T800_OPS=1`.

The current RTL computes reversal in parallel. BITREVNBITS adds a variable
shift; there is no BITREV algorithm selector or serial reversal unit. Native
execution takes one decode clock. Accurate mode pads BITREVWORD to 36 clocks
and BITREVNBITS to `n+4` for counts from zero through 32. Counts outside that
domain retain the compatibility policy and have no new reference timing claim.
The [BITREV findings](decisions.md#parallel-bitrev) explain
the decision to retain this implementation.

## MOVE2D filter restoration

On resuming an interrupted MOVE2D, the core restores the filter variant from
saved architectural status. A high-priority handler can run its own MOVE2D
without changing the interrupted process's filter.

## Aligned internal-RAM MOVE2D

With `INCLUDE_T800_OPS=1` and external ticks (`SELF_TICK=0`), MOVE2DALL,
MOVE2DNONZERO and MOVE2DZERO transfer aligned internal rows a word at a time.
Each eligible row has a positive width divisible by four, aligned source and
destination addresses, and complete source and destination ranges inside
internal user RAM. Eligibility is checked for each row, so a stride that
changes alignment or crosses the internal boundary selects the existing byte
path for that row. Reserved-register-page accesses, partial words, unaligned
rows and external ranges retain the byte path. Nonpositive dimensions retain
their existing no-copy behaviour.

Each word takes one read clock and one write clock. MOVE2DALL enables all four
byte lanes. MOVE2DNONZERO enables lanes containing nonzero source bytes;
MOVE2DZERO enables lanes containing zero bytes. A word with no enabled lanes
advances the cursor without writing RAM or emitting a write tuple. A/B/C and
Error retain their existing values.

The read/write pair is atomic. High-priority timer, link and event wakes are
checked before the next read, and an active engine pump can claim the shared
port at that checkpoint. Row and column cursors advance after the transfer.
Suspension and resume retain the existing single-record trace convention and
restore the copy's filter independently of any MOVE2D operation performed by
the high-priority process. Reset cancels pending word transfers and row padding.
Actual stores invalidate matching instruction and prefetch words, preserving
coherence when source or destination aliases code.

`MOVE2D_ALGORITHM=MOVE2D_T425` (`0`, the default) follows the global
`ACCURATE_INSTRUCTION_TIMING` setting. `MOVE2D_FAST` (`1`) removes MOVE2D row
and initialisation padding even when accurate instruction timing is enabled.
Both selections use the same masked word-transfer implementation.

| MOVE2D_ALGORITHM | Global accurate timing | Eligible row timing | MOVE2DINIT |
| --- | --- | --- | --- |
| `0` (T425) | `1` | `(2*p+23)*r` | 8 clocks |
| `0` (T425) | `0` | `2*P+r+9` | 6 clocks |
| `1` (FAST) | either | `2*P+r+9` | 6 clocks |

For an uninterrupted eligible copy, let `p` be words per row, `r` be rows, and
`P=p*r` be total words. Native execution takes `2*P+r+9` clocks from accepted
final decode to retirement. With the T425 selector and
`ACCURATE_INSTRUCTION_TIMING=1`, row padding gives `(2*p+23)*r` clocks,
matching T425 table 11.21. MOVE2DINIT takes six native clocks and eight T425
accurate clocks. Prefixes, instruction fetch, contention and interrupt service
add time outside these basic execution counts.

| Width | Rows | Previous byte path | Native word path | Accurate word path | T425 table 11.21 |
| --- | --- | --- | --- | --- | --- |
| 64 bytes | 1 | 327 clocks | 42 clocks | 55 clocks | 55 clocks |
| 64 bytes | 4 | 1287 clocks | 141 clocks | 220 clocks | 220 clocks |

`SELF_TICK=1` keeps virtual per-byte timer quanta and the byte path. The timing
claim covers complete aligned internal rows; partial, unaligned and external
rows have no new fixed timing guarantee. [Inmos (1988)](reference.md#inmos-acwg) leaves overlap undefined. Aligned
overlap retains the repository's forward-copy convention; the pre-existing
unaligned overlap behaviour remains unchanged.

## Standalone external pin timing foundation

`mem_t425bus` implements normal T425 external read and write cycles with direct
constants for T1–T6, early or late writes, S0–S4 and four byte output enables.
Its defaults match the MemAD31 row of datasheet table 5.9: six 4Tm states,
S1=31, S2=30, S3=30, S4=18 and late writes. Reads release every lane at T3
and capture data at the end of T5. Writes drive enabled lanes from T3 through
T6. An odd total adds E to the T6 hold.

The controller clock runs at twice the processor frequency, with one positive
edge per Tm. Synchronous active-high reset establishes its alternating phase;
the first controller edge after reset release must correspond to a processor
rising edge. Board clock and reset logic must preserve that relationship.
`mem_t425_bridge` carries one request and response between those domains using
synchronised tokens and held bundled payloads. Both clocks must run during
common reset for at least two edges in each domain. Independent domain reset
is unsupported; reset aborts pending work.

The controller requires a sampled low request after completion before rearming.
The bridge supplies that gap and exposes a full processor cycle of ready. Its
processor input also requires a sampled low before another request. Integration
fixtures exercise this contract through the public native ports. The fastest
six-Tm pin cycle lasts three processor clocks; measured capture-to-consume
latency through the bridge is nine clocks in the tested 2× configurations,
including six clocks of bridge overhead. This is not a processor-visible
three-clock access claim. Bundled payload paths still need board timing
constraints and physical clock-domain review.

Existing `t425_top` and `t425_hw` wrappers still reject `MEMORY_T425=0`. The explicit
`t425_memory_top` attaches configuration and the initial refresh/quiet block
through native ports. External DMA ownership is implemented. Periodic refresh is supported by the standalone
controller when supplied with reference ticks. S1=0 is inactive;
S2–S4=0 follow table 5.3 note 7 and figure 5.19: low in T1–T5, high for
the first actual T6 Tm, then low through remaining T6/E. This corrects the
contradictory §5.2 prose. Idle/reset high is a portable ownership convention. See the
[HDL user guide](hdl-user-guide.md) for integration requirements.


### External wait sampling

`mem_t425bus.mem_wait_i` extends the attached memory cycle without changing
the CPU's native bus handshake. The controller uses the last processor-falling
sample strictly before nominal end-T4 to decide initial wait insertion. A high
sample inserts at least one W period, even if the pin is low at nominal end-T4.
During waiting, each falling sample controls whether the next processor rising
edge starts T5; a high sample during EW continues the wait. Without an inserted
wait, T5 may start on either processor edge. This digital interpretation follows
section 5.4 and reproduces all three timelines in datasheet figure 5.9.

The nominal position pauses in T4 while actual strobe age advances and saturates.
S1 therefore expires after its configured duration, while S0, read/write strobes
and delayed S2–S4 follow the extended end of T5. Reads capture at that final T5
edge. T6/E completion uses actual processor phase, including inserted waits.
No finite counter limits wait length. The native response is delivered once
through the existing bridge after the pin cycle completes.

### Periodic external refresh

`clockin_tick_i` is a controller-domain clock enable: one sampled pulse per
5 MHz ClockIn period. The board clock wrapper supplies it alongside the
existing 2× processor clock; the controller generates no clocks. For a 20 MHz
processor, each reference period contains eight Tm edges; at 22.5 MHz it
contains nine. Other declared ratios need an exact rational tick schedule.

The selected preset or custom fields enable refresh at 18, 36, 54 or 72
reference periods. Presets 8 and 9 disable it. A periodic deadline sets one
coalescing due flag. `refresh_pending_o` becomes high at the next processor
rising boundary and stays high until refresh T1. A captured normal access
finishes first; pending refresh then takes idle external-bus ownership.
Incoming normal requests must retain their payload until their own completion.
Refresh emits neither native ready nor a new native read-data value.

The refresh prefix occupies two R intervals. The first releases pads and keeps
strobes inactive; the second drives the refresh address and takes
`not_mem_rf_o` low. MemAD2–11 carry the row, MemAD12–30 are high, MemAD31 is
low, D1 is low and D0 high. Address output enables release after T2. Read and
write-byte strobes stay high; S0–S4 and MemWait/EW follow the normal timing
rules. The refresh strobe remains low through T6/E, giving a no-wait pulse of
Tmx+Tm. Zero S2–S4 are inactive during R by the portable ownership convention.

The reference counter starts at zero and reloads at each deadline independently
of bus service. Multiple missed deadlines coalesce into one pending refresh.
The ten-bit row counter starts at zero, wraps at 1024 and increments on refresh
completion. A deadline coinciding with refresh T1 is consumed by that cycle.
These seed, reload, rollover and coalescing choices are documented model
conventions; the datasheet does not establish those internal details.
Synchronous reset cancels pending work and restores both counter seeds.

The controller has no CPU or internal-RAM stall control. Only an external
request waits for refresh ownership. The standalone bus does not automatically
start the initial eight refresh/dummy cycles. Its attached owner supplies that
burst, configuration sequencing and Analyse retention. External DMA ownership
is implemented; physical board validation remains separate work.

## Attached memory configuration and boot

`t425_memory_top` connects `t425_top(MEMORY_NATIVE)` to `t425_memory` and its
programmable pin controller. The existing native transaction contract is
unchanged. Configuration, initial refresh and periodic refresh own the external
pins; internal RAM and reserved-register interfaces bypass this ownership.
The controller accepts runtime timing fields from its configuration owner at an
idle boundary. There is no CPU software configuration register interface.

Pin-source startup counts 144 ClockIn events, then an internal window of
64 leading events, 64 scan events and 16 trailing events. All 32 multiplexed
pins begin high and fall successively at two-event intervals. MemConfig follows
the board's connection to those driven pins. The model samples it one Tm edge
after each transition; it does not sample a separate resistor vector.
The controller then reads all 36 configuration addresses with default 24Tm
timing, even when a preset was selected. MemConfig is captured at the actual
end of T5, inverted to recover the ROM bit, and assembled least-significant bit
first. A valid preset or default strap result wins over the external stream.
The complete selected fields are applied atomically before normal traffic.
These counts and precedence follow [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425),
sections 3.7 and 5.7, printed pages 9 and 32–38.

After the declared post-configuration delay, one manual request owns eight
consecutive refresh cycles. Each includes R,R and the selected T1–T6/E timing;
refresh-disabled configurations use eight equally timed quiet cycles and ignore
MemWait. No periodic or native transfer can interleave. The final request-low
rearm precedes memory readiness. The source does not quantify the
configuration-dependent post-delay: `POST_CONFIG_CLOCKIN_PERIODS=0` is an
explicit model default, not authentic elapsed reset timing.

Power reset initialises retained configuration and its valid flag. Ordinary
reset aborts transactions but keeps the last complete selected fields. Analyse
reset reuses valid fields and skips both scans and the initial eight cycles;
without prior valid fields it reports a fault and leaves execution held.
A normal reset interrupted during scanning preserves the previous retained
configuration. This follows section 3.8, printed page 9; power initialisation
and invalid-retention diagnostics are explicit board/model contracts.

The raw reset reaches the core and link engine together. A separate
`memory_init_hold_i` inhibits initial CPU fetch and prefetch in both boot modes.
Early link receive and internal count-load remain available; link workspace
adoption can finish while CPU execution is held. External bootstrap writes
retain their native request until startup permits completion. `boot_done_o`
reports link count-load; `memory_ready_o` reports memory startup. They are
separate conditions. Soft START re-arms link boot without repeating the physical
memory configuration sequence.

### Analyse ROM startup and process slices

A valid Analyse reset can leave the core waiting at ROM entry after memory
configuration is ready. The reset descriptor already contains the ROM workspace,
but the bootstrap process has not begun executing while Analyse remains high.
The slice-accounting predicate excludes `analyse_rom_wait`, alongside the
existing boot and halted-state exclusions. Global timer clocks still advance
from external ticks independently of that process-accounting gate.

Previously a long Analyse ROM wait accumulated two slice periods and sent the
first entry jump through the scheduler, with an extra write to the bootstrap
workspace's saved instruction pointer. Bootstrap still reached its target in
the observed case, but the startup delay incorrectly consumed the process's
slice. The exclusion removes that write and scheduler trip without changing
normal execution, timer rates or native memory timing.

Datasheet §3.8 explicitly delays ROM bootstrap until Analyse falls. Treating
that interval as non-executing process time follows the existing idle/boot
slice contract; it is not a claim about a recovered silicon counter seed.

### External DMA ownership

External DMA now owns the physical address/data pins through `dma_req_i` and
`dma_granted_o`. It is separate from the existing CPU/link-engine memory
transfers. The controller finishes an accepted cycle and outstanding refresh
before granting the external requester. During grant, byte output enables are
zero and Rd, WrB, S0–S4 and Rf remain inactive. RefreshPending stays driven:
refresh due during grant waits for release and never forces revocation.

The controller samples the request on its local processor falling boundary,
modelling the aperture immediately before that edge. An idle HIGH sample
grants at +4Tm. The source specifies idle address release at +3Tm; this
attachment already releases idle pads and does not reflect internal addresses. A LOW sample removes grant at +2Tm;
external activity can resume at +3Tm. The four-Tm advance guarantee is measured
before end of T6, even when an E interval follows. Later samples and recovery
reassertion use the documented model policy rather than an exact silicon
latency claim. These requirements follow [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425),
§§5.5–5.6, printed pages 26 and 29–31.

The attachment keeps DMA disabled during configuration and the eight-cycle
initialisation burst. It then holds startup memory readiness while a sampled
request or grant is pending, so held-reset DMA precedes bootstrap. Once normal
Run ownership starts, runtime DMA does not lower memory readiness: internal
CPU/link work continues and only external transactions wait.

## Debugger context exchange and timing

`break` exchanges the current workspace and next-byte instruction pointer
with MemStart words zero/one at high priority, or two/three at low priority.
It preserves A, B, C and the running priority. Enabled `j 0` performs the
same exchange; `break` remains active when J0 breaking is disabled.
[Inmos (1989)](reference.md#inmos-debug), section 5, defines these effects.

For internal breakpoint banks, accurate mode uses the existing direct RAM
write port for the two exchange writes. The reads retain their ready
handshakes. From acceptance of the final opcode byte to acceptance of the
next target byte, `break` occupies 9 clocks at high priority and 11 at low
priority; enabled `j 0` occupies 11 and 13 respectively. These counts include
internal target refill and exclude separately accepted prefixes. They apply to
clean internal instruction/target fetches without interfering traffic or
memory waits; external fetch timing is outside this qualification.
They implement [Inmos (1989)](reference.md#inmos-debug), section 4, and
[SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425), table 11.20.
With accurate instruction timing disabled, exchange writes retain their routed
sequence. Timer-source selection remains independent.

In accurate mode, `testj0break` takes 2 execution clocks and each timer-enable
instruction takes 6. Timer enable becomes visible when its instruction
commits. Clear/set J0 and timer-disable instructions retain one execution
clock. Sequential instruction refill and prefixes are separate from these
execution counts.

## Debug halt and independent link service

Analyse halts at the next descheduling point, including a blocking `in`.
Its assertion prevents the link engine from admitting another output data
read. An already issued memory request completes, and an offered output byte
remains stable until ACK. Input transfers continue. HaltOnError leaves both
input and output transfers able to finish. `t425_top` supplies autonomous
engine steps while the CPU is halted; pending completions cannot resume CPU
execution. These contracts follow
[SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425), sections
3.8 and 3.9.

Error halt retains the workspace descriptor and an instruction pointer two
bytes beyond the Error-setting opcode for subsequent Analyse bootstrap A/B.
Prefixed instructions use their final opcode byte as the base. Analyse
snapshots after branches and process changes follow the qualified
[control-flow policy](reference-errata.md#analyse-instruction-pointer-snapshots-after-control-flow).
The golden model's `debug_stopped` distinguishes architectural stop from
scheduler idle: repeated steps can drain transport, but cannot service CPU
timers, schedule a process or emit another instruction. Reset and `start`
clear this stop latch.

Timer-disable instructions gate interrupt delivery independently for high and
low queues; they leave the timer clocks running and retain pending waiters.
Enabling one queue releases its due process without enabling the other queue.
