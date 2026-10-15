# T805 FPU implementation plan

Assessment date: 14 October 2026; integration update: 15 October 2026.
All 34 FP secondary opcodes and 19 entry selectors are implemented, including
exact numerical models, arithmetic/conversion engines, comparisons,
square-root/remainder sequences, asynchronous CPU progress and auxiliary
priority-state preservation. TVS1 explicitly selects T805G and uses reviewed
FP schemas. The earlier 140-case stack/control qualification remains a
separate milestone. All 432 FP-related cases pass in full, and synthesis passes;
the full repository regression passes 744 tests without skips. See the
[state contract](t805-fpu-state.md), [numerical contract](t805-fpu-numerics.md)
and [verification scopes](../verification.md#t805-fpu-numerical-execution-and-overlap).
Complete T805 compatibility also requires qualification of device-specific
interrupt timing, memory/services, links and interrupted MOVE behaviour.

The [device identity and diagnostic investigation](device-identity.md) precedes
FP implementation. `DEVICE_ID` is independently configurable and symbolic
identity names select reported values, without emulating a silicon stepping.
Unmodified Inmos FTEST contains internal microword tests that this instruction
FSM cannot execute; review its architectural subsets separately. Use TVS1 for
numerical acceptance and original fixtures for state and concurrency.

The [identity policy](device-identity.md#recommended-identity-policy) prefers
generic T32 (`0xFFFFFFC4`), conditional on bootloader and FPU/toolset
qualification. The secondary recommendation is the highest allocated family
ID: 9 without an FPU, 19 with an FPU. Neither value claims a manufactured J
stepping. Keep IDs 2 and 16 for T425C/T805G reference qualification.

## Current implementation and feature gaps

The implementation spans `tools/tp_isa.py`, `tools/golden.py`,
`rtl/t425/core/t425_core.v`, the three public wrappers, `scripts/run_sim.py`,
`scripts/run_tvs1.py` and `tb/tb_tvs1.cpp`. Qualification results and their
scope are reported in [Verification](../verification.md).

| Feature | Current status | Required T805 work |
|---|---|---|
| Additional integer operations | `INCLUDE_T800_OPS=0` by default; implements `dup`, four `move2d*` operations, `crcword`, `crcbyte`, `bitcnt`, `bitrevword`, `bitrevnbits`, `wsubdb` | Enable all 11 when `INCLUDE_T805_FPU=1` and qualify against T805 references |
| Device identity | Core/model, public wrappers/FuseSoC, simulation tops and ordinary/TVS runners expose `DEVICE_ID` with symbolic names | Qualify generic T32 with FPU-aware tools; retain family fallback and explicit oracle IDs |
| Opcode availability | Shared gated Python inventory and T805 exclusions implemented | Apply the same inventory to assembler, model, RTL tests and runners |
| FP stack and execution | Tagged stack, full numerical inventory, binary32/binary64 engines and selector dispatch integrated | Preserve full 432-case acceptance and final gates |
| FP errors | Numerical cause handling and sticky controls implemented; default T425 `fptesterr` pushes true | Preserve numerical exception acceptance |
| CPU/FPU concurrency | Single outstanding job; integer progress, FP interlocks and auxiliary priority context integrated | Preserve trigger/lifecycle coverage; qualify timing separately |
| FP observation | Version 1 completion frames retain issuing CPU commit/PC/opcode/owner; protocol queue and cap drain implemented | Preserve schema and delayed ownership regressions |
| Interrupted MOVE | Existing byte checkpoints and selected word-transfer optimisations | Audit T805 word-boundary interruption and repeated last-word write |
| Timing and physical interfaces | T425-oriented implementations and partial timing evidence | Audit T805 services, memory configuration, links and cycle tables; qualify separately |

Sources: [SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805),
sections 3, 4, 6, 8 and 12, and
[Inmos (1988)](../reference.md#inmos-acwg). The existing shared memory geometry
(4 KiB default, little-endian, MemStart `0x80000070`) is consistent with T805
section 5. It does not prove external pin or timing compatibility.

`INCLUDE_T805_FPU=1` must exclude the T400/T425-only `unpacksn`, `postnormsn`,
`roundsn`, `ldinf` and `cflerr` handlers listed in T805 section 12.10. Preserve
those handlers for the default T425. Integer `fmul` remains a separate operation
from hardware `fpmul`. Debug breakpoint opcode ordering also needs a primary
reference cross-check before claiming complete T805 compatibility.

## Parameter and module contract

`INCLUDE_T805_FPU=0` preserves T425 decode and error semantics. Enabling it
selects T805 instruction exclusions and FPU control semantics and requires
`INCLUDE_T800_OPS=1`. The integer extension gate remains independently usable
without the FPU. Reject an enabled FPU with the integer extension disabled during
model/runner setup and RTL elaboration checks. `DEVICE_ID` remains independent:
it reports identity without selecting instruction behaviour, and no identity-family
validation constrains either gate. There is no separate device-profile or hybrid
mode parameter.

The gate propagates through `t425_core`, `t425_top`, `t425_hw`,
`t425_memory_top`, simulation tops, `scripts/run_sim.py`, the external TVS
runner, `scripts/rtl_sources.py` and `rtl/t425/t425.core`. Constant gates and
generate branches let the disabled build remove FP hardware and retain T425 decode,
error semantics and trace format. FP engines live under `rtl/t805/fpu/`;
existing core and wrapper names remain in use.

The integrated portable datapath accepts one outstanding FP operation and
captures its PC, opcode and process owner. CPU-controlled loads and stores
use the existing memory path, including variable response latency, word order,
partial-transfer registers and code-alias invalidation. Pure numerical work
releases the CPU after issue; subsequent FP instructions synchronise with the
pending job. CPU-visible FP results remain blocking. There is no autonomous FP
DMA master (SGS-Thomson Microelectronics, 1996b, section 3).

Scheduler activation and restore conservatively wait for outstanding work
before copying or restoring the internal auxiliary bank. That bank includes
all tagged values, no-round shadows, rounding, FP_Error and sequence context.
This preserves ownership and required results without claiming cycle-identical
T805 interrupt timing. The observer records completion separately from issue,
using the unchanged version 1 schema and the issuing CPU commit index.

## Instruction inventory and numerical specification

All families below are implemented. A read-only inventory audit found no
missing secondary opcode or selector against T805 tables 12.23–12.29 and ACWG
appendix G:

| Group | Instruction families |
|---|---|
| Loads/stores | `fpldnlsn/db`, indexed variants, zero loads, `fpstnlsn/db`, `fpstnli32`, load-and-add/multiply single/double |
| Stack/entry | `fpdup`, `fprev`, `fpentry` |
| Error and comparison | `fpchkerror`, T805 `fptesterr`, set/clear error selectors, `fpgt`, `fpeq`, `fpordered`, `fpnan`, `fpnotfinite`, int32/int64 range checks |
| Conversion | int32 to real32/64, bit32 to real64, real to int32, `fpint`, real32/64 width conversion, `fpunoround` |
| Arithmetic | add/subtract/multiply/divide, exponent scaling, multiply/divide by two, absolute value |
| Iterative sequences | remainder first/step and square-root first/step/last |
| Rounding controls | nearest, zero, positive and minus |

The [state contract](t805-fpu-state.md) and
[numerical contract](t805-fpu-numerics.md) record stack effects, tags, memory,
rounding, errors, synchronisation and reference limits. The scanned ACWG pages
were reviewed directly with the published errata, including indexed double
stride and the removed `fpstnli32` range precondition. Observed floor-store and
no-round precision policies are qualified separately from published errata.

### Verified error and rounding controls

[Inmos (1988)](../reference.md#inmos-acwg), appendix G, sections G.3–G.4,
pages 150, 152–153 and 157, specifies these controls. The secondary opcode is
the operand of `opr`; a selector is loaded into integer A before `fpentry`
(secondary `0xab`). `fpentry` consumes the selector: `A' = B`, `B' = C`,
`C' = undefined`. The controls preserve the FP stack.

| Instruction | Secondary opcode or `fpentry` selector | State effect |
|---|---|---|
| `fptesterr` | Secondary `0x9c` | Push true if FP_Error was clear, otherwise false; clear FP_Error; set rounding to nearest |
| `fpchkerr` (`fpchkerror`) | Secondary `0x83` | CPU Error becomes CPU Error OR FP_Error; preserve FP_Error and integer stack; set rounding to nearest |
| `fpuseterr` | Selector `0x23` | Set FP_Error; preserve CPU Error; set rounding to nearest |
| `fpuclrerr` | Selector `0x9c` | Clear FP_Error; preserve CPU Error; set rounding to nearest |
| `fpurn` | Selector `0x22` | Set rounding to nearest |
| `fpurz` | Selector `0x06` | Set rounding to zero |
| `fpurp` | Selector `0x04` | Set rounding to positive infinity |
| `fpurm` | Selector `0x05` | Set rounding to negative infinity |

`fptesterr` shifts the old integer A into B and B into C. Rounding controls
preserve both error flags. The error-control encodings agree with
[SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805),
tables 12.25–12.26. In particular, clear-error selector `0x9c` is confirmed by
the ACWG specification on page 157. The external TVS1 program
`one/tbo/fpuclrerr___sn.tbo` supplies supporting evidence: bytes at zero-based
offset 44 are `29 4c 2a fb`, encoding `ldc 0x9c; fpentry`. This inspection
establishes the encoded selector; it is not an execution qualification result.
The selector encoding is asserted by `tests/test_tp_isa.py` and exercised by
`tests/test_t805_fpu.py` and `tests/test_t805_fpu_rtl.py`. There is no verified
selector discrepancy to publish as an erratum.

[Inmos (1988)](../reference.md#inmos-acwg), section 9.2, page 73, states that
the FPU is not initialised in any way on power-up or reset, explicitly naming
FP_Error and FA/FB/FC. Software must initialise FP_Error and rounding before
relying on their values. Any deterministic construction values are implementation
policy, not guaranteed silicon reset values. The implemented warm-reset
policy retains live FP controls and cancels outstanding numerical jobs while
dropping auxiliary ownership. Preservation through software START follows from its specified
integer/status/bootstrap assignments and the CPU/FPU independence rule; this is
an inference from [Harriman (1988)](../reference.md#harriman), sections 2 and 6,
and [Inmos (1988)](../reference.md#inmos-acwg), section G.2. The examined
references state no separate FP_Error reset action for Analyse and do not
establish an exact in-flight numerical-result guarantee.

`tools/fpu.py` holds tagged and auxiliary state; `tools/fp_ieee.py` and
`tools/fp_ops.py` implement exact finite arithmetic and explicit special-value
policies using integers and rational values. Focused tests cover signed zero,
ties, subnormals, overflow, NaN payloads, conversion bounds, prescribed
sequences and priority restoration. Remaining work is qualification and the
explicit device-level gaps, rather than unimplemented numerical families.

## TVS inventory and validation scope

The supplied external tree was inspected at `/workspace/brustle-tvs`. The
following is an inventory of available files, not an execution result. The
suite's `README` describes TVS1 as streamed arithmetic/FPU validation and TVS2
as memory-impact validation. Preserve external programs, inputs and references
outside version control; save original metadata and hashes in generated reports.

| Corpus | Observed inventory | Acceptance use |
|---|---|---|
| TVS1 `one/ref/t805g.cmd` | 481 manifest cases; 432 FP-related cases: 392 `fp`-prefixed and 40 high-level conversion programs; all FP files present, reference sizes match, 74,821,120 FP reference bytes | Numerical, conversion, load/store, stack and error results |
| TVS2 `two/ref/T805G` | 690 reference files, 353,280 bytes; no FP-prefixed references or boot programs | Integer memory/register impact with both extension gates enabled |

Most TVS1 FP operations have single/double and default/RN/RZ/RP/RM variants.
The memory/conversion families have five rounding variants; remainder has only
default single/double cases. High-level conversions include int64 and real-to-
int64 sequences; these program names do not imply native int64 FP opcodes.
Fourteen input files have different geometries, ranging from 512 to 1,048,576
bytes. Decode their packet fields and output records before sampling them.

The package labels references T805G and describes silicon capture. It does not
include machine-readable capture provenance. Record that limitation; do not
claim all silicon revisions or all operand domains are covered.

`scripts/run_tvs1.py` implements explicit reference selection while retaining
T425A defaults. Reviewed per-case schemas supply FP packet geometry and field
diagnostics; strict geometry and provenance checks reject stale inputs or
simulators. The runner reuses the boot/input/output link transport in
`tb/tb_tvs1.cpp` and compares every output byte without masks. Missing cases,
short output, timeouts and incomplete input consumption fail. Sampled runs
are development checks; full acceptance runs every selected packet and case.

The implemented `scripts/run_tvs2.py` and `tb/tb_tvs2.cpp` provide ordered
prefill/reset/load/START/peek sequencing. TVS2 fills 128 words from `0x80000000` with
zero or `0xffffffff`, boots a program and dumps 512 bytes. Model low-page
registers through real poke/peek semantics, not a RAM-only approximation.
Handle Analyse and halt-error recovery explicitly. The external command file's
`..\\tbo\\tbo\\` glob differs from the supplied layout; resolve and report that
packaging discrepancy without changing reference files. Inventory matching
program/reference pairs and report omissions before claiming full coverage.

TVS2 has no available FP corpus. Original state, memory, sequence, overlap,
priority-activation and lifecycle fixtures supplement TVS1; their assertions
are described in [Verification](../verification.md#t805-fpu-numerical-execution-and-overlap).
The external corpora themselves do not establish FP concurrency or cycle
accuracy. Identical outputs across rounding variants establish agreement for
those supplied vectors.

## Implementation order and acceptance

TVS2 integration and corrections are complete. The production
ordered lifecycle now passes all 690 T425C and all 690 T805G integer snapshots;
see the [qualification evidence](../investigations/tvs2-qualification.md). FPU
gate plumbing, tagged raw stack/data movement, rounding/error controls and
FP completion observations are implemented. Numerical execution and concurrency
are now integrated and all 432 FP cases pass in full. The full repository regression passes 744 tests without skips. Device identity preparation adds symbolic
constants and completes ordinary runner plumbing; revision-dependent behaviour
remains a separate reference and qualification task.

The initial control milestone passes 185 smoke tests and all 623 regression
checks without skips, plus synthesis and strict documentation builds. Original
RTL fixtures verify error controls, START retention and rejection of removed
instructions before commit. Yosys inspection after process lowering and optimisation
finds no FP_Error state with the gate disabled and a driven flip-flop when enabled.
These checks do not establish numerical FPU or complete T805 equivalence.

1. **Gate and oracle preparation (implemented; tool/identity qualification remains).**
   Shared inventory, gates, identity aliases and TVS schemas are present.
   Preserve loader selection and classify T805/T425 differences before changing
   identity defaults. Dynamic tool capability discovery is separate work.
2. **Numerical model and observation (implemented).**
   Exact numerical state and version 1 completion frames are present. Keep one
   CPU record per committed instruction and no scheduler-only CPU records.
   Preserve delayed issue-index ownership, queue failures and cap-drain tests.
3. **Gated state and data movement (qualified milestone, 15 October 2026).**
   The earlier implementation passed all 140 stack/control T805G cases.
   Native-memory fixtures cover delayed responses and second-word reset.
   Recheck default-off removal and enabled synthesis after numerical changes.
4. **Numerical RTL (full corpus qualified, 15 October 2026).**
   Comparisons, conversions, add/subtract, multiply/divide, scaling and
   remainder/square-root sequences pass all 432 FP-related TVS1 cases. Preserve
   the tracked source/configuration/result hashes and final gates. Measure
   binary64 area before promising existing multicore capacity.
5. **Concurrency and scheduling (implemented; focused qualification).**
   Public-port fixtures check integer progress during division and FP-store
   interlocking. Model/RTL fixtures check complete low-context restoration,
   high-to-high bank retention, hidden no-round precision and sequences.
   Scheduler waits are conservative. Original fixtures cover software-run,
   timer, Link0 and Event activation, two-division interrupt ordering, lifecycle
   cancellation and memory stalls. Preserve those regressions;
   physical in-flight Reset/Analyse guarantees remain reference-limited.
6. **T805 device qualification (open).**
   Preserve complete numerical acceptance separately from device compatibility.
   Run applicable TVS2 T805G references with both gates, and add discriminating
   interrupted-MOVE tests for word boundaries, saved pointers and repeated
   writes. Audit services, memory configuration, links, breakpoints and T805
   timing tables. Record unresolved interpretations separately from defects.

Each executable phase requires `make smoke`, `make test` and `make synth-check`
before commit, plus its focused TVS acceptance and strict documentation build.
Update architecture, verification, HDL parameter documentation and this plan
with each phase. Publish verified discrepancies in `docs/reference-errata.md`
with tracked discriminating evidence. Instruction results, concurrency, timing
and physical compatibility remain separately reported qualification scopes.
