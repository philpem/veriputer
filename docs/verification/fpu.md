# FPU validation

## RoundCheck32 boundary regression

`tests/test_fp_convert.py` exercises ordinary IEEE REAL32 and REAL64 encodings
around signed 32-bit limits, including neighbours of `2^31 - 1`, `2^31 - 0.5`,
`2^31`, `2^31 + 0.5` and `2^31 + 1`, both signs and all four rounding modes.
The expected error is computed from an exact rational rounded integer, rather
than from the converter's packed-result implementation. Both combinational and
registered converter configurations run these cases. Existing tests retain
coverage of non-finite values, hidden extended precision and unknown inputs.

These checks cover the range predicates independently of rounded result
generation. The integer check instructions compare the encoded exponent and
fraction against the signed range boundary. RoundCheck32 compares the
original numeric operand against the selected rounding boundary, including
the exact binary64 shadow when present.

## Converter packing and range-check timing

The converter prepares and then packs each accepted job at the existing
register boundary. The pack stage determines the exponent carry from the
retained significand and increment decision in parallel with fraction
rounding. Fixed exponent and fraction fields assemble the result. This
removes the serial dependency from fraction rounding through exponent
adjustment while keeping the capture, completion and reset timing.

The matched baseline at `9240dc9` uses 4 KiB of internal RAM, T805G identity,
T800 and FPU instructions enabled, DSP multiplier tiles, test operations and
observation disabled, external ticks and native instruction timing with the
stock arithmetic selectors. Virtex-6 uses XC6VLX365T-1FF1156, MAP high effort
and cost table 3, PAR high effort and a 16 ns constraint. Cyclone V uses
5CGXFC7C7F23C8, seed 1, a 20 ns constraint and virtual pins for all non-clock
ports. The candidate converter SHA-256 is
`e8e406c15880e9d26d874dc0ce7a61c322449cd907130c196d5797014b3aa9f9`.

| Metric | Baseline | Range checks and packer |
| --- | ---: | ---: |
| Virtex-6 LUTs | 36,017 | 35,393 |
| Virtex-6 slice registers | 8,985 | 9,038 |
| Virtex-6 occupied slices | 10,785 | 10,379 |
| Virtex-6 routed period | 20.722 ns | 18.601 ns |
| Virtex-6 Fmax | 48.258 MHz | 53.761 MHz |
| Cyclone V ALMs | 24,002 | 23,521 |
| Cyclone V registers | 8,979 | 8,980 |
| Cyclone V slow 85 °C Fmax | 30.70 MHz | 32.30 MHz |
| Cyclone V slow 0 °C Fmax | 29.78 MHz | 31.69 MHz |

The packer-only experiment improved the worst clock point on both targets,
but moved Cyclone V's longest path to the range-error register. The combined
trial improves both slow Cyclone V corners. The earlier remainder-isolation
and recurrence-width experiments were also combined separately with the new
packer. Both recovered Cyclone V timing but reduced Virtex-6 Fmax, so neither
is included. The figures are matched single fits for internal-clock timing.
The selected fit meets 50 MHz on Virtex-6 and still misses the Cyclone V
50 MHz constraint. These measurements use the original packing and range
implementation before separating the integer-load input.

### Separate integer-load input

A memory-fed integer conversion supplies its word on a dedicated input.
The IEEE unpacking, visible-value classification and prepared bypass
result use the floating-point stack operand. This keeps the RAM readback
delay out of those paths while preserving converter start, completion
and reset timing. The standalone combinational interface continues to
use the low 32 bits of its operand for integer loads.

The registered conversion fixture drives different values on the two input
ports and changes both after the acceptance edge. Its exact numerical
expectations check both source selection and ownership at completion.

The source-bound integration screen starts at `d52a303`, which includes
the aligned MOVE timing change. Both timing modes use the enabled-FPU
configuration and the same device, constraint and placement settings as
the original converter screen above. The split converter's SHA-256 is
`527cf1a5024ba4103ab68e5742d7fe88873d7676455e1186e38ac21c2c8361c4`.
The paired builds differ in the core and converter RTL.

| Timing mode | Virtex-6 Fmax (MHz) | Virtex-6 LUTs | Virtex-6 occupied slices | Cyclone V Fmax, slow 85 °C / 0 °C (MHz) | Cyclone V ALMs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Accurate | 53.062 → 53.014 | 38,770 → 38,376 | 11,237 → 11,325 | 30.14 / 29.59 → 31.24 / 30.88 | 24,778 → 24,564 |
| Native | 46.217 → 54.936 | 35,932 → 35,736 | 10,998 → 10,554 | 28.88 / 28.50 → 32.84 / 32.45 | 23,966 → 23,238 |

These are routed internal-clock figures from matched single fits. The
accurate Virtex-6 period changes from 18.846 to 18.863 ns. The native
Virtex-6 period changes from 21.637 to 18.203 ns. Both Virtex-6 profiles
miss the 16 ns fit constraint, and both Cyclone V profiles miss 20 ns.

## Timing implementation and qualification

The DSP-default timing implementation passes complete TVS1 and TVS2 functional
qualification against the recorded silicon-reference outputs. It is no longer
labelled experimental. This acceptance is numerical and architectural;
instruction-cycle gaps and FPGA area trade-offs remain explicit below. The
full regression also passes after correcting the ISPY host-progress watchdog.

The enabled-FPU Virtex-6 investigation identifies a long combinational
conversion path from register-bank address selection through numerical
rounding, normalisation and packing to the FP completion registers. A matched
ISE 14.7 run on `xc6vlx365t-1ff1156`, commercial speed grade -1, with a 20 ns
clock constraint reports a 35.488 ns minimum period (28.179 MHz). The worst
reported path has 74 logic levels and 35.353 ns data delay, including
24.742 ns routing. Numerical result registers also appear among the worst
endpoints; removing only the no-round metadata dependency is insufficient.

The experimental memory/register converter separation, exponent algebra and
leading-bit changes measured 31.967 ns (31.282 MHz), with 32,748 LUTs,
8,839 registers and 10,328 occupied slices. The matched starting point used
32,807 LUTs, 8,687 registers and 10,214 slices. This is an approximately 11%
clock improvement with essentially unchanged LUT count and increased register
and slice counts. It does not meet the combined clock-and-area objective.
These figures precede the direct IEEE integral-rounding branch and arithmetic
engine changes, and therefore do not qualify the current combined source.
Earlier converter-only width/leading-bit and exponent-algebra screens measured
25.930 and 26.802 MHz respectively and were rejected as clock regressions.

The subsequent DSP arithmetic screens used the same part, constraint and
implementation settings, with the former experimental `FPU_MUL_ALGORITHM=2`
(DSP tiles):

| Screen | Minimum period | Fmax | LUTs | Registers | Occupied slices | DSP48E1s |
|---|---:|---:|---:|---:|---:|---:|
| Starting point | 35.488 ns | 28.179 MHz | 32,807 | 8,687 | 10,214 | 0 |
| Tiled arithmetic, bulk normalisation and faster division | 28.563 ns | 35.010 MHz | 35,520 | 8,953 | 11,234 | 4 |
| Fixed-shift tile accumulation and direct integral conversion | 30.993 ns | 32.265 MHz | 35,969 | 8,914 | 11,134 | 4 |
| Shared registered converter | 19.968 ns | 50.080 MHz | 35,722 | 9,032 | 11,720 | 4 |

The fixed-shift/direct-integral screen improves clock rate by approximately 14.5% over the starting
point, but increases LUT count by approximately 9.6%. Its worst reported path
runs from a CPU state register through conversion selection to an FP result
register, with 67 logic levels and 30.821 ns data delay. The last refinement
regresses clock rate relative to the earlier arithmetic screen and does not
achieve the area objective. Neither arithmetic-only refinement closes the 20 ns constraint.
Those earlier measurements establish experimental trade-offs, not a promoted default.

The shared registered converter meets the 20 ns clock constraint with no
reported setup or hold errors. Its worst reported path runs from `rd_addr_5`
to `fp_exec_quotient_r_14`, with 27 logic levels and 19.873 ns data delay.
The previous long conversion-to-result path no longer sets the clock period.
The reported 50.080 MHz is a constraint-directed result, not a searched maximum
frequency or a board measurement. Other near-critical paths include RAM writes
and the converter's captured error flag.

Relative to the starting point, this screen improves reported clock rate by
approximately 77.7%, but uses 8.9% more LUTs, 4.0% more registers and 14.7% more
occupied slices, plus four DSP blocks. Sharing lowers LUT count by 247 relative
to the preceding fixed-shift/direct-integral screen, while registers and occupied
slices increase. Clock recovery is established; the original area-reduction
objective remains open.

For multiplier portability, Xilinx ISE maps the four inferred tiles to four
DSP48E1s. An isolated-tile Quartus 13.0sp1 mapping on `5CGXFC7C7F23C8`
maps the inferred variant to one DSP block and the explicit logic variant to
zero DSP blocks. Isolated mapping establishes inference, not whole-core area
or routed timing on Cyclone V.

After multiplier-option consolidation, fresh matched whole-core Virtex-6 runs
give the following results with `FPU_USE_DSP` as the only FPU resource selector:

| `FPU_USE_DSP` | Minimum period | Reported Fmax | LUTs | Registers | Occupied slices | DSP48E1s |
|---|---:|---:|---:|---:|---:|---:|
| `1` (default) | 19.968 ns | 50.080 MHz | 35,712 | 9,032 | 11,932 | 4 |
| `0` (logic tiles) | 19.978 ns | 50.055 MHz | 36,724 | 9,427 | 11,081 | 0 |

Both runs meet the 20 ns constraint with no reported setup or hold errors.
These are constraint-directed single fits, not searched maximum frequencies or
board measurements. The logic implementation uses more LUTs and registers but
fewer occupied slices in this fit; slice packing should not be inferred from
LUT count alone. Both exceed the original enabled-FPU area baseline.

`tests/test_fp_arith.py` runs the exact finite, extended-significand,
rounding, quotient and transaction checks for the DSP default and explicit
LUT-only multiplier. The superseded serial implementation is no longer retained.
`tests/test_fp_convert.py` includes every finite exponent field and every
subnormal leading-bit position in both formats. Focused CPU checks cover
integer-load conversions, no-round shadows, stores, arithmetic, square-root
and remainder results, division overlap, interrupt ownership and reset
cancellation. These checks establish their numerical and lifecycle scope.

INMOS cycle acceptance remains open. The T805 datasheet's basic-operation
tables distinguish typical and maximum cycles and exclude specified fetch
and memory overheads (SGS-Thomson Microelectronics, 1996b, tables 12.23–12.29;
see the [reference entry](../reference.md#inmos-t805)). Engine start-to-done
counts alone cannot establish instruction-level compliance: CPU dispatch,
completion, dependent operations and sequence selectors must also be timed.
Square root currently defers its numerical work until the last selector,
and remainder can iterate over a large exponent difference. Both require
further work before claiming the corresponding instruction budgets.

The pre-staging combined source passed `make smoke` and `make test` (1,037 tests, with four
Yosys-dependent tests skipped because Yosys is absent from the host search
path). `make synth-check` passes with containerised Yosys. A scoped Verilator
filename-warning annotation was added after that synthesis run; it does not
alter the hardware. An arbitrary-binary-input SAT miter also establishes
whole-converter result/error equivalence to the starting converter; directed
four-state helper checks cover their separate simulation policy.

Those gate results precede the registered converter and instruction scoreboard
described below. Current source-bound corpus acceptance is recorded separately
below; whole-core Cyclone V measurements and complete instruction-cycle
qualification remain outstanding. Historical acceptance elsewhere on this page
belongs to the historical source and does not qualify later edits.

### Instruction timing scoreboard and registered conversion

`tests/test_fp_instruction_timing.py` boots real programs through the parallel
link. Its read-only harness, `tb/tb_t805_fp_timing.cpp`, records first final-byte
decode attempt, acceptance, numerical dispatch, CPU retirement and architectural
FP completion. It does not initialise private CPU registers. Reported basic
cycles run from accepted final decode through completion, inclusively. Prefix
and selector-load instructions and the initial fetch are outside this interval;
internal operand-memory service after acceptance remains included. Dependency
waits are reported separately. The fixture uses internal RAM, disabled
self-ticking and `ACCURATE_INSTRUCTION_TIMING=0`. The complete scoreboard runs
with both the DSP default and `FPU_USE_DSP=0`.
It compares measured work rather than adding accurate-mode padding.

Each report keeps INMOS typical and maximum columns separate and marks both
overruns. Existing arithmetic regression ceilings are additional project
checks, not substituted reference limits. To save source hashes, configuration
and measurements outside the checkout, run:

```sh
FP_TIMING_REPORT=/tmp/fp-instruction-timing.json make test-one T=tests.test_fp_instruction_timing
```

This writes the default-mode report to the requested path and the LUT-only
report to `/tmp/fp-instruction-timing.lut.json`.

The registered shared converter measures three cycles for integral rounding,
round/check, format conversion and integer-range checks, five for memory-fed
integer loads, and two for ABS/NOROUND. All tested conversion cases fit the
corresponding INMOS typical budget. Coverage includes both precisions, all four
rounding modes, signed zero, subnormals, halfway and carry boundaries, nonfinite
inputs, no-round shadows, integer loads/stores and following FP dependencies.
`tests/test_fp_convert.py` also runs the independent numerical corpus through
the registered datapath while changing every live input after capture and
checking reset cancellation and one-shot readiness.

The scoreboard exposes the current normal arithmetic costs: add/subtract nine
cycles in either precision, multiply 14/18 cycles and divide 18/23 cycles for
binary32/binary64. Single-precision add/subtract, multiply and divide exceed
their typical reference costs. SQRTLAST takes 64 cycles, exceeding its nine-cycle
maximum; a remainder continuation for `2**70 / 3` takes 98 cycles, exceeding its
36-cycle maximum. Independent integer work during division and the following
FP dependency stall are checked separately. These are measured gaps requiring
further arithmetic work, even though the converter fits its own budgets.

The preparation/packing split adds one cycle to general conversion relative to
the preceding two-cycle implementation. Staying within INMOS budgets does not
alone prove a wall-time improvement over that faster experimental baseline.
For a wholly dependent stream of those conversions, the clock must improve by
at least 50% to offset the extra cycle; real programs also include fetch,
operand loads and independent work. Routed clock and workload measurements
must accompany any overall-performance claim.

A matched simulator workload screen compared the earlier 35.010 MHz tiled
arithmetic source with the shared registered converter. Both used internal RAM,
DSP multiplication and the read-only timing harness above. Each interval starts
at the first target instruction's accepted final decode and ends at a final
dependent `fpdup` retirement; boot and operand initialisation are excluded.
Estimated times multiply measured cycles by the corresponding routed periods,
28.563 and 19.968 ns. Final FP values, tags and error flags match between sources.

| Workload | Earlier cycles | Registered cycles | Earlier estimated time | Registered estimated time |
|---|---:|---:|---:|---:|
| 16 consecutive `fpint` operations on binary32 1.5 | 33 | 49 | 0.943 µs | 0.978 µs |
| 16 widening/narrowing pairs on binary32 1.5 | 112 | 113 | 3.199 µs | 2.256 µs |
| 16 signed integer loads/conversions of `0x7fffffff` | 193 | 193 | 5.513 µs | 3.854 µs |
| 16 `fpint` operations, each followed by `ldc 42; stl 0` | 121 | 121 | 3.456 µs | 2.416 µs |

The dependent integral stream is approximately 3.8% slower than that earlier
experimental best. The other three screens are approximately 29–30% faster.
These small workloads expose the trade-off; they do not establish a universal
no-regression claim. Against the original 28.179 MHz source, the basic conversion
completion interval improves from approximately 71 ns for two cycles to 60 ns
for three. The remaining dependent-stream regression against the faster
experimental source should guide any further completion-path optimisation.

The registered-converter source before multiplier-option consolidation passed `make smoke`, `make test` (1,051 tests,
four Yosys-dependent skips because Yosys is absent from the host search path)
and `make synth-check` with containerised Yosys. The combinational converter
passes arbitrary-binary-input result/error equivalence against the starting
implementation. Source-bound helper/caller proofs, directed X/Z checks and
the registered-input ownership/reset corpus also pass. These checks accompany
the routed Virtex-6 screen; they do not replace full source-bound TVS acceptance
or whole-core Cyclone V qualification.

### Consolidated-source functional acceptance

Fresh complete runs on 1 November 2026 qualify the source with the shared
registered converter and DSP-default `FPU_USE_DSP=1`. They use the five-profile
[reproduction matrix](qualification.md), with no sampling, output masking or
case exclusions:

| Profile | Complete cases | Input packets or snapshots | Result |
|---|---:|---:|---|
| TVS1 T425A stock, accurate timing | 54 | 3,179,360 packets | Byte-exact pass |
| TVS1 T425A accelerated, accurate timing | 54 | 3,179,360 packets | Byte-exact pass |
| TVS1 T805G, FPU enabled | 481 | 4,680,928 packets | Byte-exact pass |
| Ordered TVS2 T425C | 690 | 690 complete 512-byte snapshots | Byte-exact pass |
| Ordered TVS2 T805G, FPU enabled | 690 | 690 complete 512-byte snapshots | Byte-exact pass |

T805G TVS1 includes all 432 numerical FP cases and 1,819,648 FP input packets.
TVS2 exercises integer and memory behaviour with the FPU enabled; it contains
no numerical FP cases. The runs retain the normal 20-clock external tick,
complete inventories, input consumption and persistent TVS2 session ordering.
An independent recheck compared every actual output file directly with its
reference, checked full consumption and ordered-session metadata, and verified
the current source and executable hashes. Both FPU resource modes also pass
the independent numerical fixtures and produce identical results for all
101 instruction-scoreboard measurements. Full external TVS replay here uses
the DSP default; LUT-only coverage is the independent fixture scope.

The capture revision is `b12a7663c629dd16cc02c740e2c6bf7ae0df9c2b` with
uncommitted modifications. The runners record all source and executable hashes;
the following key RTL identities distinguish this tree from that revision:

| File | SHA-256 |
|---|---|
| `rtl/t425/core/t425_core.v` | `adf14d9f7b68c4c8b6f084db90c52f450b6ad5ba2413f9445f998d9134c30589` |
| `rtl/t805/fpu/t805_fp_arith.v` | `4b53fa3f557e1a4c5738955c54332d2ed8afe281126074b15c1ed048fa10e5a6` |
| `rtl/t805/fpu/t805_fp_convert.v` | `f61d8f8e3a43db84a8a42e912c6749dbbd9830904db8a66ffabbca81a28e135f` |

`make smoke`, containerised `make synth-check` and the full regression pass.
The full regression runs 1,059 tests with four host-Yosys-dependent skips.
The first run encountered a Verilator internal thread-pool error while building
the debug-break fixture; both its focused rerun and the subsequent full run
pass without source changes.

Earlier runs failed ISPY ring3 discovery at its former 180-second whole-run
deadline. A controlled replay also times out on the unchanged starting revision
`b12a766`, while the modified source completes the exact three-node map in
179.1 seconds alongside it. Separate replays complete the exact map on both
sources: 170.9 seconds on the starting revision and 169.5 seconds on the modified
source, each taking approximately 17.455 million simulation cycles. These
results identify insufficient host-time margin under contention; they do not
show a discovery regression introduced by the FPU changes. This topology uses
the default disabled FPU gate. The 180-second test watchdog dates from the
original topology harness (`fd8a7c3`); its introduction is not evidence of a
first failing revision.

The topology test now uses a 180-second no-progress watchdog alongside its
unchanged 200-million-cycle execution limit. A deliberately throttled ring3
run completes the exact map in 448.9 seconds; a separate bounded run stops at
exactly 200,000 cycles. Exact topology assertions and simulated-time protocol
deadlines are retained. See [link verification](links.md#ispy-host-link-transport-phase-7f)
for the watchdog policy and evidence.

The functional qualification above does not establish
full INMOS timing compliance, reduced area, universal workload improvement or
whole-core Cyclone V timing.

## Initial T805 FPU controls

`tests/test_t805_fpu.py` checks gate combinations, independent identity selection,
the five removed software-floating helpers, FP_Error controls, and reset/Analyse/
START retention in the golden model. `tests/test_t805_fpu_rtl.py` checks defined
integer-stack results, sticky CPU Error propagation, START retention and rejection
before commit in RTL. `tests/test_t805_plumbing.py` checks runner selection and
rejects replay manifests with a missing or different FPU gate. These are original
fixtures; they establish neither numerical FP correctness nor silicon equivalence.

Use `--t800 --t805-fpu` with `scripts/run_sim.py` and the golden trace runners.
The TVS runners already enable integer extensions and accept `--t805-fpu` directly.
FPU-enabled binaries and their manifests use separate cache identities. FP
packet/result schemas and explicit T805G selection are now implemented in TVS1;
the qualified stack/control subset is described below.

The default-off and enabled FP-control branches are covered by `make lint` and
`make synth-check`. The FPU gate does not change the integer JSONL trace format.
Numerical and concurrency implementation is integrated; full external
acceptance is recorded below. See the
[numerical contract](../design/t805-fpu-numerics.md) for the implemented arithmetic and its limits.

## T805 FPU stack and data movement

The tagged raw stack, single/double loads and stores, indexed loads, zero loads,
duplication/reversal and rounding/error controls passed all 140 applicable T805G
TVS1 cases: 180,480 input packets and 7,280,640 output bytes, compared byte for
byte without masks. This historical milestone covers that subset, including
all rounding variants; it does not include the subsequently integrated
numerical engines or overlap. This result belongs to its historical source
and does not qualify the later integrated numerical engines.

`scripts/run_tvs1.py --reference t805g --t805-fpu` explicitly selects that
reference family; the default remains T425A. Reviewed schemas cover all 14 FP
input geometries. `tests/test_tvs1_fp_schemas.py` checks packet decoding,
raw-bit diagnostics, provenance and rejection of stale inventory files.

Original tests in `tests/test_fpu_state.py`, `tests/test_t805_fpu.py` and
`tests/test_fpu_stack_rtl.py` cover mixed precision tags, NaN payloads, signed
zero, double word order, eight-byte indexed stride and code-alias store refetch.
`tests/test_fpu_memory.py` uses public native-memory ports to delay each word,
checks stable requests and no premature stack/CPU commit, and resets during
the second read or write. A completed first store word survives cancellation.

Single-core `scripts/run_sim.py --top t425_top --t800 --t805-fpu --golden`
automatically compares separate `golden_fp.jsonl` and `rtl_fp.jsonl` streams.
Version 1 records contain `commit` (the zero-based issuing CPU commit index),
`pc`, `op`, `wdesc`, three `{bits, precision}` stack entries, `rounding` and
`error`. Each frame describes live state at FP completion. Later integer CPU
records may precede that completion in time; the frame keeps its original
issue index and owner. The harness queues issue metadata, matches completions
in order, and rejects unmatched, duplicate or inconsistent events. At the CPU
record cap it holds CPU execution through `memory_init_hold_i` while draining
the final FP completion. It also drains outstanding work at scheduler idle.
A missing completion times out and reports unmatched issues. The comparator
rejects missing, malformed, stale or different streams.
START is an explicit cancellation boundary: after recording any valid
same-edge completion, the harness discards metadata for jobs still pending
when the public CPU trace commits START. The following reset edge cancels
those jobs, so they emit no FP completion frame. Bootstrap FP instructions
establish fresh issue metadata. This implemented lifecycle policy is checked
with a division immediately followed by START and safe bootstrap initialisation.
`tests/test_fpu_observation.py` checks delayed and same-cycle completion,
FP-only capture, metadata failures and record-cap draining. Multicore and boot
runners still compare CPU traces only.
The harness and golden CLI also accept `--fp-trace-out` for direct capture.

Yosys process lowering and optimisation remove the FP stack module, rounding,
FP_Error and partial-transfer registers with `INCLUDE_T805_FPU=0`, and retain
them with both extension gates enabled.

The [state contract](../design/t805-fpu-state.md) distinguishes undefined silicon
state from model initialisation and operand policies. The 140-case evidence
establishes its recorded stack/control scope. Subsequent numerical and
concurrency checks have the separate scope below.

## T805 FPU numerical execution and overlap

The integrated instruction inventory includes all 34 FP secondary opcodes and
19 `fpentry` selectors in T805 tables 12.23–12.29. The exact numerical model,
standalone arithmetic/conversion/special-value engines, asynchronous CPU
handoff and auxiliary priority state are implemented. All 432 FP-related
TVS1 T805G cases pass in full: 1,819,648 input packets and 74,821,120 output
bytes, compared byte for byte without masks. This includes all supplied
rounding variants and the high-level INT64 conversion sequences. Every case
consumed its complete input and produced exactly the expected output length.
These results apply to the tested source and reference corpus. The historical
140-case stack and control result remains a separate earlier milestone; the
[FPU acceptance decision](../decisions.md#fpga-implementation) summarises the
later combined qualification.

Synthesis passes with the FPU enabled and disabled. The pure-model smoke
suite passes 232 tests, and the expanded focused suite passes 74 tests. The full repository regression passes 744 tests without skips.

To repeat the FP-only acceptance from the repository root, select the reviewed
FP schemas explicitly. Replace the external corpus path:

```bash
python3 - /path/to/brustle-tvs <<'PY'
from pathlib import Path
import sys
from scripts.run_tvs1 import inventory, main

corpus = Path(sys.argv[1]).resolve()
cases = [case['name'] for case in inventory(corpus, 't805g') if case['schema']]
raise SystemExit(main([
    '--tvs-dir', str(corpus), '--reference', 't805g', '--t805-fpu',
    '--device-id', 'T805G', '--output-dir', 'sim/build/tvs1-fpu-complete',
    '--cases', *cases,
]))
PY
```

The default sample size is zero, so this command runs every packet.

Original tests distinguish several scopes:

| Checks | Evidence scope |
|---|---|
| `tests/test_fp_ieee.py` | Exact integer encoding and rounding checked with independent rational/adjacent-value expectations |
| `tests/test_fp_ops.py` and `tests/test_fp_execution.py` | Scalar numerical policies, architectural stack effects and prescribed sequence handling |
| `tests/test_fp_arith.py`, `tests/test_fp_convert.py`, `tests/test_fp_special.py` | Standalone RTL numerical engines, transaction completion and explicit special encodings |
| `tests/test_fp_predicates.py` and `tests/test_fp_numeric_rtl.py` | Real CPU commit/write traces and separate FP frames for original instruction fixtures |
| `tests/test_fp_interrupt.py` | ACWG Figure 7.3 ordering: Event request during a blocked second division; both divisions complete before high-priority FP activation; auxiliary restoration |
| `tests/test_fp_overlap.py` | Public-port binary32/binary64 division; integer commits including a store before completion; interlock before the following FP store; exact stored result |
| `tests/test_fp_preemption.py` and `tests/test_fp_preemption_rtl.py` | Saved low context, high-to-high dispatch, FP flags/tags, hidden no-round precision, sequence continuation and actual timer wakeup |
| `tests/test_fp_activation_rtl.py` | Parked high-priority process activated by public Event pins or delayed Link0 input, with restoration of the computing low FP bank |
| `tests/test_fp_lifecycle.py` | Analyse halt during division, completion without further CPU commits, reset cancellation, retained architectural FP state and subsequent engine reuse |
| `tests/test_fpu_observation.py` | Unchanged version 1 schema, delayed completion ownership, FIFO matching, missing/duplicate metadata failures, START cancellation and draining at the CPU record cap |

These tests use authored fixtures and do not require external reference bytes.
The overlap fixture monitors only public load, CPU trace, FP issue/completion,
state and write ports. It requires at least two independent integer commits,
including STNL, before division completion; a design that blocks the CPU for
the whole division fails. Final CPU/FP values alone would not establish that
progress property.

The observer exposes stored-format bits and tags. A no-round single-length
value can carry a hidden 53-bit significand until arithmetic consumes it;
version 1 does not expose that shadow. Follow-up numerical results and priority
save/restore fixtures test preservation of the hidden value. Whole-frame
agreement therefore complements numerical follow-up checks rather than
replacing them.

Scheduler activation and restore wait conservatively until pending numerical
work completes. Focused tests check the resulting state and observable
progress, not cycle-identical T805 interrupt timing. Ordinary switching shares
FP_Error and does not save a per-process FP stack. Reset/START discard saved
auxiliary ownership while retaining the live bank under the implemented warm
lifecycle policy. Physical Reset/Analyse during an in-flight operation remains
subject to the [reference limits](../design/t805-fpu-numerics.md#scheduling-interrupt-state-and-lifecycle-limits).

Numerical acceptance, CPU/FPU
progress, priority state restoration, instruction-cycle timing and physical
T805 compatibility remain separately stated claims. The
[numerical contract](../design/t805-fpu-numerics.md) records the observed NaN,
floor-store and no-round conventions without turning them into general IEEE
requirements.

## FPU helper implementation qualification

The helper assessment separated binary function proofs, numerical/cycle
comparisons, four-state simulation and vendor unit measurements. Existing
`tests.test_fp_convert` and `tests.test_fp_arith` check exact numerical results. The standalone arithmetic
comparison retained all 65,160 transactions and matched results, error/quotient
outputs and completion-cycle counts.

The manual Icarus command below compiles actual current modules, checks X/Z
against independent legacy references, and requires non-vacuous mismatches
from freshly synthesis-preprocessed negative controls:

```sh
python3 tests/fixtures/fp-helper-xz/check.py
```

The directed run checks 112,646 range and 36,164 jam vectors. It preserves the
original unknown-input behaviour; it is not exhaustive four-state equivalence.
With Yosys on PATH, reproduce the exhaustive binary helper proofs against the
actual current helper bodies and independent wide-math references:

```sh
python3 tests/fixtures/fp-helper-xz/prove_binary.py
```

The binary helper proofs cover arbitrary significands/exponents/sign at actual
bound positions 31/63, and arbitrary 128-bit data/signed 15-bit shift amounts.
Full CPU/FPU regression separately covers memory, ownership and preemption.

Standalone enabled-unit XST arithmetic LUTs change from 6,656 to 5,943 and
converter LUTs from 4,023 to 3,437. Registers are unchanged. Arithmetic's
estimated period remains 16.277 ns; converter combinational delay changes
from 40.296 to 41.361 ns. Quartus maps arithmetic from 8,477 to 7,222 LEs and
converter from 3,755 to 3,403 LEs, without a fit/timing run. These unit savings
are not an integrated-core resource or routed-clock claim. Prior external
reference-packet results remain pinned to their original source; later
combined integration received a fresh full packet replay. See the
[FPGA implementation decision](../decisions.md#fpga-implementation) for the
adoption boundary.
