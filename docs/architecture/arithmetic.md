# Integer arithmetic


## Software floating point support

`ldinf` (#71) pushes the IEEE 754 single-precision positive-infinity bit
pattern (#7F800000), moving the previous `A` to `B` and `B` to `C`. It leaves
the Error flag unchanged and works without an FPU ([Inmos (1988)](../reference.md#inmos-acwg) section 7.11.3;
[Brüstle (n.d.)](../reference.md#inmos-microcode), lines 2063–2067).

`cflerr` (#73) checks the packed single-precision value in `A`. Either sign of
infinity and every NaN set the sticky Error flag; finite values leave it
unchanged. The instruction preserves `A`, `B`, and `C` and uses the normal
HaltOnError behaviour ([Inmos (1988)](../reference.md#inmos-acwg) section 7.11.3; [Brüstle (n.d.)](../reference.md#inmos-microcode), lines 2069–2074).

`unpacksn` (#63) discards the sign, returns the fraction in `A` and biased
exponent in `B`, and puts four times the previous `B` plus an operand class in
`C` (zero 0, finite nonzero 1, infinity 2, NaN 3). A subnormal gets exponent 1;
a finite normal gets the implied leading fraction bit at bit 31. The Error flag
is unchanged. This follows [Brüstle (n.d.)](../reference.md#inmos-microcode), lines 1979–2008, and silicon vectors;
[Inmos (1988)](../reference.md#inmos-acwg) section 7.11.1 incorrectly omits the implied bit.

The `unpacksn` sketch shifts the fraction by nine bits. T425A vectors for
1.0 and the smallest subnormal discriminate an eight-bit shift instead;
the implementation follows those silicon results.

`roundsn` (#6D) packs an exponent in `C` and fraction in `B`, using `A` as
guard information. It rounds to nearest with ties to even and returns positive
infinity for exponents at least 255; the Error flag is unchanged ([Inmos (1988)](../reference.md#inmos-acwg) section
7.11.2; [Brüstle (n.d.)](../reference.md#inmos-microcode), lines 2010–2031). Although the formal instruction
contract leaves `B` and `C` undefined, their values follow measured T425A
behaviour for compatibility with the register-test interface.

## Long shift compatibility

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
[findings and decisions](../decisions.md#reset-and-silicon-compatibility). Evidence for negative `A`
covers #80000000 only. The microcode's `UnSign` operation reinterprets an
unsigned value; it does not compute an absolute value.

## Undocumented test instructions

The register-test group (`testlds` / `testlde` / `testldd` #23..#25, `teststs`
/ `testste` / `teststd` #26..#28, `testhardchan` #2D) is implemented here but is omitted from the T425 data sheet opcode tables; the authoritative
source is [Harriman (1988), *Transputer Instruction Set Appendix*](../reference.md#harriman). The load forms rotate the stack and push an internal
register (`StatusReg`, `Ereg`, or `Dreg`); the store forms write `A` into
the register and pop. `testhardchan` reads and pushes the link engine's
per-channel `Count` / `Ptr` / `DBuff` stack through a dedicated CPU-to-engine
port. `testpranal` (#2A) is documented and separate.

`t425_core` / `t425_top` carry an `INCLUDE_TEST_OPS` parameter (default `1`)
that decodes this group. Set it to `0` to omit the decode and handlers: the
opcodes then take the ordinary unimplemented-secondary path (`StError`)
rather than mis-executing. `testpranal` is unaffected.

## Fractional multiplication

`fmul` (secondary `0x72`) multiplies signed Q1.31 operands in A and B using
the selected multiplier. It rounds the scaled product to nearest, choosing an
even result at an exact half-step, then pops B from C. C retains the unrounded
signed product shifted right by 31, matching the silicon reference outputs even
though [Inmos (1988)](../reference.md#inmos-acwg) leaves C undefined. Only MinInt times MinInt overflows; the wrapped
result is MinInt and Error is set. Existing Error remains sticky, with the
normal HaltOnError transition rule.

[Inmos (1988)](../reference.md#inmos-acwg) section 5.3.6 specifies fractional multiplication. The corresponding
[Brüstle (n.d.)](../reference.md#inmos-microcode) sketch uses off-by-one shift constants: the scaling and halfway
thresholds are `1 << 31` and `1 << 30`, respectively.

## Single-length post-normalisation

<a id="single-length-post-normalization"></a>



`postnormsn` (`0x6c`) reads workspace word zero through the normal memory
handshake and subtracts signed C using a wide intermediate. Exponents below −23
clear A/B/C; exponents from −23 through zero shift unsigned B:A right by one
minus the exponent, preserving the original A through an OR with the shifted
low word. Positive exponents retain A/B and clamp C at 255. W[0] and Error
remain unchanged. The microcode's sticky representation is kept literally
rather than replaced by a single sticky bit ([Brüstle (n.d.)](../reference.md#inmos-microcode), lines 2033–2061,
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

The core shares one 64-bit serial datapath between word and long shifts, which
cannot execute concurrently. Word operands enter with a zero high half and
retain the full 32-bit iteration count. Long operands retain their existing
word-skip preparation. Each accepted start replaces the complete operand and
count; the core consumes the low word for SHL/SHR and both words for LSHL/LSHR.
The standalone `t425_shift` defaults to 32 bits; its `VALUE_WIDTH` parameter
provides the core's shared 64-bit instance.

In the core, `SHIFTER_BARREL` shares one 64-bit combinational left shifter
between word and long shifts. A logical
right shift reverses the input and the shifted output. Word shifts supply
a zero high word so a right shift cannot bring bits from C into the low
result. The full unsigned count still selects the architectural result at
writeback. The accelerated selector commits in one decode clock in both
timing modes.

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

With external ticks (`SELF_TICK=0`), positive MOVE lengths and
aligned source/destination ranges wholly inside internal user RAM use one read
clock and one write clock per word, including a partial final word. The final
write enables only the requested byte lanes; cursors advance by that byte count.
With `ACCURATE_INSTRUCTION_TIMING=1`, setup and completion add eight clocks,
giving `2*w+8` basic execution clocks where `w=ceil(bytes/4)` (T425 table
11.14). A 16-byte copy takes 16 clocks and a 30-byte copy takes 24. Native mode
omits the six artificial setup/completion padding clocks and takes `2*w+2`:
10 clocks for 16 bytes and 18 for 30 bytes. Prefixes, fetch refill and
contention remain additional.
The reserved register page, unaligned ranges,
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
accurate mode on. Aligned MOVE's independent word path requires `SELF_TICK=0`;
it takes `2*w+8` in accurate mode and `2*w+2` in native mode. Virtual timer
compatibility retains byte copying. Use external ticks to relate execution
clocks to physical timer time.

Timing coverage remains partial. The audited internal-RAM control paths are
summarised in [audited control timing](scheduling.md#current-audited-timing-coverage); LB/SB, other memory operations, channel/queue subcases and
unaligned MOVE still require separate timing evidence. BITCNT zero and
out-of-domain counts have no published timing claim. Functional TVS1/ISPY
passes do not prove whole-ISA timing accuracy. Native external transfers may
use backend-dependent latency. The implemented attached T425 controller
emits pin cycles through a clock bridge; its pin-cycle duration and
processor-visible transaction latency are different quantities. See
[external pin timing](memory.md#standalone-external-pin-timing-foundation).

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

The stock shift/add multiplier resets control and its visible held result.
Its private accumulator, shifted addend and multiplier have no reset: every
accepted start replaces all 160 bits before they can contribute a visible result.
Reset clears busy, so cancelled or uninitialised partial state cannot escape
through completion or the idle result.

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

`SHIFT_ALGORITHM=SHIFTER_SERIAL` (0) uses the shared core shifter for LSHL/LSHR;
the standalone `t425_longshift` retains the equivalent word-skip implementation.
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

## Selectable normalisation

<a id="selectable-normalization"></a>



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
The [BITREV findings](../decisions.md#parallel-bitrev) explain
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

The core records a row's eligibility when it loads the first row, advances to
the next row, or reloads the strides after a scheduler restore. Each in-row
transfer advances both addresses and the column by the same amount, so
subtracting the column from each address gives the same row bases throughout
the row. Entry to the word path uses both the saved eligibility bit and the
live column alignment. The last transfer in a row uses the same next-row
addresses to update the cursors and check the next row.

A copy that re-enters from decode keeps its live cursor and eligibility bit.
A scheduler restore reconstructs eligibility from the restored cursor and
width in A, even with new T800 opcodes disabled. The bit is private to the
core and occupies no scheduler save slot.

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
rows have no new fixed timing guarantee. [Inmos (1988)](../reference.md#inmos-acwg) leaves overlap undefined. Aligned
overlap retains the repository's forward-copy convention; the pre-existing
unaligned overlap behaviour remains unchanged.
