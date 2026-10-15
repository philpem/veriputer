# T805 FPU implementation plan

Assessment date: 14 October 2026; control-reference update: 15 October 2026.
FPU gate plumbing, opcode inventory, error and rounding controls, tagged stack,
raw data movement and separate FP commit observations are implemented. TVS1
selects T805G explicitly and has reviewed FP packet schemas. All 140 applicable
stack/control cases pass in full. Arithmetic, conversions and CPU/FPU concurrency
have not started. See the [state contract](t805-fpu-state.md) and
[qualification evidence](../verification.md#t805-fpu-stack-and-data-movement). Preserve the default T425
configuration and add hardware floating point behind `INCLUDE_T805_FPU`. Complete
T805 compatibility also requires scheduler integration and qualification of
device-specific behaviour.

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
| FP stack and execution | Tagged stack, raw movement and rounding/error selectors implemented; numerical execution absent | Three tagged 64-bit stack entries, binary32/binary64 arithmetic and selector dispatch |
| FP errors | Initial gated error controls implemented; default T425 `fptesterr` pushes true | Qualify numerical FP_Error rules |
| CPU/FPU concurrency | Absent | Asynchronous issue/completion, synchronisation and priority save/restore |
| FP observation | Version 1 FP post-commit observations for blocking execution | Extend to asynchronous issue/completion and save/restore events |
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

Propagate the new gate through `t425_core`, `t425_top`, `t425_hw`,
`t425_memory_top`, simulation tops, `scripts/run_sim.py`, the external TVS
runner, `scripts/rtl_sources.py` and `rtl/t425/t425.core`. Use constant gates and generate branches
so the disabled build removes FP hardware and retains current T425 decode,
error semantics and trace format. Keep existing module names and core FSM.
Place new hardware under a proposed `rtl/t805/fpu/` inventory; no directory
migration is needed.

Start with a portable iterative datapath and a single outstanding FP operation.
Define issue-valid/ready, operation/selector, operands and tags, completion-valid,
result/tags and exception updates. CPU-controlled loads and stores use the
existing CPU memory path, including byte enables and variable response latency.
Do not introduce an autonomous FP DMA master: T805 section 3 places all FP
memory communication under CPU control. Specify double-word order, partial
transfer state, code-alias invalidation and outstanding response ownership.

The initial numerical bring-up may stall the CPU until FP completion. That is
an intermediate implementation milestone. Final acceptance requires integer
address calculation to overlap FP execution, interlocks at synchronisation
points and correct completion ownership when a process changes.

## Instruction inventory and numerical specification

Stack/data movement and rounding/error controls are implemented. Numerical
families remain unimplemented. T805 tables 12.23–12.29 identify:

| Group | Instruction families |
|---|---|
| Loads/stores | `fpldnlsn/db`, indexed variants, zero loads, `fpstnlsn/db`, `fpstnli32`, load-and-add/multiply single/double |
| Stack/entry | `fpdup`, `fprev`, `fpentry` |
| Error and comparison | `fpchkerror`, T805 `fptesterr`, set/clear error selectors, `fpgt`, `fpeq`, `fpordered`, `fpnan`, `fpnotfinite`, int32/int64 range checks |
| Conversion | int32 to real32/64, bit32 to real64, real to int32, `fpint`, real32/64 width conversion, `fpunoround` |
| Arithmetic | add/subtract/multiply/divide, exponent scaling, multiply/divide by two, absolute value |
| Iterative sequences | remainder first/step and square-root first/step/last |
| Rounding controls | nearest, zero, positive and minus |

Create a per-opcode and per-selector table recording integer and FP stack
effects, precision tags, memory accesses, rounding-mode lifetime, FP_Error,
synchronisation and intermediate state. Read the scanned ACWG pages directly
or use reviewed OCR; its local PDF does not yield searchable instruction text.
Apply the ACWG errata, including the corrected `fpstnli32` specification.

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
policy, not guaranteed silicon reset values; warm reset must preserve the FP
controls. Preservation through software START follows from its specified
integer/status/bootstrap assignments and the CPU/FPU independence rule; this is
an inference from [Harriman (1988)](../reference.md#harriman), sections 2 and 6,
and [Inmos (1988)](../reference.md#inmos-acwg), section G.2. Preserve FP controls
through the Analyse/bootstrap lifecycle as well; the examined references do not
state a separate FP_Error reset action for Analyse.

The remaining specification work covers numerical operations, precision tags,
rounding lifetime for each operation, exceptional operands and scheduler state.

Implement a proposed `tools/fpu.py` executable specification using integer bit
patterns and exact arithmetic, with explicit rounding. Host floats are
insufficient for target NaN, subnormal and conversion behaviour. Cover signed
zero, ties, overflow, underflow, infinities, NaNs, mixed precision, conversion
bounds and iterative sequence state. FP_Error is not a generic aggregation of
IEEE exception flags: derive the exact per-operation rules, including which
operations react to infinite/NaN inputs, from section 12.6 and the ACWG.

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

Extend `scripts/run_tvs1.py` with explicit reference selection while retaining
T425A defaults. Its current 12-byte input assumption (16 for `postnormsn`) and
16-byte integer-result diagnostics cannot decode FP cases. Add an original
per-case schema, strict geometry checks, FP-aware diagnostics and configuration
hashes. Reuse the boot/input/output link transport in `tb/tb_tvs1.cpp`.
Compare every output byte without masks; missing cases, short output, timeouts
and incomplete input consumption fail. Sampled runs are development checks;
full acceptance runs every selected packet and every FP case.

The implemented `scripts/run_tvs2.py` and `tb/tb_tvs2.cpp` provide ordered
prefill/reset/load/START/peek sequencing. TVS2 fills 128 words from `0x80000000` with
zero or `0xffffffff`, boots a program and dumps 512 bytes. Model low-page
registers through real poke/peek semantics, not a RAM-only approximation.
Handle Analyse and halt-error recovery explicitly. The external command file's
`..\\tbo\\tbo\\` glob differs from the supplied layout; resolve and report that
packaging discrepancy without changing reference files. Inventory matching
program/reference pairs and report omissions before claiming full coverage.

TVS2 has no available FP corpus. Add original FP state/memory fixtures for
mixed sequences, intermediate square-root/remainder states, stalled transfers,
reset/Analyse, CPU overlap and preemption. These supplement TVS; they are not
silicon-reference results. Neither available suite establishes FP concurrency
or cycle accuracy. Identical outputs across rounding variants establish only
agreement for those supplied vectors.

## Implementation order and acceptance

TVS2 integration and corrections are complete. The production
ordered lifecycle now passes all 690 T425C and all 690 T805G integer snapshots;
see the [qualification evidence](../investigations/tvs2-qualification.md). FPU
gate plumbing, tagged raw stack/data movement, rounding/error controls and
FP commit observations are implemented. Numerical execution and concurrency
have not started. Device identity preparation adds symbolic
constants and completes ordinary runner plumbing; revision-dependent behaviour
remains a separate reference and qualification task.

The initial control milestone passes 185 smoke tests and all 623 regression
checks without skips, plus synthesis and strict documentation builds. Original
RTL fixtures verify error controls, START retention and rejection of removed
instructions before commit. Yosys inspection after process lowering and optimisation
finds no FP_Error state with the gate disabled and a driven flip-flop when enabled.
These checks do not establish numerical FPU or complete T805 equivalence.

1. **Gate and oracle preparation (in progress).** Complete the shared gated
   opcode inventory, independent identity aliases, exact numerical/stack
   specification and TVS schemas. Qualify representative integer/FP payloads through the intended
   loaders and verify explicit FP target selection or capability discovery
   before changing identity defaults. Include dynamic configurators that
   choose FPU/non-FPU program images from the reported processor type; record
   generic-T32 handling and validate selected payloads on both configurations.
   Add synthetic harness tests without
   vendoring TVS. Run TVS2 with
   both extension gates enabled as soon as the existing integer corpus can
   execute; classify T805-versus-T425 differences before changing semantics.
2. **Numerical model and observation (in progress).** `tools/fpu.py`, tagged model state
   and version 1 post-commit observations are implemented for blocking raw moves
   and controls. Next implement exact numerical semantics. Associate issue
   and completion with instruction/process identifiers; include tags, rounding,
   FP_Error and save/restore events. Keep one existing CPU commit record per
   committed instruction and no scheduler-only records. Define CPU commit
   versus FP completion ordering before trace comparison.
3. **Gated state and data movement (done, 15 October 2026).** Tagged FP stack,
   zero/load/store, indexed loads, duplication/reversal and rounding selectors
   pass 140 complete T805G cases. Native-memory fixtures cover delayed ready
   and reset during the second word. Verify
   both gates disabled, the integer extension alone and both gates enabled;
   verify rejection of an FPU enabled without the integer extension. Synthesis must
   demonstrate removal of disabled FP logic.
4. **Numerical RTL (not started).** Add conversions/comparisons, add/subtract, multiply/divide,
   scaling, then remainder and square-root sequences. Qualify each family
   against complete relevant TVS1 T805G cases and the independent model.
   Measure binary64 area before promising existing multicore capacity.
5. **Concurrency and scheduling (not started).** Permit CPU progress during FP execution.
   High-priority activation waits for the current FP operation, saves the
   interrupted low-priority FP state internally and restores it on return.
   Ordinary rescheduling does not automatically preserve an FP stack. Specify
   saved rounding/error/tags/iteration state from references and test queue,
   timer, link and Event activation, memory stalls and reset/Analyse in flight.
6. **T805 qualification.** Run all 432 FP-related TVS1 programs and all matched
   applicable TVS2 T805G references. Add discriminating interrupted-MOVE tests:
   word boundary, saved B/C pointers, repeated final write, unaligned ranges
   and observable peripheral writes. Audit services/reset/Analyse, memory
   configuration, links, breakpoint mappings and T805 timing tables. Record
   unresolved interpretations separately from demonstrated defects.

Each executable phase requires `make smoke`, `make test` and `make synth-check`
before commit, plus its focused TVS acceptance and strict documentation build.
Update architecture, verification, HDL parameter documentation and this plan
with each phase. Publish verified discrepancies in `docs/reference-errata.md`
with tracked discriminating evidence. Instruction results, concurrency, timing
and physical compatibility remain separately reported qualification scopes.
