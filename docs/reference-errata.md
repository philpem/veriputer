# Reference corrections and interpretation limits

This page records source discrepancies that affect the implementation, together
with the tracked regressions that distinguish the adopted readings. It also
separates source errors from repository reading errors, undefined outcomes and
reference-based timing inferences. The tests establish the documented model or
RTL behaviour; they do not by themselves prove what every transputer revision
implements. External silicon comparisons have the scope recorded in
[Verification](verification.md#external-tvs1-silicon-references).

Procedure names and line ranges below identify the archived occam transcription.
Datasheet page numbers are printed page numbers. Author–date citations link to
full entries in the [bibliography](reference.md).

## Corrections to published sources

### Indexed double-length FP load stride

**Source:** [Inmos (1988)](reference.md#inmos-acwg), section 7.3, printed
page 52; appendix F.2.3, page 130; appendix G, page 152.

**Original reading:** appendix G uses `Index Areg Breg` for `fpldnldbi`.
Appendix F defines `Index x y = x + bytesperword * y`, implying a four-byte
stride. Section 7.3 instead defines `fpldnldbi` as `wsubdb; fpldnldb`.

**Corrected reading:** use an eight-byte stride, `A + 8B`, following section 7.3.
The second word is at the resulting address plus four; only word alignment
is required.

**Evidence and qualification:** `tests/test_t805_fpu.py`,
`test_indexed_double_uses_double_stride_discriminating_fixture`, and
`tests/test_fpu_stack_rtl.py` distinguish the two strides with index one.
The external T805G TVS1 `fpumidb` input packet 3 (zero-based) has index one
and memory words `[0, 0x3FF00000, 0, 0xBFF00000]`. Its reference result is
`0xBFF0000000000000`; four-byte scaling would yield `0x000000003FF00000`.
The complete case passed with byte-exact comparison as part of the
[140-case qualification](verification.md#t805-fpu-stack-and-data-movement).
The tracked summary records reference and input hashes without vendoring
external bytes. This establishes the adopted reading against that T805G corpus.

### Error flag retention across reset

**Source:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
sections 3.8 and 3.9, printed pages 9 and 11;
[Inmos (1989)](reference.md#inmos-debug), section 2, printed page 5.

**Original reading:** section 3.9 says processor reset does not clear Error,
without stating a condition. Section 3.8 instead says ordinary reset clears
Error, HaltOnError and EnableJ0Break, and retains them when Analyse is asserted.

**Corrected reading:** apply section 3.8's conditional rule. Ordinary reset
clears the internal Error flag; reset with Analyse asserted retains it.
TN61 gives the same conditional flag-reset rule. ErrorIn independently affects
the Error pin, so that pin can remain high after the internal flag clears.
The separate statement about indeterminate power-up state does not describe
retention after a valid ordinary reset.

**Evidence and qualification:**
[`tests/test_analyse_bootstrap.py`](https://github.com/philpem/veriputer/blob/main/tests/test_analyse_bootstrap.py)
checks both reset readings in `TestAnalyseGolden.test_snapshot_reset_and_flags`:
Error/HaltOnError and J0 state survive Analyse reset, then ordinary reset
clears them. `TestAnalyseRtl.test_dynamic_rom_and_link_bootstrap` checks
Analyse reset retention and bootstrap snapshots in RTL. These assertions
support the implemented interpretation; they are not new silicon evidence.
The unconditional wording in section 3.9 omits the Analyse condition supplied
by section 3.8 and TN61.

### NFIX sign extension

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode),
`BuildNextInstruction`, lines 1097–1117.

**Original reading:** after combining the operand nibble, the transcription
complements the operand shifted left by four. This leaves its low nibble set.

**Corrected reading:** complement the shifted operand with its low nibble set
before the complement, so the resulting operand has a zero low nibble:
`~((operand << 4) | 0xf)`, within 32 bits. The next instruction contributes its
own low nibble.

**Evidence and qualification:** this is a confirmed transcription correction
against independent instruction encodings.
[`tests/test_tp_isa.py`](https://github.com/philpem/veriputer/blob/main/tests/test_tp_isa.py)
checks the independently sourced encoding of −40 as `nfix 2; ldc 8` and decodes
encoded constants back to their signed values. The incorrect expression cannot
produce −40 from that byte sequence. Its minimum signed 32-bit constant case
also distinguishes the readings. Encodings ending in operand nibble `0xf` alone
do not distinguish them.

### The arithmetic modulus

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Range`
declaration at line 14 and its uses in `UnSign`, `Sign` and long arithmetic.

**Original reading:** the declared modulus is `0x10000000`, accompanied by a
comment about the larger value being unrepresentable in the declared type.

**Corrected reading:** use the mathematical modulus `2^32` for a 32-bit word.
Unsigned reinterpretation adds that modulus to negative signed values;
partitioning a double word uses it to separate high and low words.

**Evidence and qualification:** this is a transcription representation limit,
rather than an alternative machine word size.
[`tests/asm/sec_div.asm`](https://github.com/philpem/veriputer/blob/main/tests/asm/sec_div.asm)
and
[`tests/asm/sec_long.asm`](https://github.com/philpem/veriputer/blob/main/tests/asm/sec_long.asm)
exercise high/low arithmetic in the trace corpus. The independent quotient and
remainder oracles in
[`tests/test_div_block.py`](https://github.com/philpem/veriputer/blob/main/tests/test_div_block.py)
check the 32-bit word partition. Using the smaller declared modulus changes
those results.

### LSUM carry at exactly one word modulus

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`,
`o.lsum`, lines 1814–1827. The instruction's carry contract is given by
[Inmos (1988)](reference.md#inmos-compiler-guide), the `lsum` instruction entry.

**Original reading:** the transcription sets carry only when the unsigned sum
is strictly greater than `Range`.

**Corrected reading:** extract bit 32 of the unsigned sum. A sum of exactly
`2^32` returns low word zero and carry one, just as a larger overflowing sum
returns carry one.

**Evidence and qualification:** this is a confirmed boundary error in the
transcription. Both golden and RTL tests in
[`tests/test_lsum_edges.py`](https://github.com/philpem/veriputer/blob/main/tests/test_lsum_edges.py)
assert `(A, B) == (0, 1)` at that boundary. The golden cases include
`0xffffffff + 1`, addition with carry-in and `0x80000000 + 0x80000000`.

### REM of the minimum integer by negative one

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`,
`o.rem`, lines 1430–1437; [Inmos (1988)](reference.md#inmos-compiler-guide),
printed page 135, read with the published errata dated 9 July 1990.

**Original reading:** the transcription rejects the minimum signed integer
with divisor −1, applying the division overflow condition to remainder.

**Corrected reading:** REM returns zero without raising a new Error for this
pair. DIV still overflows because its quotient cannot fit in a signed word.

**Evidence and qualification:** this is a published erratum carried into the
project's reading of the older transcription.
[`tests/test_div_edges.py`](https://github.com/philpem/veriputer/blob/main/tests/test_div_edges.py)
checks both instructions with divisors +1 and −1, verifies Error through
`testerr` and checks the remainder stack result independently.

### UNPACKSN fraction alignment and implied bit

**Sources:** [Inmos (1988)](reference.md#inmos-compiler-guide), section 7.11.1,
and [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`,
`o.unpacksn`, lines 1979–2008.

**Original readings:** the guide's prose omits the normal number's implied
leading bit. The transcription supplies that bit but shifts the fraction by
`RealShift + 1`, or nine bits.

**Corrected reading:** align the 23 stored fraction bits by shifting left
eight bits. For a finite normal input, set bit 31 for the implied leading one.
A subnormal has no implied bit and uses exponent one.

**Evidence and qualification:** the adopted result follows the recorded T425A
silicon values as well as the normalised fraction representation.
[`tests/test_unpacksn_golden.py`](https://github.com/philpem/veriputer/blob/main/tests/test_unpacksn_golden.py)
contains literal cases for `0x3f800000` returning fraction `0x80000000` and
exponent 127, and `0x00000001` returning fraction `0x00000100` and exponent one.
[`tests/test_unpacksn.py`](https://github.com/philpem/veriputer/blob/main/tests/test_unpacksn.py)
checks the same literal outcomes in RTL, including operand classes and Error
preservation. These cases distinguish both source discrepancies.

### FMUL scaling and halfway constants

**Sources:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`,
`o.fmul`, lines 2078–2098; [Inmos (1988)](reference.md#inmos-compiler-guide),
section 5.3.6, printed page 16.

**Original reading:** the transcription names constants for `2^31` and `2^30`
but defines them with shifts of 30 and 29.

**Corrected reading:** divide the signed product by `2^31` for Q1.31 scaling
and use `2^30` as the halfway threshold. Round to nearest with ties to even,
including negative products.

**Evidence and qualification:** the off-by-one constants contradict the guide's
fractional-multiply contract.
[`tests/fmul_vectors.py`](https://github.com/philpem/veriputer/blob/main/tests/fmul_vectors.py)
provides literal results, including `0x40000000 * 0x40000000` producing
`0x20000000` and positive and negative half-step cases.
[`tests/test_fmul_edges.py`](https://github.com/philpem/veriputer/blob/main/tests/test_fmul_edges.py)
checks those results and Error transitions in RTL. Its C-register expectations
are silicon compatibility observations; the source correction concerns the
scaled result and rounding, not a new guarantee for C.

### Zero coefficients for delayed memory strobes

**Source:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
section 5.2, printed page 18; table 5.3, notes 6–7, page 20; figure 5.19,
example 3, page 36.

**Original contradiction:** section 5.2 describes zero coefficients for S2–S4
as inactive. Table 5.3's shared note instead specifies a special waveform;
figure 5.19 directly illustrates it for S2.

**Corrected reading:** zero S2–S4 is low through T1–T5, high for the first Tm
of T6 and low again for the rest of T6 and any E interval. S1 zero remains
inactive under its separate note.

**Evidence and qualification:** the table note and illustrated waveform take
precedence over the contradictory prose.
[`tests/test_mem_t425_zero.py`](https://github.com/philpem/veriputer/blob/main/tests/test_mem_t425_zero.py)
drives the tracked
[`tb/mem_t425_zero_case.sv`](https://github.com/philpem/veriputer/blob/main/tb/mem_t425_zero_case.sv)
scoreboard, which checks the first T6 period independently of the remaining
periods across strobes, waits, byte masks and early/late writes. Idle and reset
high levels are the implementation's ownership convention; those levels are
not a recovered silicon waveform.

### MemConfig early/late write polarity

**Source:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
section 5.7.2, printed pages 34–35; figure 5.20, page 37; table 5.10, page 38.

**Original contradiction:** one sentence on page 35 associates a high MemConfig
pin with late write. The tied-ground example, inverted ROM connection, example
fields and figure 5.20 indicate the opposite.

**Corrected reading:** field 13's ROM bit one selects late write. MemConfig
receives the inverse of the ROM bit, so a high pin selects early write.

**Evidence and qualification:** this is a contradiction resolved using the
consistent table, circuit and waveform evidence.
[`tests/test_t425_config_scan.py`](https://github.com/philpem/veriputer/blob/main/tests/test_t425_config_scan.py)
drives
[`tb/tb_t425_config_scan.sv`](https://github.com/philpem/veriputer/blob/main/tb/tb_t425_config_scan.sv),
which sets ROM bit 35 from the expected late-write value, supplies inverted
pin data and checks the selected write-strobe start on an actual native write.
The fixture includes independent example configurations and preset precedence.

## Adopted interpretations with unresolved evidence

### Analyse instruction-pointer snapshots after control flow

**Source:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
sections 3.8 and 3.9, printed pages 9 and 11. Table 3.3 retains the halted
instruction pointer in A and the halted workspace descriptor in B.

**Original reading:** section 3.9 describes the Analyse instruction pointer as
one byte past the executing instruction. Section 3.8 includes J, LEND, STARTP
and ENDP among the instructions at which Analyse halts the processor. Neither
section specifies whether this pointer is sampled before or after a taken
branch or an instruction that installs another process context.

**Adopted policy:** retain the instruction pointer and descriptor after the
instruction's control-flow action. A taken J or continuing LEND retains its
branch target. STARTP retains the original process descriptor and sequential
successor while queuing its child. ENDP with count one retains the continuation
pointer and record descriptor; ENDP with a larger count retains the ending
process's descriptor and sequential successor before scheduler dispatch.

**Evidence and qualification:**
[`tests/test_analyse_bootstrap.py`](https://github.com/philpem/veriputer/blob/main/tests/test_analyse_bootstrap.py)
checks independently calculated targets and descriptors in
`TestAnalyseGolden.test_control_flow_snapshot_policy` and
`TestAnalyseRtl.test_analyse_control_flow_snapshot_policy`. The cases cover
single-byte J, forward and backward prefixed J, taken prefixed LEND, queued STARTP, both ENDP
count paths, and retained RTL snapshots after ROM and link bootstrap reset.
These tests qualify the repository policy. They do not establish which reading
matches T425 silicon. A literal sequential opcode-plus-one interpretation for
taken branches remains unresolved; the archived T414 microcode and TN61 do not
supply an Analyse microsequence that resolves the sampling order.

For error halt, section 3.9 specifies two bytes past the Error-setting
instruction. The implementation measures from the final opcode byte when
prefixes are present. Single-byte and prefixed ADC overflow tests in the same
module check this convention and retained reset snapshots. The prefixed reading
has not been independently compared with silicon.

### CWORD error condition

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`,
`o.cword`, lines 1775–1785.

**Original reading:** the published range-error expression joins its two tests
with OR. For an ordinary positive bound, this rejects an otherwise in-range
value.

**Adopted reading:** join the tests with AND. With positive bound ten, value
five is accepted and value fifteen raises Error. The current implementation
also treats a negative bound by its magnitude.

**Evidence and qualification:**
[`tests/test_debug_ops.py`](https://github.com/philpem/veriputer/blob/main/tests/test_debug_ops.py)
checks those two positive-bound outcomes and the adopted negative-bound case.
[`tests/asm/sec_misc2.asm`](https://github.com/philpem/veriputer/blob/main/tests/asm/sec_misc2.asm)
provides RTL/model trace coverage. These regressions establish the adopted
interpretation, without independent silicon confirmation. In particular,
`UnSign` in the transcription denotes unsigned reinterpretation, not absolute
value; the negative-bound policy therefore needs separate reference or silicon
confirmation. Do not present the entire adopted condition as a confirmed
transcription typo.

### ROUNDSN and POSTNORMSN

**Sources:** [Inmos (1988)](reference.md#inmos-compiler-guide), sections 7.11.2
and 7.11.3 and appendix F.3.6, printed page 146;
[Brüstle (n.d.)](reference.md#inmos-t414-microcode), `Secondary`, `o.roundsn`
and `o.postnormsn`, lines 2010–2061.

The project preserves nearest/ties-even rounding for ROUNDSN. Its B/C outputs
follow recorded T425A results where the formal contract leaves them undefined.
The literal cases in
[`tests/test_roundsn_golden.py`](https://github.com/philpem/veriputer/blob/main/tests/test_roundsn_golden.py)
and
[`tests/test_roundsn.py`](https://github.com/philpem/veriputer/blob/main/tests/test_roundsn.py)
check ties, rounding increments, overflow and those register outcomes. Undefined
register values are compatibility choices, not source errata.

For POSTNORMSN, use the corrected `2^32` modulus and a wide signed subtraction
of the exponent from workspace word zero. Retain the transcription's OR of the
original low word into the shifted low word; do not replace it with a single
sticky bit. Extreme underflow clears A/B/C and leaves workspace word zero
unchanged.
[`tests/postnormsn_vectors.py`](https://github.com/philpem/veriputer/blob/main/tests/postnormsn_vectors.py)
and
[`tests/test_postnormsn_edges.py`](https://github.com/philpem/veriputer/blob/main/tests/test_postnormsn_edges.py)
check literal low-word, underflow, signed-boundary and workspace-preservation
results. This clarifies the mathematical reading and guards against an
unsupported simplification; it does not identify a separate confirmed typo in
the source's sticky representation.

### Scheduler cycle counts

**Sources:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
section 11.1.3 and table 11.18; [Crate (n.d.-b)](reference.md#crate-t425-decoded),
decoded T425 revision C scheduling paths.

The published table gives ENDP a basic cost of 13 clocks. The project's decoded
revision C interpretation instead assigns 11 or 12 clocks to clean nonlast
own-queue paths and seven to the last-process path. Keep the published figure
and the inferred path costs distinct.
[`tests/test_scheduler_matrix.py`](https://github.com/philpem/veriputer/blob/main/tests/test_scheduler_matrix.py)
checks the explicitly scoped RTL contract with trace, queue and register
assertions before timing. These are decoded-reference inferences and measured
RTL occupancy, not independent silicon timing corrections. The full contract
and exclusions are in
[Architecture](architecture.md#scheduler-priority-and-queue-timing-contract).

### LMUL published count and recovered microsteps

**Sources:** [SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
table 11.11; [Crate (n.d.-b)](reference.md#crate-t425-decoded), decoded
T425 revision C multiply path.

The published LMUL cost is 33 clocks. A naive count of the recovered
microsteps gives 34; that discrepancy remains unresolved. The implementation
uses the published 33-clock cost for the stock multiplier.
[`tests/test_mul_core.py`](https://github.com/philpem/veriputer/blob/main/tests/test_mul_core.py)
checks arithmetic results and inclusive completion edges across instruction
alignments, algorithms and timing modes. Its stock LMUL expectation is 33
clocks.
[`tests/test_mul_block.py`](https://github.com/philpem/veriputer/blob/main/tests/test_mul_block.py)
checks standalone multiplier completion edges, busy isolation and reset.
These tests establish the RTL interface contract; they do not settle the
recovered microstep count or measure silicon timing.

### Output-link status enquiries

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `LinkOut`,
lines 264–314, compared with the hard-channel paths of `o.enbc` and `o.disc`,
lines 1617–1629 and 1654–1666.

**Omission and adopted reading:** the output-link procedure handles PerformIO
and ResetRequest, but has no StatusEnquiry handler. The instruction procedures
can send that token to either direction. An output-link enquiry therefore has
no matching branch in the transcription. The implementation replies ReadyFALSE,
because an output link has no buffered input byte to report.

**Evidence and qualification:** `TestHardDisc.test_disc_hard_on_out_channel` in
[`tests/test_channels_golden.py`](https://github.com/philpem/veriputer/blob/main/tests/test_channels_golden.py)
checks that the enquiry returns false and clears the channel word. The RTL
`OP_STATUS` branch in
[`rtl/t425/links/link_port.v`](https://github.com/philpem/veriputer/blob/main/rtl/t425/links/link_port.v)
uses the same reply. This fills a gap in the executable transcription; it is
an adopted defensive reply, not an independently measured silicon guarantee
for an output guard.

### ReadyRequest after a cleared channel word

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode),
`HandleChannelRequest`, lines 632–665.

**Omission and adopted reading:** RunRequest explicitly ignores a channel word
containing NotProcess, but ReadyRequest does not. The latter would derive a
workspace from the empty sentinel and read its negative-offset State.s slot.
The project ignores ReadyRequest too when the channel word is empty.

**Evidence and qualification:**
[`tools/golden.py`](https://github.com/philpem/veriputer/blob/main/tools/golden.py),
`_handle_channel_request`, contains the additional sentinel check. The tracked
channel tests in
[`tests/test_channels_golden.py`](https://github.com/philpem/veriputer/blob/main/tests/test_channels_golden.py)
check ordinary asynchronous ReadyRequest wakeups and the RunRequest empty-word
case, but do not contain a dedicated assertion for an empty-word ReadyRequest.
That is a coverage gap. Normal guard ownership is expected to exclude this
case; the extra check is defensive behaviour, not evidence that a valid program
exposes a silicon defect.

### Zero-length hard-channel transfers

**Source:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `LinkOut`,
lines 264–303, and `LinkIn`, lines 356–380.

**Asymmetry and current reading:** LinkOut checks count zero before sending
data and raises RunRequest without a byte. LinkIn waits for a received byte,
stores it and decrements the count before testing for completion. A hard input
with count zero therefore waits without a byte; if a byte arrives, the
32-bit count wraps after decrement and does not complete at that point.

**Evidence and qualification:** the current `HardChan.pump_one` in
[`tools/golden.py`](https://github.com/philpem/veriputer/blob/main/tools/golden.py)
and transport paths in
[`rtl/t425/links/link_port.v`](https://github.com/philpem/veriputer/blob/main/rtl/t425/links/link_port.v)
retain this asymmetry. No dedicated tracked zero-count hard-input regression
was found. The `test_zero_length` case in
[`tests/test_channels_golden.py`](https://github.com/philpem/veriputer/blob/main/tests/test_channels_golden.py)
uses a soft channel, so it does not establish hard-input behaviour. Immediate
completion might be a plausible alternative, but the intended silicon result
remains unresolved. This records a source-model gap without silently replacing
it with an unverified rule.

### C011 status-register writes

**Source:** [SGS-Thomson Microelectronics (1995a)](reference.md#sgs-thomson-c011),
sections 6.4.2 and 6.4.4.

**Terse wording and adopted reading:** the datasheet gives data transfers and
reset ownership of the data-present/output-ready flags, while requiring zero
in the flag position of a status-register write. The implementation treats
status writes as interrupt-enable updates only; they do not assign the flags.
This preserves the flags' data-path ownership.

**Evidence and qualification:** the status-write branches in
[`tools/c011.py`](https://github.com/philpem/veriputer/blob/main/tools/c011.py)
update only the interrupt-enable fields.
[`tests/test_c011.py`](https://github.com/philpem/veriputer/blob/main/tests/test_c011.py)
checks status-register readback, flag changes on data-register accesses and
high impedance for the invalid read selector. Its `test_register_read_write`
assertion describes a zero flag-bit write, but the output-status stimulus is
`0x03`, whose bit zero is one. That case therefore does not discriminate
preservation of an already-set flag under a zero flag-bit write. Keep that
coverage limitation explicit. This is an interpretation of terse interface
wording, not a claimed datasheet or silicon erratum.

Other implementation choices, including elaboration-time link speed and mode
selection, are documented in the
[HDL user guide](hdl-user-guide.md#host-link-adaptors). They are integration
limits rather than corrections to the source.

### XWORD unsigned reinterpretation

**Sources:** [Brüstle (n.d.)](reference.md#inmos-t414-microcode), `UnSign`,
lines 403–410, and `o.xword`, lines 1765–1773;
[Inmos (1988)](reference.md#inmos-compiler-guide), appendix F.3, the `xword`
entry, read with its published errata.

`UnSign` reinterprets a signed bit pattern as unsigned by adding the word
modulus; it does not take an absolute value. The earlier repository reading
confused those operations. Current XWORD extends a part-word sign bit, with a
positive power-of-two bound in the defined domain. The implementation's bit-fill
results for noncanonical inputs follow recorded T425A observations; those
inputs do not extend the formal instruction domain.

`TestXwordCword` in
[`tests/test_debug_ops.py`](https://github.com/philpem/veriputer/blob/main/tests/test_debug_ops.py)
checks a sign-bit bound of eight with values three and nine, returning three
and −7. Those are defined-domain sign-extension cases. Broader compatibility
limits are recorded in
[Architecture](architecture.md#long-shift-compatibility). This corrects a
repository interpretation; it does not identify an additional source typo or
confirm all negative-bound inputs.

## Repository reading errors

### ALT notification workspace offset

[Brüstle (n.d.)](reference.md#inmos-t414-microcode), `HandleChannelRequest`,
lines 648–665, uses `State.s` at workspace offset −3 words, or −12 bytes.
The earlier RTL used +12 bytes. The source was correct.
[`tests/test_hard_alt_wakeup.py`](https://github.com/philpem/veriputer/blob/main/tests/test_hard_alt_wakeup.py)
requires a parked hard-link ALT to resume and execute its selected input.
This is an implementation correction, not an erratum to the microcode.

### ROM entry byte and containing fetch word

[SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425), section
3.5, specifies ROM execution at byte `0x7ffffffe`. The aligned containing word
is `0x7ffffffc`; fetching that word does not mean executing its first byte.
The earlier repository confused these addresses.
[`tests/test_rom_entry_bytes.py`](https://github.com/philpem/veriputer/blob/main/tests/test_rom_entry_bytes.py)
loads different instructions into the lower half and a backward jump into the
upper half. It requires the first trace PC to be `0x7ffffffe` and the jump to
reach `0x7fffff00`, across reset, START and Analyse cases. This corrects the
repository reading of an unambiguous source; it does not establish physical
ROM or reset timing.


### PROD has an operand-dependent cost

**Sources:** [Inmos (1988)](reference.md#inmos-compiler-guide), section 5.3.4;
[SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
sections 11.4 and table 11.11.

An earlier repository comparison treated PROD as a fixed five-clock
instruction. The published cost instead depends on the operand's highest
set-bit index: positive `b+4` or negative `m+5`. Positive A=3 is the
five-clock case, not a universal cost.
[`tests/test_mul_core.py`](https://github.com/philpem/veriputer/blob/main/tests/test_mul_core.py)
checks stock accurate-mode completion with zero, positive, negative and
minimum-integer operands. The zero-input three-clock cost is a recovered-path
inference, not a published bit-index formula. See
[Architecture](architecture.md#accurate-instruction-timing-coverage) for timing scope.

## Reference-model differences

### t4 boot address

**Sources:** [pahihu (n.d.)](reference.md#pahihu-t4), the t4 emulator;
[SGS-Thomson Microelectronics (1996a)](reference.md#sgs-thomson-t425),
section 3.5.

The emulator used by the optional toolchain cross-check boots at
`MemStart = 0x80000048`; the T425 data sheet specifies `0x80000070`.
The project retains the T425 address and adjusts the golden model's base
only for the emulator comparison.
[`tests/test_occam_btl.py`](https://github.com/philpem/veriputer/blob/main/tests/test_occam_btl.py)
checks final processor state against the emulator when it is installed.
Its separate shifted-base test checks the golden program's result values
at addresses displaced by `0x28`; it does not read emulator memory.
This is a difference between reference models and device targets, not a
claimed T425 data-sheet or silicon error. See
[Verification](verification.md#boot-from-link-tests) for the cross-check.


### TVS2 register and bootstrap observations

**Source readings:** the T414 store sketches update A after SB/STNL while
leaving discarded registers unchanged; ready ALTWT reads State.s into A.
[Brüstle (n.d.)](reference.md#inmos-t414-microcode), `o.sb`, direct store and
`o.altwt`; [Inmos (1988)](reference.md#inmos-acwg), live-stack instruction
contracts. [Harriman (1988)](reference.md#harriman), section 6, describes START
bootstrap A/B context and preserved flags.

**Adopted compatibility readings:** measured T425C snapshots instead leave
STNL B=old C, SB B=the byte address and C=0, and ready ALTWT A unchanged.
Completed MOVE leaves independent whole-word pointer progress in B/C. XWORD
uses the revised `B | ~((2*A)-1)` fill policy, discriminated by one noncanonical
TVS2 input while retaining complete TVS1 XWORD agreement. TESTLDS exposes the
observed J0 enable mask separately from the scheduler's internal representation.
These are observed compatibility policies; discarded values and invalid-domain
inputs do not acquire additional architectural guarantees.

START now captures caller Iptr/Wdesc for bootstrap A/B and uses the appendix's
preserved-flag rule. Independent original tests distinguish the earlier zeroed
handoff from the adopted reading. The later loader and ROM audit resolves
caller-context retention and bootstrap polling. Flag differences between the
abstract appendix and [Crate (n.d.-b)](reference.md#crate-t425-decoded), the
decoded Rev C microcode, remain qualified; these tests do not establish every
reset/Analyse path or cycle.

Section 2 of Harriman's appendix explicitly states that the Reset pin injects
START into the microcode ROM. The decoded sequence captures Iptr/Wdesc before
installing the link-poll workspace; Peek/Poke returns restore A without
recapturing B. A bounded, isolated retained-context prototype plus ordinary
Reset before loading reproduced all 12 startup snapshots byte-for-byte. Analyse
also matched those snapshots; independent flag/TESTPRANAL probes distinguished
the reset modes. See the [loader-reset experiment](investigations/tvs2-qualification.md#loader-reset-experiment-leading-hypothesis-reproduced)
and its tracked metadata. This is evidence for the proposed lifecycle, not a
production reset correction or proof of the original host loader's pin activity.

The later [START lifecycle resolution](investigations/tvs2-qualification.md#start-lifecycle-resolution)
verified that the author's published loader calls ResetLink by default and
AnalyseLink for `-a`; its LINKUSB backend drives external subsystem Reset.
The apparent late-B alternative was an incorrect combination of abstraction
levels. The appendix's link branch keeps the caller workspace until its B copy;
the ROM saves B before using Wdesc as bootstrap scratch. Both preserve caller B
without a further START entry. Explicit control-column audits of T425C and T805G
found only early B capture, with no subsequent B load or shift. The tracked
[resolution metadata](investigations/tvs2-start-resolution.json) records the
observations and inspected binary versions. The flag-path qualification above
remains separate; this is a corrected interpretation, not an appendix erratum.

**Evidence and limits:** original tests in `tests/test_tvs2_register_tails.py`,
`tests/test_tvs2_move_golden.py`, `tests/test_tvs2_start.py` and
`tests/test_tvs2_transport.py` discriminate the changes. The tracked
[TVS2 investigation](investigations/tvs2-qualification.md) and
[qualification metadata](investigations/tvs2-qualification.json) preserve the
678/690 isolated baseline and record the production ordered lifecycle at
690/690 exact matches for both T425C and T805G integer reference sets. The reset
correction captures live I/W once on release, retains sequential context and
drains the final Poke write before the next loader reset. Held-reset originals
in `tests/test_boot_reset_lifecycle.py` distinguish running, stopped, polling
and scheduler-empty contexts. Matching these snapshots does not add guarantees
for architecturally discarded values or establish full T805 support.
