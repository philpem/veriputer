# Floating-point unit

## Gated T805 FPU execution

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
[numerical contract](../design/t805-fpu-numerics.md) records operand domains,
NaN payload/sign conventions, signed zeros and observed compatibility policies.
All 432 FP-related TVS1 T805G cases pass in full with byte-exact, unmasked
comparison in the historical qualification described in [Verification](../verification.md).
Numerical and concurrency qualification remain separate from
instruction-cycle timing and physical T805 compatibility.

FP_Error is separate from CPU Error. `fptesterr` pushes its inverse and clears
it; `fpchkerror` propagates it to sticky CPU Error without clearing FP_Error.
Numerical operations combine new causes with the old FP flag. Underflow and
inexact alone do not set it. Rounding selectors persist across integer work;
the next FP operation restores nearest. Raw movement preserves NaN payloads
and FP_Error ([Inmos (1988)](../reference.md#inmos-acwg), chapter 7 and appendix G).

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
before changing FP ownership. Preemption of a running low-priority process
copies values, tags,
rounding, FP_Error, hidden no-round bits and sequence continuation state into
an internal auxiliary bank. High-to-high dispatch leaves that saved low bank
intact; actual low resumption restores it. Ordinary process switches do not
save a per-process FP stack, and FP_Error can carry to the next process
(Inmos, 1988, sections 7.10 and 9.5.2). This implementation preserves the
required state but does not claim the T805's exact interrupt-cycle profile.

A blocked low-priority process is not an interrupted owner. If a high-priority
process starts while the CPU is idle, no low FP auxiliary context is created.
Software must spill live FP values before a potentially blocking operation
and reload or initialise FP state when it resumes
([SGS-Thomson Microelectronics, 1996b](../reference.md#inmos-t805), section 3,
printed page 7). The OUT/Event regression in
`tests/test_observation_equivalence.py` exercises this valid spill/reload
pattern as well as true preemption of a computing process.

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
See [Verification](../verification/fpu.md#t805-fpu-numerical-execution-and-overlap) for
focused checks and qualification against the full corpus, and the
[FP numerical contract](../design/t805-fpu-numerics.md) for arithmetic scope and limits.

### FPU range and sticky helpers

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

### FPU arithmetic selection and rounding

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

### Converter right-shift parts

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
caller retains an explicit `pack_shift > 0` guard; nonpositive packing shifts
keep the existing left-shift path.

Unknown arguments and nonpositive private calls use the original extraction
expression in simulation, excluded from hardware by both `SYNTHESIS` and
synthesis translation guards. Nonpositive calls have no hardware-equivalence
claim. Function-local defaults keep temporary values defined on every path;
they add no clocked state. Conversion formats, rounding and range/error
policies remain unchanged. The standalone combinational interface is retained;
the processor's registered boundary is described below.

The source-specific qualification history for these implementations is recorded
in [verification](../verification/fpga-history.md#historical-selector-and-fpu-qualification).
Fresh acceptance of their combined integration with the later PR32 core passed
full regression, synthesis and all five TVS profiles. See the
[findings and decisions](../decisions.md#fpga-implementation).
The timing changes below have separate source-specific functional and physical
measurements.

### FPU timing implementation

The implementation exposes `FPU_USE_DSP` through the processor, hardware,
memory and simulation wrappers. Its default, `1`, selects four registered
16-bit portable inferred multiplier tiles. Set it to `0` to implement the same
tiles using explicit logic without DSP blocks. The inferred branch uses `*` with Xilinx and Altera synthesis
attributes; it instantiates no vendor primitive. The explicit logic branch
contains no multiplication operator. Both settings use the same sequencing and
instruction-cycle counts. This resource choice is independent of the
integer multiplier's `MUL_ALGORITHM`.

The tiled engine processes two operand rows for ordinary binary32 and four
for binary64 or hidden extended operands. Each row has a product edge and an
accumulation edge. Most-significant rows are accumulated first, using fixed
16-bit shifts. Operand capture and reset cancellation follow the existing
job interface. Arithmetic also uses bulk normalisation and packing, and
division skips the known-zero quotient prefix before processing several
restoring steps per clock. Each step uses the borrow from its subtraction to
select the quotient bit and the new remainder. For an arithmetic result
normalised by a right shift, the position of its lowest set bit determines
the sticky bit. That comparison runs alongside the shift.

The processor shares one registered converter between memory-sourced integer
loads and FP-register conversion. Integer loads use a dedicated word input.
Floating-point preparation selects the visible register or its hidden
extended value directly from the source precision and extension tags.
Preparation captures the significand,
exponent, sign, destination precision, rounding mode and direct-result/error
metadata at dispatch. The following combinational stage normalises, quantises,
rounds and packs from that captured job. The existing outstanding-job interlock
protects ownership; reset and START invalidate its ready flag. Captured
datapath registers do not need reset.

ABS and NOROUND use small direct paths and retain two-cycle completion.
General register conversions complete in three cycles; memory-fed integer
loads take five cycles in the internal-RAM timing fixture. Integer stores keep
a constant-operation combinational extraction path because their data is
written during CPU execution. The standalone `t805_fp_convert` numerical
interface remains combinational. Its internal `PIPELINED` elaboration setting
is not exposed as a processor option.

Ordinary integral rounding operates directly on the IEEE encoding; hidden
extended operands retain the full-significand path. The arithmetic packer and
converter encode the highest set bit of each four-bit group in parallel and
select the winning group at each level. Four-state simulation retains the
original search behaviour for each width. Bounded signed exponent intermediates
and cancellation of redundant exponent arithmetic also shorten converter packing.

The DSP-default implementation passes the complete source-bound TVS1 and TVS2
matrix, including all numerical FP cases. Both resource modes also pass the
independent numerical and instruction-timing fixtures. This establishes the
recorded functional scope; the current arithmetic and square-root/remainder
sequence implementation still has outstanding INMOS cycle-budget gaps.
See [timing implementation and qualification](../verification/fpu.md#timing-implementation-and-qualification)
for the measured resources, functional coverage and remaining regression blocker.

#### Division and square-root storage

Restoring division captures the low bit of the dividend significand and
supplies zeros after consuming that bit. The quotient register holds the
56 digits of the longest sequence. The quotient-generation phase of
remainder operations uses the same divider. When it needs a fallback
divide, the engine initialises that divide on the edge that saves the
packed remainder. It then completes the quotient on a dedicated edge.
This edge rounds the packed divide result to an integer or publishes
signed zero after a direct Pack exit. Moving the setup clock to
completion preserves the engine's result and completion cycles.

Square root consumes a 54-bit radicand prefix two bits at a time and
supplies zero pairs after the prefix. For a partial root `q`, its remainder
is at most `2*q`. The synthesized datapath therefore stores a 57-bit
remainder and uses a 59-bit trial after bringing in the next pair. Four-state
simulation retains the 114-bit remainder and trial so an unknown operand
can still affect the sticky bit used for rounding.

#### Configuration scope

There is one FPU resource switch, independent of integer arithmetic, and no
conversion pipeline or sharing selector. Use the DSP default on Xilinx and
Altera; select `FPU_USE_DSP=0` when DSP blocks must be reserved for other logic.
Tile width, row order and converter stage boundaries are internal design choices.

The experimental three-way `FPU_MUL_ALGORITHM` selector and its serial
multiplier have been removed. The serial path required 59 engine cycles for
the normal multiplication fixture, exceeding the reference multiplication budgets.
There is no compatibility alias for this uncommitted experimental interface.
Both retained modes use the tiled engine, including its operand ownership and
reset-cancellation contract. Current physical qualification is recorded in the
[timing implementation and qualification](../verification/fpu.md#timing-implementation-and-qualification).
