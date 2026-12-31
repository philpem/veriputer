# Instruction and timing coverage

## Shifter timing selection

Serial `shl`/`shr` execution is the default. Select algorithms explicitly:

```sh
python3 scripts/run_sim.py --top ispy_net --topology line \
  --ispy-external-tick --shift-algorithm serial --crc-algorithm serial --build-only
```

Accelerated builds use separate caches with `_barrel` and `_crc_parallel` suffixes; select them
with `--shift-algorithm barrel` and `--crc-algorithm parallel`. Run the network harness with `--tick-period 20 --clock-mhz 20` for a nominal 20MHz
processor. The selectors are also available for the single-core, timer,
link-boot and two-core processor harnesses. The serial boot integration wrapper
also forwards both selectors and the accurate instruction timing parameter to
its processor.

`tests/test_shift.py` checks both block implementations, intermediate one-bit results, completion
edges, operand latching and reset cancellation. `tests/test_shift_core.py` independently checks
architectural results and `n + 2` execution clocks from final opcode acceptance
through commit, including word alignment, counts above 32, and external ticks
during a long shift.

ISPY's CPU estimate times a shift by 1,000 places. Virtual `SELF_TICK` values cannot
measure its processor-clock latency; use external ticks for that experiment.
ISPY's link-rate column is bytes per second, calculated from a 256-byte
transfer. This rate comes from the target timer, not host wall clock: the
shipped `type32.h` firmware consumes one warmup byte, executes `ldtimer` at byte offset `0xd7`,
receives 256 bytes, and executes `ldtimer` at `0xe5`. It returns their difference as a
two-byte statistic, and `check.c:getstats` computes `256e6 / duration`. Root tests enqueue all 257 bytes in
one host frame; forwarded tests send tag 9 and the parent firmware outputs 257
bytes. `SELF_TICK=1` durations count virtual quanta, so values such as 32 Mbyte/s are not
elapsed-cycle throughput. At a nominal 20MHz, elapsed time is processor cycles
divided by 20 cycles per microsecond. Parallel-interface rates do not establish
physical serial-link throughput. Correct shifter timing alone does not validate
every instruction's latency or the complete CPU calibration interval.

With iterative SHL/SHR and external ticks every 20 processor clocks, all five
ISPY topologies (single, line, ring, ring3 and all) passed their exact maps.
Every node reported `T425a-20`. Root link rates were 4.7MB/s and forwarded rates 2.0
MB/s with zero added byte delay. These observations validate this calibration
workload, rather than every instruction or physical serial link. The tracked ISPY tests check complete maps and process exit codes.

### CRC checks

`tests/test_crc_block.py` checks serial and parallel CRC implementations against an independent
bit-step oracle. `tests/test_crc_core.py` checks 112 algorithm, operand and opcode-alignment cases,
including 35/11-clock serial timing, one-clock parallel timing, architectural
registers, unchanged Error, external ticks and no memory writes. Two further
cases cancel serial operations by reset.

### Native multiplier checks

The initial multiplier stage used these checks; later algorithm stages extend
their coverage.

`tests/test_mul_block.py` checks 21,874 standalone multiplier operations against native integer
arithmetic, including short signed operands, carry, completion edges,
busy-request rejection and reset. `tests/test_mul_core.py` checks 170 instruction cases with
independent Python integer results: LMUL33, native PROD early exit, MUL/FMUL33,
all final-opcode alignments, external ticks, register stability, sticky Error,
HaltOnError transitions and cancellation. These native measurements exclude
prefixes and instruction-fetch waits. The separate instruction-timing tests
verify accurate-mode overhead.

### Aligned MOVE checks

`tests/test_move_words.py` compares full instruction traces against the golden
model in native, accurate and virtual timer modes. For aligned positive
lengths it checks `2*ceil(bytes/4)+2` native clocks and the T425
`2*ceil(bytes/4)+8` accurate count, including one-, two- and three-byte tails,
aligned forward/backward overlap, byte-order write tuples, boundary selection
and fallback. Pin/link wakes before a read and between read/write, three real timer
deadlines, and reset in all four word-copy phases check exact cursor journals,
complete ordered resumed bytes and a single MOVE record. Partial tails after
pin/link interruption check exact byte masks and remaining-count journals.
External-range
fixtures use the existing zero-return stub; they establish unchanged fallback
selection, not arbitrary external-memory wait behaviour. The pre-existing
unaligned +1 overlap disagreement is excluded from this word repair and remains
a reference/golden-model investigation.

## Audited instruction timing mode

Build a processor harness with `--accurate-instruction-timing 1`; its executable uses an `_accurate` cache suffix.
For a nominal 20MHz ISPY network with stock algorithms and elapsed
processor-clock timers:

```sh
python3 scripts/run_sim.py --top ispy_net --topology line \
  --ispy-external-tick --accurate-instruction-timing 1 --build-only
```

`tests/test_instruction_timing.py` checks 792 independent result/timing cases across modes 0 and 1 and all
final-opcode alignments, including positive/negative PROD, FMUL rounding
branches, Error/HaltOnError, external ticks, accelerated algorithm bypass and
reset immediately before commit. [Architecture](../architecture.md) lists the
covered instructions and timing that remains outside this mode.

TVS1 accepts the same explicit mode and records it in the JSON and Markdown
matrix. Builds have separate caches; reuse rejects wrong-mode or mode-less
manifests even when source and executable hashes otherwise match:

```sh
TVS_DIR=/path/to/unpacked/tvs
make tvs1 TVS_DIR="$TVS_DIR" \
  TVS_ARGS="--accurate-instruction-timing 1 --workers 3 --output-dir sim/build/tvs1-accurate"
```

TVS compares silicon-reference outputs, not instruction-cycle measurements. An
accurate-mode TVS pass therefore complements the independent timing tests; it
does not establish timing coverage for the rest of the ISA.

The earlier reference-timing validation passed all 54 full TVS1 cases
(3,179,360 input packets) with accurate instruction timing enabled. It also
passed 374 regression tests and 33 ISPY topology/timer/pacing cases: one
single-node external-timer case, plus line, ring, ring3 and all topologies with
virtual or external timers and byte delays of 0, 14, 28 and 56 clocks. The
recorded results establish functional
compatibility for those cases; timing coverage remains limited to the
instruction table in [Architecture](../architecture.md).

### Priority response checks

`tests/test_scheduler_timing.py` drives a synchronous high-priority Event into an already armed waiter while
a low process executes DIV, MUL, serial SHL32 or aligned MOVE. It checks
architectural results and saved state before timing bounds, and exercises both
instruction-timing modes and low runnable queue sizes 0/1/2. It also restores
zero-valued registers/flags and resets during save. The reference 58-clock
maximum is a comparison for these isolated internal-memory cases; the harness
does not model physical pad synchronisation or establish a bound under
arbitrary transport traffic.

### Timer continuation checks

`tests/test_timer_resume.py` checks long low-priority insertion/deletion walks interrupted by either an
external high timer or a synchronous high Event. The high task executes its own
timer operation, so overwriting live scratch state discriminates a real saved
continuation from a merely delayed walk. The full-top fixture uses ordinary
mem_core responses, checks canonical save slots, successor PCs, exact queue
write ordering, head-deadline rearming and one original low commit. A reset
during suspension checks cancellation. Virtual timer corpus tests continue to
check atomic golden trace equivalence.

### Transport fairness checks

`tests/test_transport_fairness.py` drives actual low-priority link DMA with ordinary RAM and wire handshakes.
It checks high timer/Event progress before both 256-byte transfers drain,
including an in-flight accurate DIV case. It asserts byte order, DMA
address/lane/data, request stability, at most four issued pulses per real-time
burst, full-pass retirement before CPU credit, no CPU/engine memory overlap and
reset during a beat. Virtual-mode runs check that handlers still follow
complete transport drain.

### Scheduler overhead checks

`tests/test_scheduler_overhead.py` checks final-opcode acceptance, architectural commit and first
successor-byte acceptance separately. It covers RUNP/STOPP occupancy, both
timing modes, queue links, save slots, zero/flag restoration, reset after an
activation read, boot hold and reserved-bank routed fallbacks. The event
samples use internal memory and synchronous core requests.

### Control-flow trace checks

`tests/test_control_records.py` compares complete CALL/LEND instruction and ordered byte-write records
against the golden model in native, accurate and virtual modes. It checks all
final-opcode/target alignments, loop count cases, nested calls, nonzero
registers, stack/code aliases, reset in new states, engine arrival and slice
resumption. Timing observations separate commit from accepted successor byte.
The external-memory read-zero stub is not a RAM-backed golden comparison
target; routed behaviour remains covered independently.

### Branch timing checks

`tests/test_branch_timing.py` checks accepted final byte, commit and accepted successor byte separately
across all direct-target and opcode alignments. It compares complete golden
records, repeated prefix-crossing loops and virtual ticks, and checks reset
during padding, Analyse, engine arrival, slice/j0 diversion and Event/timer
diversion of decode.

### Speculative-fetch validation record

The speculative-fetch ownership repair completed its recorded validation. At
revision `a601844`, accurate-mode TVS1 passed all 54 cases and 3,179,360 input
packets. Its ISPY matrix passed 32 of 33 cases: the fully connected
external-timer, zero-delay case stalled at the root probe during the 600-second
run. A diagnostic rerun of the same binary passed. A bounded traced run reached
the second node probe before its cycle cap; its decoding and byte streams were
correct. Preserve the original matrix as failure evidence.

The branch fixture independently exposes stale decode after an invalidated
speculative fetch (an intended LDC 7 became J 0). Fixing that defect does not
by itself establish the cause of the original network stall. The fresh full
accurate-mode TVS1 and 33-case ISPY results use matching repaired sources and
executables. The ISPY matrix includes the single-node external control and four
topologies under both timer policies at delays 0/14/28/56.

| Final evidence | Recorded result |
|----------------|---------------------|
| Frozen revision | `3f1c13d` |
| Smoke, full regression, generic synthesis and strict docs | 165 smoke, 392 regression; synthesis passed; strict docs checked before commit |
| FPGA profiles, RAM geometries and accurate-stock profile | Standard profiles and RAM sizes 0/256/512/1024/2048/4096 pass; accurate-stock profile maps one BRAM at 1024 words |
| Full accurate-mode TVS1 | 54/54 cases, 3,179,360 packets, full byte-exact comparison |
| 33-case ISPY | 33/33 exact maps, both process exit codes zero |

The formerly failing fully connected, external-timer, zero-delay case also
passed two separate runs with the repaired sources. The original failure
was recorded, but its causal instruction trace was not captured. All five topologies required exact complete maps.

Earlier matrices belong to their recorded revisions. Functional acceptance, isolated timing coverage, pre-ABC BRAM
mapping and physical board validation are distinct claims. No result here
establishes whole-ISA timing or serial-link equivalence.

The memory-arbiter harness also holds an old backend ready high while offering
a fresh CPU, engine or simultaneous request. It requires no completion before
the request edge and checks fresh response data afterward. The original arbiter
fails all three cases; grant-qualified responses pass them and the existing
priority/ownership checks. The FPGA gate's flattened detailed loop check
remains enabled; simulation and generic synthesis alone did not detect this
dependency.

The branch fixture also checks engine activity on the speculative completion
edge. It requires the accepted target instruction to match the loaded word for
direct and conditional branches and GCALL, and checks demand refetch after a
discarded sequential marker. A six-edge withheld backend response checks that
the core waits even after an intent marker clears. The original accurate branch
path could interpret stale architectural read data as the target instruction.
This isolated reproduction does not establish the cause of every ISPY stall.

## Scheduler priority/queue validation

The clean scheduler contract separates accepted final opcode, architectural
commit, first successor-byte acceptance and terminal idle entry. `tests/test_scheduler_matrix.py` compares
864 fixtures per mode with the Python golden model: complete trace identity,
ordered writes, queue links, registers, save descriptors and successor PCs
before exact timing. It covers both priorities, empty/singleton/multiple queues
and prefix/fetch alignments. Idle paths have no finite successor deadline.
Synthetic NotProcess cases exercise idle dispatch branches. Do not reuse
synchronous RUNP budgets for asynchronous service or resumable MOVE/IO/timer
contexts.

The independent focused matrix passed all 1,728 fixtures. `tests/test_scheduler_safety.py` checks 29
one-clock Analyse requests, hard and soft reset on an ENDP count-write edge and
an 80-clock stall beyond the timing counter saturation point. `tests/test_scheduler_alias.py` compares 36
ENDP record/code alias cases with golden writes and context, including actual
overlap with a live prefetched successor. That stage passed the required gates:
165 smoke tests, 399 regression tests, synthesis and strict documentation.
Standard FPGA profiles/RAM geometries and the accurate stock profile passed.
The full pass followed correction of the old overhead probe. At the 399-test checkpoint, fresh accurate-mode TVS1 and ISPY
acceptance awaited the continuation repair and final source freeze. The later
[`dca0a83` qualification](qualification.md#frozen-release-qualification) completes that acceptance. Earlier matrices identify their
own revisions and cannot validate later repairs. Recovered-ROM cycle inference
and measured RTL occupancy must remain separate from independent silicon
evidence, which is not available here.

`tests/test_scheduler_resume_timing.py` checks 12 MOVE cases per mode, including aligned/unaligned internal cursors
and external-source fallback. Its 16 genuine timer cases interrupt actual
insertion/deletion walks with high timer/Event service, terminate through
STOPP/ENDP, and keep or redirect the public saved successor. Two reset and two
one-clock Analyse probes cover the continuation pad. They check original
high/low trace identities, ordered writes, saved state, completion and
inclusive checkpoints before timing.

That stage passed the required gates: 165 smoke tests, 401 regression tests,
synthesis, strict docs and additional standard/accurate FPGA checks. The full
TVS1 and 33-case ISPY acceptance used matching RTL from `dca0a83`. TVS1 passed all 54 cases and
3,179,360 packets byte-exact, without masks or sampling. ISPY passed 33/33
exact maps with zero process exits, including all four topologies under both
timer policies and delays 0/14/28/56 plus the single-node control. The public
elapsed-timer CLI reports `T425a-20` and `2.8M bytes/sec`, and rejects inconsistent clock/timer
periods. Two additional fully connected, external-timer, zero-delay runs
passed. The final stage passed its gates: 165 smoke tests, 401 regression
tests, synthesis and strict documentation. Standard FPGA profiles and supported
RAM geometries passed; the accurate stock profile mapped one BRAM.

These historical results describe `dca0a83`; rerun the tracked validation
scripts to establish acceptance for another revision. TVS aggregate case wall time is 1,492.046 seconds
under shared local load, which is not GitHub Actions usage. A CI pilot must
measure actual job minutes. Functional acceptance and recovered-reference
checkpoint timing remain distinct from whole-ISA cycle accuracy and physical
serial-link/board evidence.

## Multiplier algorithm verification

`tests/test_mul_block.py` checks both shift-and-add and radix-4 Booth choices against an independent
integer oracle. Each choice covers 23,746 operations, including unsigned
high-bit operands, short signed operands with nonzero addends, carry, random
inputs, exact completion edges, poisoned busy inputs and reset cancellation.
`tests/test_mul_core.py` checks MUL, PROD, LMUL and FMUL across both algorithms and both instruction
timing modes, byte alignments, external timer ticks, sticky Error, HaltOnError
and reset during execution. For Booth the expected execution cost is identical
with instruction timing on or off: 18 clocks for full products, and the short
group count plus one for PROD. The stock accurate costs remain MUL38, LMUL33
and FMUL35/40.

The Booth configuration passed the full external TVS MUL, PROD, LMUL and FMUL
cases: four cases, 281,600 packets, byte-exact with no sampling or masks.
Standalone Yosys generic synthesis reports 1,552 cells
for shift-and-add and 2,718 for Booth; this is not FPGA LUT utilisation or
measured maximum clock frequency. Use `scripts/check_arithmetic_fpga.py` for a fresh resource comparison.

A fresh fully connected ISPY model with Booth selected and accurate instruction
timing enabled also passed exact full-map discovery with zero exits from both
processes.

The multiplier stage passed the required smoke gate (165 tests), full
regression (414 tests), synthesis and strict documentation. The accelerated
synthesis profile explicitly selects Booth, while the default profile covers
shift-and-add.

## Divider algorithm verification

`tests/test_div_block.py` checks both divider options with 20,513 cases each: valid
quotient/remainder oracles, boundary and random inputs, deterministic
out-of-domain recurrence results, exact 32/16 iteration counts, busy restart
and reset cancellation. `tests/test_div_core_algorithms.py` uses 113 vectors across both algorithms, both
timing settings and all four byte alignments. It checks signed results, LDIV
high-word boundaries, DIV's quotient-parity C tail, zero/overflow errors,
sticky flags, HaltOnError, external timer ticks and reset before retirement.
The two-bit option must take 19 execution clocks with timing either enabled or
disabled, while stock budgets remain unchanged.

The complete external TVS1 `div`, `rem` and `ldiv` cases passed with Booth
multiplication, two-bit division and accurate timing selected: 256,000 packets
compared byte for byte, without sampling or masks. Together with the multiplier
stage, seven affected cases cover 537,600 packets. This is an arithmetic
subset; the full 54-case suite was not rerun for this branch. The suite remains
outside the repository; pass its directory with `TVS_DIR`.

The stage's freshly built fully connected ISPY network also passed with both
faster algorithms and elapsed processor timers: both processors identify as
T425a-20, the complete link map matches, and both process exit codes are zero.
Standalone generic Yosys synthesis reports 989 cells for the one-bit divider
and 1,281 for the two-bit divider. These counts describe generic mapped cells,
not FPGA LUT usage or measured maximum clock frequency. The two cascaded
recurrences increase the combinational path and need target-specific timing
measurement before claiming a wall-clock speedup.

The divider stage passed the required smoke gate (165 tests), full regression
(421 tests), synthesis and strict documentation. The optional synthesis profile
selects Booth multiplication and two-bit division together; the default profile
covers both stock implementations.

## DSP pipeline verification and mapping

The multiplier block test covers all three algorithms. Unsigned 16-bit limb
boundaries and cross-product/addend carries supplement the existing signed
short, high-bit, random and busy-input cases. The DSP option checks
cancellation after operand capture, partial products and reconstruction,
including reset on the completion edge; no cancelled result may escape. Core
tests cover all six algorithm/timing combinations, four byte alignments,
overflow/ErrorHalt, FMUL rounding, external timer ticks and reset/restart at
every DSP phase. All four multiply instructions must take four execution clocks
with the DSP option, including fixed-latency PROD.

The standalone full mapping comparison with Yosys 0.52 gives:

| Family | Multiplier | LUT cells | External flip-flops | DSP blocks |
|---|---|---:|---:|---:|
| Xilinx 7-series | Shift-add | 372 | 233 | 0 |
| Xilinx 7-series | Booth | 458 | 233 | 0 |
| Xilinx 7-series | Inferred DSP | 167 | 163 | 4 |
| Lattice ECP5 | Shift-add | 501 | 233 | 0 |
| Lattice ECP5 | Booth | 728 | 233 | 0 |
| Lattice ECP5 | Inferred DSP | 262 | 355 | 4 |

The Xilinx mapping packs input and multiply registers into all four DSP48E1
blocks (`AREG=BREG=MREG=1`). A flattened `t425_hw` probe through DSP mapping and memory
normalisation retains the same four packed DSPs and passes its connectivity
check. This Yosys ECP5 mapping retains the registers in fabric around its four
MULT18X18D blocks. External flip-flop counts exclude DSP internal registers;
LUT cells are not occupied slices. These isolated results exclude the rest of
the processor and do not establish device fit or routed maximum clock
frequency. A placed-and-routed device build remains needed to compare
achievable clock rates and wall-clock instruction times.

Reproduce the comparison with `python3 scripts/check_arithmetic_fpga.py`. The Markdown/JSON report also includes both
divider algorithms and preserves source/tool fingerprints. Synthesis without
FPGA DSP mapping can implement the portable multiplication expressions in
logic; selector 2 does not guarantee hard multipliers on every backend.

The DSP selector passed the complete external TVS1 MUL, PROD, LMUL and FMUL
cases: 281,600 packets compared byte for byte without sampling or masks. A
fresh fully connected ISPY network with DSP multiplication, two-bit division,
accurate instruction timing and elapsed processor timers produces the complete
expected map and zero exit codes for both processes. These are selected
arithmetic/network checks; the full 54-case TVS1 suite was not rerun for this
stage.

The DSP stage passed the required smoke gate (165 tests), full regression (424
tests), synthesis and strict documentation. The synthesis gate covers the DSP
datapath separately, while core lint and tests cover its integration with both
instruction timing settings.

## Long-shift algorithm verification

`tests/test_longshift_algorithms.py` checks both standalone algorithms and all four selector/timing core
configurations. Its independent arithmetic covers counts 0 through 65, large
unsigned counts, carry/word boundaries, byte alignments, sticky
Error/HaltOnError, elapsed ticks, poisoned busy inputs and cancellation before
retirement. T425 table 11.12 and recovered word-skip ROM paths establish the
stock piecewise costs; the barrel option must commit in one execution clock
even when accurate timing is enabled.

Standalone mapping with Yosys 0.52 reports 150 LUT cells and 72 external
flip-flops for serial long shifts on Xilinx 7-series, versus 675 LUT cells and
no flip-flops for the combinational barrel. On ECP5 the corresponding counts
are 279/72 and 1,541/0. These are isolated mapped resources, not whole device
usage or routed timing. The barrel trades more logic for fewer instruction
clocks.

Long-shift acceptance passed smoke (165 tests), full regression (428 tests),
synthesis and strict documentation. Complete external TVS1 LSHL/LSHR cases
passed for both algorithms: 337,920 byte-exact packets without sampling or
masks. The stage's freshly built accurate-timing barrel ISPY network passed its
full link map and both exit-code checks. ISPY's CPU-speed estimate assumes
stock instruction costs and must not be used as the physical clock for faster
selected algorithms.

## Normaliser algorithm verification

<a id="normalizer-algorithm-verification"></a>



`tests/test_norm.py` checks all leading positions, tails, random double words, serial steps, the
32-bit word-zero shortcut, busy requests and cancellation. `tests/test_norm_core.py` checks all four
selector/timing profiles and byte alignments using an independent arithmetic
and retirement scoreboard. It verifies pending registers, Error/HaltOnError,
elapsed ticks and reset. The stock piecewise timing comes from T425 table
11.12; the CLZ/barrel alternative must commit in one clock with accurate timing
enabled or disabled.

Standalone Yosys 0.52 mapping gives serial/parallel NORM counts of 91/393 LUT
cells and 72/0 external flip-flops on Xilinx 7-series. ECP5 gives 270/1,051 LUT
cells and 72/0 flip-flops. These are mapped block resources; no device fit or
routed maximum-clock claim follows from them.

Both NORM algorithms passed the complete external TVS1 case with accurate
timing selected: 409,600 packets compared byte for byte, without sampling or
masks. The stage's fresh parallel-NORM ISPY network also passed its complete
fully connected map and both process exit-code checks.

NORM acceptance passed smoke (165 tests), full regression (435 tests),
synthesis and strict documentation. The default synthesis profile covers serial
normalisation; the optional profile selects CLZ/barrel.

## Bit-count algorithm verification

`tests/test_bitcnt.py` checks the serial recurrence, balanced parallel count, accumulator wrap,
busy requests and reset cancellation, including a held reset with a zero
operand. `tests/test_bitcnt_core.py` checks both algorithms and timing settings across instruction
alignments, flags, elapsed ticks and reset during every serial bit, followed by
reuse. Nonzero serial execution must take `bit_length(A)+1` clocks; zero and parallel
execution take one.

Standalone Yosys 0.52 mapping gives serial/parallel BITCNT counts of 146/58 LUT
cells and 65/0 external flip-flops on Xilinx 7-series. ECP5 gives 224/116 LUT
cells and 65/0 flip-flops. These mapped block resources do not establish device
fit or routed maximum clock frequency.

The final sweep for the BITCNT stage ran full LSHL, LSHR, NORM and BITCNT cases
with accurate timing enabled in both configurations: stock selectors and barrel
shifts, parallel normalisation/bit count, inferred-DSP multiplication and
two-bit division. All eight runs passed, comparing 798,720 packets byte for
byte without sampling or masks. This is the affected-case sweep, not a rerun of
every TVS1 case.

The stage's fresh external-tick ISPY runs passed line, ring, three-node ring
and fully connected maps in both configurations: eight exact-map checks with
both process exit codes zero. Each uses `SELF_TICK=0`, tick period 20 and link delay
zero. ISPY's instruction-calibrated CPU estimate with fast algorithms is not
the physical clock.

BITCNT acceptance passed smoke (165 tests), focused checks (33 tests), full
regression (444 tests), synthesis and strict documentation. Synthesis covers
serial BITCNT in the default profile and the parallel tree in the optional
profile. Validation runs use at most three runtime harnesses concurrently.

## Four-step divider verification

The divider block and core scoreboards cover all three selector values. The
four-step unit must complete exactly eight iteration clocks after accepting its
start; DIV, REM and LDIV must retire in 11 execution clocks with either
instruction-timing setting. Tests retain independent valid quotient/remainder
oracles and the fixed-width recurrence oracle for raw invalid inputs. They
check flags, signed and high-word boundaries, stack tails, byte alignment,
external ticks, busy restart and reset, including the would-be completion edge.

CLI tests check the `four-bit` selector, separate cache and executable replay
provenance. The synthesis gate covers stock and two-bit core profiles plus a
standalone four-step divider. FPGA mapping compares all three choices; mapped
resources do not establish physical maximum clock frequency or device fit.

Standalone Yosys 0.52 mappings give serial/two-step/four-step divider counts of
201/269/404 LUT cells and 200/198/195 external flip-flops on Xilinx 7-series.
ECP5 gives 136/199/305 LUT cells and the same flip-flop counts. The four-step
implementation adds about 50% LUTs over two-step on Xilinx and 53% on ECP5.
These are standalone block mappings, with no placement or routing.

Four-step DIV, REM and LDIV passed their complete external TVS1 cases with
accurate timing enabled: 256,000 packets compared byte for byte, without
sampling or masks. A fresh fully connected external-tick ISPY build also passed
its exact map and both process exit codes. Block acceptance passed 22,638 cases
per algorithm, including raw invalid arithmetic. The focused 36-test run
confirms 11-clock core retirement with both timing settings.

Four-step acceptance passed smoke (165 tests), focused checks (36 tests), full
regression (447 tests), synthesis and strict documentation. Runtime validation
uses at most three harnesses concurrently; compiler builds use two jobs.
Eight-step remains deferred because its smaller incremental cycle saving comes
with greater area and arithmetic depth.

## MOVE2D filter restoration

The MOVE2D wake regression runs an independent MOVE2DALL in the high-priority
handler. Event and link wakes cover each interrupted filter in both native and
accurate instruction timing modes, checking the resumed destination bytes. The
test runs both algorithm selections with both global timing modes.

## Aligned MOVE2D verification

`tests/test_move2d_word.py` uses an independent mutable-byte oracle and checks the actual user-RAM
contents as well as ordered old/new byte-write tuples. It covers all three copy
variants, every four-lane zero mask, aligned row counts and widths, partial and
unaligned rows, positive/zero/negative strides, aligned overlap, executed-code
aliases, nonpositive dimensions and internal boundary/external-stub fallbacks.
A/B/C, Error, external timer progression and MOVE2DINIT's six/eight-clock
counts are checked alongside the results. Both `MOVE2D_ALGORITHM` selections run with both
global instruction-timing settings. T425 with accurate timing retains the
reference counts; FAST must keep the exact native counts even with global
accurate timing enabled. Eligible T425 accurate copies must take `(2*p+23)*r` clocks;
eligible native copies must meet or beat the T425 budget and the previous
byte-path cost.

Reset tests cancel the read, write and accurate row-overhead phases and rerun
the program with fresh RAM. The filtered-word event/link test in `tests/test_move_wakes.py` checks
interruption, restored filters and complete resumed bytes. Together these eight
focused tests passed at the aligned-MOVE2D stage. A separate 108-case
assessment covers widths 4/16/64, one/four rows, all three filters and
zero/nonzero/mixed source patterns in both timing modes. Its timing and ordered
writes agree with the independent oracle. The aligned-MOVE2D stage passed 460
regression tests, including 939 independent word-copy cases and 24 nested
event/link cases across the four parameter combinations. All 165 smoke tests,
synthesis of both selectors and strict documentation builds also passed at that
stage.

The unaligned ZERO-copy `destination=source+1` fixture also disagrees with the mutable-byte oracle
on parent revision `8e60e57`. [Inmos (1988)](../reference.md#inmos-acwg) defines overlap as undefined, so it is excluded
from this independent defined-behaviour matrix; the existing fallback is
preserved. External fixtures use the top's zero-read stub and do not establish
timing for an arbitrary external-memory interface.

With observation enabled, the internal retirement event and public trace aliases
have the same cycle relationship. Control/branch, Analyse, timer, scheduler-resume, interrupted MOVE
and FP issue/completion tests retain their existing full traces and independent
timing assertions when retirement storage is renamed. Scheduler switches remain
invisible as standalone trace records.
