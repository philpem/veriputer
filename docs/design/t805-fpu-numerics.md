# T805 FPU numerical and concurrency contract

This contract defines numerical operations for the gated T805 FPU, including
the reference limits that matter when connecting an arithmetic engine to the
CPU. Exact scalar calculations, standalone RTL engines and architectural
integration have separate verification scopes. The standalone checks cited
here do not establish complete CPU/FPU overlap, interrupt handling or external
whole-core numerical qualification. Numerical execution, CPU overlap and
auxiliary interrupt-state preservation are integrated. All 432 FP-related
TVS1 T805G cases pass in full, and synthesis passes; the full repository regression passes 744 tests without skips. The
[verification record](../verification.md#t805-fpu-numerical-execution-and-overlap)
separates the focused original checks from those final qualification scopes.

The primary sources are [Inmos (1988)](../reference.md#inmos-acwg), chapter 7,
sections 9.2, 9.5.2 and 10.6, and appendix G, read with the published errata
sheet linked from that bibliography entry; and
[SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805),
sections 3 and 12.6–12.9. Page numbers below are printed page numbers.
The [state contract](t805-fpu-state.md) covers raw register representation and
memory movement. [Reference corrections](../reference-errata.md) distinguish
published errata, source inconsistencies and observed compatibility policies.

## Exact values, rounding and errors

Each value carries a binary32 or binary64 tag. Finite calculations use exact
integer significands and powers of two, or exact rational intermediates, before
rounding to the selected format. Host floating-point arithmetic does not supply
the expected answers. Binary operations require matching operand tags; mixed
precision violates the reference precondition. Registers retain raw NaN bits
and both zero signs. No-round conversion also requires retained internal
significand bits beyond its visible single-length encoding, as described below
(Inmos, 1988, sections 7.2 and 7.5.1, pp.50–53; appendix G.1, p.149).

The four modes are nearest with ties to even, towards zero, towards positive
infinity and towards negative infinity. A rounding selector applies until the
next FPU operation; that operation restores nearest. Integer instructions do
not consume it. Set a directed mode immediately before the operation that
needs it. For square root, select the mode before the final sequence operation
(Inmos, 1988, sections 7.5.2 and 7.5.4, pp.53,55).

Subnormals are supported. An inexact result or underflow alone does not set
FP_Error. Invalid operations, division by zero, overflow, and nonfinite inputs
to numerical operations do set it. Each engine reports a new cause; the
architectural instruction combines it with the previous sticky flag. Raw
movement and classification have their own unchanged-error rules. CPU Error
changes only when `fpchkerror` propagates FP_Error or an integer instruction
affects CPU Error (Inmos, 1988, sections 7.8.2–7.8.3, pp.59–61;
SGS-Thomson Microelectronics, 1996b, section 12.6, p.62).

On overflow, nearest selects signed infinity; a directed mode selects signed
infinity when rounding away from the finite range, otherwise the largest
finite value with that sign. Exact cancellation produces negative zero only
towards negative infinity, except that equal-sign zero operands retain their
common effective sign. Multiplication and division use the exclusive-or of
operand signs, including zero results. Integral rounding preserves the source
sign when its result is zero.

`tools/fp_ieee.py` supplies integer encoding primitives. `tests/test_fp_ieee.py`
checks them with an independent search over adjacent finite encodings and exact
fractions. `tools/fp_ops.py` implements scalar operation policies.
`tests/test_fp_ops.py` checks explicit arithmetic, tie, sign, range and special
cases. These checks establish model calculations rather than processor timing.

## Arithmetic and special encodings

`fpadd`, `fpsub`, `fpmul` and `fpdiv` compute `FB op FA`, place the result in
FA and promote old FC into FB. The remaining tail is undefined. Combined
load/add and load/multiply operations update FA from a matching memory operand
while preserving FB; their undefined FC tail follows the repository's retained
old-FB convention, as observed in the supplied T805G cases. This undefined-tail
policy differs from retaining old FC and is not an architectural value
guarantee. Scaling instructions multiply FA by powers of two and round
in its existing format (Inmos, 1988, sections 7.5.1, 7.5.6 and 7.5.8,
pp.53,57; appendix G, pp.153,155–157).

The guide specifies propagation of the larger fraction when both arithmetic
operands are NaNs. The model preserves signalling payload bits rather than
applying a host quieting convention. Observed T805G conventions refine payload
ties and signs: equal fractions select FB; multiplication and division use the
exclusive-or of input signs; subtraction reverses the selected FA NaN's sign.
Addition and remainder retain the selected NaN's sign. These sign and tie
details are compatibility policies informed by external observations, rather
than general IEEE requirements (Inmos, 1988, section 7.8.2, p.60).

Invalid-result payloads are positive NaNs. The table gives the fraction bit
position relative to the fraction width `f`, where `f` is 23 or 52. The
exponent is all ones and all other fraction bits are zero. These encodings
record observed T805G conventions; the guide permits distinct NaNs to identify
the operation but does not prescribe every bit pattern.

| Cause | Set fraction bit |
|---|---|
| Opposite effective infinities in addition/subtraction | `f − 4` |
| Zero multiplied by infinity | `f − 3` |
| Infinity divided by infinity | `f − 2` |
| Zero divided by zero | `f − 1` |
| Square root of a negative nonzero value | `f − 5` |
| REAL64 NaN narrowed to REAL32 | `f − 6` |
| Infinite remainder dividend | `f − 9` |
| Zero remainder divisor | `f − 10` |

NaN propagation takes precedence over the invalid arithmetic cases. For
remainder, an infinite dividend takes precedence over a zero divisor. Finite
nonzero division by zero returns signed infinity and sets FP_Error. A finite
value divided by infinity returns signed zero and sets FP_Error because the
input is nonfinite. Square root preserves negative zero and propagates a NaN;
negative infinity follows the negative-root invalid case.

`tests/test_fp_special.py` checks original invalid-result and NaN-selection
fixtures against `rtl/t805/fpu/t805_fp_special.v`, then checks a cross-product
against the scalar model. `tests/test_fp_arith.py` checks the standalone finite
engine `rtl/t805/fpu/t805_fp_arith.v` with exact expectations, cancellation,
subnormals, directed rounding and operation completion. Model agreement is an
additional consistency check where both use the same scalar policy.

## Comparisons and classification

`fpgt` and `fpeq` implement ordinary magnitude comparison. NaNs and infinities
participate as signed encodings with the maximum exponent. Consequently, an
identical NaN encoding compares equal, and a NaN may compare greater than a
finite value. Positive and negative zero compare equal. Greater-than orders
the magnitude fields normally for positive inputs and reverses them for
negative inputs. Both operations require matching precision, consume FA and
FB, promote FC into FA, push a Boolean onto the integer stack, and set
FP_Error if either operand is nonfinite (Inmos, 1988, section 7.6.1, p.58;
appendix G, p.158).

| Instruction | Code | Boolean result | FP registers | FP_Error |
|---|---|---|---|---|
| `fpgt` | `94` | `FB > FA` by ordinary magnitude | Pop two | Set for either nonfinite input |
| `fpeq` | `95` | Equal raw encodings, or both zero magnitudes | Pop two | Set for either nonfinite input |
| `fpordered` | `92` | Neither FA nor FB is NaN | Preserve | Preserve |
| `fpnan` | `91` | FA has an all-ones exponent and nonzero fraction | Preserve | Preserve |
| `fpnotfinite` | `93` | FA has an all-ones exponent | Preserve | Preserve |

Each pushes `(result, old A, old B)` onto the integer stack and resets rounding
to nearest. `fpordered` permits different tags, considers infinities ordered,
and rejects either signalling or quiet NaNs without changing them. The unary
predicates inspect FA only. IEEE unordered comparison requires the documented
compositions `fpordered; fpgt; and` or `fpordered; fpeq; and`
(Inmos, 1988, sections 7.6.2–7.7, p.58; appendix G, p.158).

`tests/test_fp_predicates.py` contains explicit model and whole-core RTL fixtures
for both precisions, signed zeros, NaN payload ordering, mixed-tag
classification, flags and stack effects. A separate read-only scan matched
each binary predicate's 16,384 T805G TVS1 pairs per precision and each unary
predicate's 128 inputs per precision, including Boolean and FP_Error results.
That scan corroborates the predicate policy; it does not qualify other
numerical families or concurrency.

## Integer conversion and storage

`fpi32tor32` reads a signed INT32 from memory and rounds to binary32.
`fpi32tor64` reads a signed INT32 and converts exactly to binary64.
`fpb32tor64` interprets the memory word as unsigned and converts exactly.
Each consumes the integer address and pushes its result onto the FP stack
(Inmos, 1988, section 7.9.3, pp.63–64; appendix G, p.160).

`fpint` rounds FA to an integral value in its existing floating-point format.
`fprtoi32` performs that rounding and then checks the signed INT32 range; it
does not return a CPU integer. Its appendix entry assumes a single-length
input, while section 7.9.2 describes the combined rounding/check operation.
The repository accepts either precision as an explicitly observed T805G
extension. `fpuchki32` and `fpuchki64` preserve FA and test the respective
signed range. Their architectural precondition is an already integral value.
Behaviour for nonintegral range-check operands is a compatibility policy,
rather than an additional architectural guarantee: for an N-bit signed target,
accept the exact value when `−2**(N−1) <= x < 2**(N−1)`, without first rounding
or truncating it. This half-open interval agrees with the specified signed
range for integral operands. For fractional operands it also accepts values
between MaxINT and the positive power-of-two boundary. In the supplied
T805G CHKI32 double reference, packet 80 contains `0x41DFFFFFFFFFFFFF`, just
below `2**31`, and leaves FP_Error clear. A read-only comparison after adopting
this policy matched all 2,560 CHKI scalar records across both target widths,
both input precisions and five selector variants. This scalar comparison does
has a separate scope from the full 432-case RTL acceptance; see the
[range-check interpretation](../reference-errata.md#nonintegral-floating-integer-range-checks).

For nonfinite inputs, the adopted policy preserves bits and sets FP_Error for
integral rounding, rounding/check and range checking. The appendix `fpint`
entry omits an explicit error update, while the T805 error table lists the
instruction. The [reference interpretation](../reference-errata.md#nonfinite-floating-integer-rounding)
records that source limit and the observation-based policy.

`fpstnli32` stores the unbounded integer's low 32 bits and pops both the address
and FP operand. Shepherd's published correction removes the appendix's INT32
range precondition. The book uses `TRUNC`; its formal interpretation remains
unresolved here. The supplied T805G references instead discriminate an
observed finite floor policy, independently of the selected rounding mode:
the smallest negative subnormal stores `0xFFFFFFFF`, while rounding towards
zero would store zero. A read-only scan matched all 128 inputs in both
precisions and all five selector variants, totalling 1,280 memory-result
observations. Nonfinite input stores zero without introducing FP_Error.
These compatibility policies are recorded separately from the published
[range-precondition correction](../reference-errata.md#integer-fp-store-range-precondition)
and the [unresolved TRUNC interpretation](../reference-errata.md#fractional-integer-fp-stores).
Software following the documented conversion sequences rounds first.

`tests/test_fp_convert.py` checks the standalone conversion engine against exact
fractions and the separately checked encoder. Its original fixtures include
integer limits, nonfinite preservation, low-word extraction and signed zero.
`tests/test_fp_execution.py` checks scalar architectural stack effects.

## Format conversion and no-round conversion

Single-to-double conversion is exact, including subnormal normalisation.
A NaN preserves its sign and pads its 23 fraction bits with 29 trailing zeros.
Double-to-single conversion rounds finite inputs and maps every NaN to the
positive NaN `0x7F820000`. Infinity retains its sign. Either nonfinite input
sets FP_Error; finite narrowing sets it on overflow. Conversion updates FA's
precision tag (Inmos, 1988, section 7.9.1, p.62; appendix G, p.159).

`fpunoround` changes REAL64 to a single-length tag without rounding the
internal significand. Its stored REAL32 encoding takes the top 23 fraction
bits and changes the exponent bias. Its documented useful domain is normal
values and zeros in the INT64 conversion sequences. The appendix's footer
incorrectly names DB as the destination; the
[corrected reading](../reference-errata.md#no-round-conversion-destination-label)
is SN (Inmos, 1988, section 7.9.3, pp.63–64; appendix G, p.160).

Outside that domain, the adopted raw policy preserves the sign and top
fraction bits, keeps exponent zero at zero, and wraps the rebased nonzero
exponent to eight bits. Signed zeros are preserved. No new FP_Error is raised.
Thus numeric REAL64 infinity maps to numeric REAL32 1.0 with the same sign;
the smallest REAL64 subnormal maps to zero, while the largest maps to
`0x007FFFFF`. All 128 inputs in each of the five supplied T805G `fpunoround`
selector variants matched this rule in a read-only scan, totalling 640
observations. `tests/test_fp_convert.py` records original discriminating
fixtures without copying external vector bytes.

The stored encoding alone is insufficient for a subsequent arithmetic
operation. The INT64-to-REAL32 construction needs the original 53-bit
significand, including 29 fraction bits beyond REAL32's visible fraction,
until the following arithmetic rounds once to single precision. Discarding
those bits at `fpunoround` introduces an extra rounding boundary. The model
represents them with an optional binary64 shadow attached to the single tag;
the version 1 observer continues to report only stored-format bits and tags.
This shadow is a semantic representation, not a claimed physical register
layout. Its current domain is finite normal inputs whose rebased exponent is
also normal. `tests/test_fp_ops.py`,
`test_noround_keeps_extra_significand_until_next_arithmetic`, distinguishes
retained precision from early truncation and checks removal of the shadow
after rounded arithmetic. Raw store observations establish the visible
encoding policy; they cannot establish internal precision on their own.

Stack movement and auxiliary-context copies preserve the shadow. Absolute
value clears both visible and shadow signs; range checks preserve the value.
Arithmetic, scaling, square root and integral rounding consume the exact
shadow then produce a rounded value without it. Widening also consumes that
exact value. A single-length store writes visible bits and pops its operand.
The model's comparisons and classification inspect visible bits; using such
operations on a no-round intermediate falls outside the documented compiler
conversion sequences and has no broader retained-precision guarantee here.

## Square root and remainder sequences

The prescribed single-length square root sequence has a first operation,
two steps and a last operation; double length requires five steps. The last
operation consumes the chosen rounding mode. Intermediate register values
are defined partial results whose representation is deliberately unspecified.
Other instruction sequences using these components have undefined behaviour
(Inmos, 1988, section 7.5.4, pp.54–55; appendix G, pp.153–154).

The model records the input at the first operation, counts the prescribed
steps, and computes the final answer using the mode selected before the last
operation. It rejects malformed sequences. Its retained interim raw slots
provide a deterministic representation; they do not claim to expose the
silicon's partial-root encoding. `tests/test_fp_execution.py`,
`test_sqrt_sequence_and_malformed_sequences`, checks that sequence policy.

Remainder starts with `fpremfirst`; the integer Boolean determines whether
`fpremstep` must repeat. The completed result is IEEE remainder: subtract the
divisor times the nearest-even integral quotient from the dividend. It is
exact and independent of directed rounding. FA receives the remainder; FB's
quotient is guaranteed only when the operand exponent difference is at most
20 for single or 30 for double precision. FC is undefined. Each component
pushes its control Boolean onto the integer stack (Inmos, 1988, sections
7.5.4–7.5.5, pp.55–56; appendix G, pp.154–155).

The model's one-extra-step completion beyond that quotient domain is a
deterministic sequence policy. Its quotient reconstruction outside the
guaranteed domain, and the positive double undefined-quotient NaN
`0x7FF0020000000000`, are compatibility conventions. Neither expands the
architectural quotient guarantee or claims the silicon's iteration count.
Tests of final answers and prescribed sequences must keep these distinctions.

## CPU/FPU issue and completion

All FP commands decode on the CPU and wait until the FPU is ready before
handoff. Pure FPU commands allow the CPU to continue after handoff. Commands
that return a Boolean or data, affect CPU Error, or store memory make the CPU
wait for the reply. The latter include predicates, remainder control results,
`fptesterr`, `fpchkerror` and FP stores. A following FP command waits for the
previous operation. Independent integer instructions can overlap calculation
(Inmos, 1988, section 10.6, pp.88–89; section 11.4, pp.95–97).

FP memory access belongs to the CPU. Loads transfer the value read at the CPU
address before advancing; stores receive FP data into CPU memory before
advancing. Combined load/arithmetic instructions can continue calculating
after the data transfer. The FPU has no independent memory transaction that
can borrow a later process's address. CPU instruction completion after a pure
command handoff and FPU numerical completion are distinct events.

An integer error test can execute while FP arithmetic remains busy and reads
CPU Error. A later FP error check synchronises before transferring FP_Error.
Completion must update the state associated with the issued operation; an
interrupt cannot redirect its pending result or error into a high process's
new calculation.

## Scheduling, interrupt state and lifecycle limits

Ordinary descheduling does not save FP registers. A newly scheduled process
must establish its operands. FP_Error may carry to the next process, so an
error-checking region must not deschedule. Rounding is reset by the loads
used to establish those operands (Inmos, 1988, section 7.10.1, p.64).

When high priority interrupts low priority, the CPU can save integer state
while the FPU finishes. The processor then synchronises and copies the entire
FP state into internal auxiliary registers before starting the high process.
Low resumption retrieves that state. The saved state includes values, tags,
FP_Error and rounding; sequence continuation fields and no-round retained
significands must survive too.
Ordinary high-to-high dispatch must preserve the saved low context until low
actually resumes. The auxiliary state is inaccessible through the CPU save
area (Inmos, 1988, section 7.10.2, pp.64–65; section 9.5.2, p.80; appendix G.2,
p.150; SGS-Thomson Microelectronics, 1996b, section 3, p.7).

Figure 7.3 is a discriminating example: an interrupt arrives while the CPU
waits to issue a second division. Both divisions finish before FP state is
saved and high code starts. The executing CPU instruction must complete;
accepting the interrupt cannot discard that second division. The references
guarantee low-state restoration but do not explicitly define useful initial
live FP contents for the high process. High code should initialise its own
operands and error state.

Reset does not initialise FP state. Boot software clears FP_Error and selects
nearest by executing `fptesterr`. Analyse halts at the documented scheduling
points and preserves diagnostic state. The examined sources do not define an
exact in-flight FP result or sequence-continuation guarantee after physical
Reset or Analyse. Software START enters bootstrap without reproducing every
physical Reset effect; its description specifies no FP clear. Any stronger
in-flight retention or cancellation policy needs separate qualification
(Inmos, 1988, sections 9.1–9.3, pp.73–77;
[Harriman (1988)](../reference.md#harriman), section 2;
SGS-Thomson Microelectronics, 1996b, section 4.8, p.12).

Concurrency qualification must distinguish issue from completion, exercise
interrupts during both arithmetic and a blocked second issue, and test timer,
link, Event and software-run triggers. It must also interrupt between sequence
steps, run high code that overwrites its own FP state, and verify exact low
restoration. Standalone engine checks alone do not establish these behaviours.
