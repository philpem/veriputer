# Historical FPU qualification

These are historical, source-specific measurements. They do not qualify the
current checkout or a different configuration. Local experiment archives were
retired; use fresh source snapshots and tool runs for new measurements.

## FPU arithmetic datapath qualification

Original PR24 source and capture; the following outcomes are historical.

The original PR24 assessment separated Dispatch operand selection, rounding-decision proofs, finite numerical and completion-cycle comparisons, and matched vendor measurements. The manual
fixtures extract the actual current RTL and validate caller/type bindings.
Independent references retain the original procedural arithmetic. Parser
negatives and arithmetic mutants check that the comparisons are non-vacuous.

With Icarus Verilog and `vvp` on PATH, run the directed four-state checks:

```sh
python3 tests/fixtures/fpu-datapath/check.py
```

With Yosys on PATH, prove the hardware-view binary leaf comparisons:

```sh
python3 tests/fixtures/fpu-datapath/prove_binary.py
```

Both commands accept `--output-dir` for a fresh directory outside the checkout;
the default uses a temporary directory. They check combinational leaves, with
arbitrary aligned 128-bit operands and signed exponents for Dispatch, and
arbitrary 128-bit work/control inputs for the rounding decision. They do not
prove sequential or whole-core equivalence. Directed X/Z checks preserve the
original unknown-input behaviour without claiming exhaustive four-state proof.

The unchanged arithmetic fixture checks 65,160 transactions against the exact
numerical oracle. A separate baseline/candidate comparison also matches every
result, error, quotient and completion-cycle field. Capture, busy/done and
reset-cancellation checks remain enabled.

Matched standalone XST runs of the arithmetic unit on XC7Z010CLG400-1 change
from 5,943 to 5,833 LUTs, retaining 1,441 registers; estimated period changes
from 16.277 to 15.839 ns. Quartus analysis/synthesis for EP2C35F484C8 changes
7,222 to 7,083 LEs, retaining 1,449 registers. Standalone XST's 116 warnings
are unchanged; Quartus has 11 warnings instead of 14, removing three
signed-shift diagnostics without adding warnings.

One matched FPU-enabled Artix-100T integration uses the parallel C012/B008-style
benchmark with 4 KB RAM, default integer algorithms/timing and no external
memory. It changes 39,141 to 39,037 LUTs, retaining 8,991 registers and one
RAMB36. Its estimated period remains 71.856 ns. The standalone timing gain
does not establish a faster complete core: the integrated worst path passes
through the general converter into store data. These are synthesis estimates;
no routed timing or board-fit result is claimed. FPU-disabled area is separate.
Integrated XST warnings change from 1,166 to 1,198: 32 additional constant-zero
trimming messages for disabled `trace_a_o` bits, and four existing observation
nodes moving between the same trimming categories. No new warning class appears.

A same-Artix control with only the FPU gate disabled gives 31.697 ns, compared
with 71.856 ns enabled. Device ID 16, core revision and other settings remain
fixed in this control. Earlier approximately 23 ns T425 estimates used a Zynq
part and another core revision; they are not a before/after comparison here.

Final local qualification passes all 372 smoke checks, all 1,013 regression
tests with no skips, and all 19 generic synthesis profiles. The full regression
took 660.308 seconds. Qualification uses a short ZFS scratch `TMPDIR` for
Unix-socket tests: the first full attempt had 31 socket-path-length errors with
a deeply nested directory. Shortening that path repaired the environment;
all 16 transport-module tests and the complete regression then passed on the
same 525 frozen source/proof inputs without assertion or deadline changes.

The source-specific TVS1 stock/fast/full T805G and ordered TVS2 pipeline for
both identities completed with exit status zero. Independent acceptance
verification confirms the inventories, complete consumption, byte-exact unmasked
outputs, configurations, simulator binaries and the 3,929-file corpus. TVS1
stock/fast each pass 54 cases and 3,179,360 packets; T805G passes 481 cases and
4,680,928 packets, including 432 FP cases. Ordered TVS2 passes 690 cases for
each identity. Earlier integration packet results apply to their own source hashes
and are not transferred to this changed implementation.

The initial converter-parts and rejected fixed-store probes have separate
source identities. The fixed-store prototype measured 39,789 LUTs and
73.121 ns on the same integrated profile and was rejected. The converter's
initial 38,116-LUT result is superseded by the final source and its fresh
[qualification](qualification.md#current-fpu-only-integration-acceptance); neither probe supplies acceptance for that source.

## Converter-parts qualification

Original PR25 source and capture; the following outcomes are historical.

The final converter assessment used source
`401995c8a9cb1e0cfb817276822844d1bf495edd051148d4dd5f9a4b0f113c1a`
and its arithmetic parent, PR #24 at `bd66ca98`. The optional manual fixtures
extract the current helper, raw-source unpack expressions and actual caller
bindings, using independent legacy extraction as the oracle:

```sh
python3 tests/fixtures/fpu-converter-parts/check.py
python3 tests/fixtures/fpu-converter-parts/prove_binary.py
```

The first requires Icarus Verilog and `vvp`; the second requires Yosys. Both
accept a fresh `--output-dir` outside the checkout or use a temporary directory
honouring `TMPDIR`. They add no default unittest dependency or skip.

The hardware-view proof compares all 66 rounded-data/guard/sticky bits for
arbitrary unsigned 64-bit values and every positive signed 32-bit count,
including 64 and larger counts. An actual-unpack proof establishes exponent
bounds `[-1074, 972]`, excluding `INT_MIN`, for unrestricted raw visible and
shadow data, source tags and operation values. The first caller's negation
is positive and at most 1074; the second retains its literal positive-count
guard. No finite-value or normal-number assumption is required. Eight
parser/type/caller negatives reject, and wrong count-64 and shift-offset
mutants produce completed SAT counterexamples.

Directed case-equality simulation passes 36,479 vectors: 144 positive binary,
45 nonpositive private simulation-only and 36,290 containing X/Z. Removing
the simulation fallback produces mismatches. These are helper/caller proofs
and directed unknown-input tests, rather than exhaustive four-state or
whole-converter formal equivalence. Nonpositive private calls have no
hardware-equivalence claim. Eight focused numerical tests compare all 39,842
transactions against the exact oracle and unchanged baseline, including full
64-bit results and error outputs.

| Matched profile | Arithmetic parent | Converter change |
| --- | ---: | ---: |
| Standalone XST converter LUTs | 3,437 | 2,574 |
| Standalone XST registers | 0 | 0 |
| Standalone maximum combinational delay | 41.361 ns | 42.281 ns |
| Standalone Quartus converter LEs | 3,403 | 3,190 |
| Standalone Quartus registers | 0 | 0 |
| FPU-enabled Artix-100T integration LUTs | 39,037 | 38,134 |
| Integrated registers / RAMB36 | 8,991 / 1 | 8,991 / 1 |
| Integrated estimated period | 71.856 ns | 70.528 ns |

Standalone XST targets XC7Z010CLG400-1; Quartus analysis/synthesis targets
EP2C35F484C8. The integrated XC7A100TCSG324-1 pair keeps the same core,
arithmetic source and parallel C012/B008-style wrapper, 4 KB RAM, no external
memory, FPU enabled, default integer algorithms and accurate instruction
timing. The unit's combinational delay increases despite its area reduction;
the integrated estimate improves on this matched profile. The final source
saves 903 integrated LUTs. The earlier 38,116-LUT converter probe is superseded.
These are synthesis estimates, with no routed-clock, Vivado, physical-fit or
FPU-disabled additive-saving claim.

Standalone XST has zero warnings before and after. Quartus warnings fall from
12 to 10, removing two signed-shift diagnostics without adding warnings.
Integrated XST warnings fall from 1,198 to 1,166: 32 disabled `trace_a_o`
constant-zero trimming messages disappear, while four existing write/trace
observation nodes move between the same trimming categories. No new warning
class appears.

Fresh qualification on 531 frozen source/proof inputs passes all 372 smoke
checks, all 1,013 full-regression tests without skips in 2,421.486 seconds,
and all 19 generic synthesis profiles. An earlier syntax/lint attempt failed
because simulation-local names shadowed module registers. The final source
renames those locals and completes every required gate.

Independent acceptance verification confirms all five fresh TVS profiles:
T425A stock and fast each pass 54 cases and 3,179,360 packets; T805G passes
481 cases and 4,680,928 packets, including 432 FP cases and 1,819,648 packets.
Ordered TVS2 passes 690 complete 512-byte snapshots per identity for T425C
and FPU-enabled T805G. Outputs are byte-exact and unmasked. The verifier
checks distinct complete inventories, consumption, output hashes, simulator
binaries/configurations, all 531 frozen inputs and 3,929 corpus files.
The capture revision is the arithmetic parent with `source_dirty=true`:
the frozen hashes identify the converter source tested before its commit.
No arithmetic-parent packet acceptance is transferred to this implementation.
The outcomes above belong to the stated source and measurement profiles.

