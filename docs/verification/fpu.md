# FPU validation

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
