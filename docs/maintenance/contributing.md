# Contributor guide

## Preserve execution and observation

New CPU harnesses should use [ROM boot](../verification/boot.md#booting-a-cpu-test-from-simulation-rom)
or the existing parallel-link bootstrap. Initialise CPU workspace and test data
with executed setup code. Keep the complete startup trace and validate the
entry state before applying test-body assertions. Module unit tests can still
drive their own interfaces. CPU preload ports and injected entry overrides
have been removed. See the [architecture](../architecture.md) for the boot and
observation interfaces.

`ENABLE_OBSERVATION` gates metadata, never instruction execution. Keep
`retire_valid_r`, `retire_deschedules_r`, deferred scheduler control, functional
`wr_be_r` and FP job/auxiliary-context ownership unconditional. Capture the
Analyse class from original operands before masking optional fn/op metadata.
Public execution equivalence and literal software results complement the enabled
trace/timing oracles; they do not replace them.

Production core and public-top observation defaults are zero. New trace,
logical-write or FP observer consumers must explicitly set
`ENABLE_OBSERVATION=1` in their simulation fixture or compilation parameters.
Keep synthesis builds on the disabled default. The paired observation test
also exercises an implicit default instance so a new caller cannot silently
reintroduce production instrumentation.

Functional control reads the core's internal retirement registers rather than
public trace outputs. Preserve their prior-edge nonblocking assignment semantics:
Analyse can latch a descheduling point after its instruction retires, and virtual
timers count that same registered event. Deferred scheduler retirement retains
the outgoing process's metadata while valid is suppressed. Do not rebuild it
from the new process's live registers or add a second retirement detector.

## Where maintained support code lives

| Location | Purpose |
| --- | --- |
| `rtl/` | Synthesizable processor, memory controllers and link adaptors; simulation compositions are under `rtl/simulation/` |
| `tb/` | Verilator HDL/C++ harnesses and software bootstrap support |
| `tests/test_*.py` | Discoverable regression assertions, run by `make test`; `tests/asm/`, `tests/occam/` and `tests/fixtures/` hold their inputs |
| Other modules under `tests/` | Shared fixture construction, process coordination and scoreboards; imported by the test modules |
| `tools/` | Instruction model, assembler, image builders, host protocols and reference arithmetic |
| `scripts/` | User runners, external-tool setup, CI selection, build caching and qualification commands |
| `scripts/vendor/` | Reusable source-snapshot and licensed vendor synthesis recipes |
| `third_party/INMOS-ispy/` | Pinned upstream submodule used for diagnostic software acceptance |
| `obj/`, `obj_dir*/`, `sim/build/` | Ignored, disposable build products and test results |

Python regression files are executable acceptance checks, rather than historical
investigation scripts. Preserve test discovery and existing assertions when
consolidating helpers. External references, the optional compiler and TVS have
separate [acquisition instructions](../reference.md#other-useful-documents-and-tools).

## Ground rules

- Keep the RTL in **Verilog-2001**. ISE 14.7 and Quartus II 13.0sp1 must be
  able to build this eventually, so no SystemVerilog constructs.
- Before committing code, tests or build changes, run all three gates against
  the cumulative source:

  ```
  make smoke         # pure-Python golden/unit tests
  make test          # syntax, lint and full unit/corpus regression
  make synth-check   # Yosys generic synthesis
  ```

- Derive semantics from the [T414 high-level microcode](../reference.md#inmos-microcode)
  and instruction manual. When sources disagree, use a discriminating test
  and document the original reading, corrected behaviour and evidence in
  [Source errata](../reference-errata.md).
  Independent encoding vectors check `nfix`, for example. Follow the
  repository handoff requirements in `AGENTS.md`.

For documentation-only changes, run strict MkDocs and `git diff --check`.
Check changed links, citations, tracked evidence and command examples. You do
not need the hardware regression or synthesis gates for prose, navigation or
agent-instruction changes. Mixed changes use the code gates above. The complete
verification policy is in `AGENTS.md`.

## How to add or correct an instruction

Work in this order; each step has a fast feedback loop:

1. **Read the semantics** in the [T414 microcode (Brüstle, n.d.)](../reference.md#inmos-microcode), in the
   `Secondary()` procedure. The register conventions matter: for example
   `add` computes `A := B + A` and shifts the stack (`B := C`), while
   `ldnl` overwrites `A` without touching `B` or `C`.
2. **Implement it in the golden model** (`tools/golden.py`): add a handler
   method and register it in `_SEC_HANDLERS`. Unimplemented operations
   raise by name, so nothing can silently pass.
3. **Write a discriminating regression** with independently specified
   expected results, including relevant boundaries. Use `tests/asm/` for
   instruction trace coverage and a focused Python or harness test when
   pin behaviour, timing or ownership needs a separate check. Confirm that
   it exposes the missing or incorrect behaviour before changing the RTL.
4. **Implement it in the RTL** (`rtl/t425/core/t425_core.v`): update the relevant
   decode and execution paths, preserving the trace contract and optional
   instruction gates.
5. **Run the focused regression, then the commit gates:** `make smoke`,
   `make test` and `make synth-check`. If a trace differs, compare
   `sim/build/<test>/rtl.jsonl` against `golden.jsonl` record by record.
6. **Update documentation and the phase handoff** with the final behaviour,
   references, remaining work and actual validation results.

## The commit-path checklist

<a id="the-commit-path-checklist-again-because-it-bites"></a>



Every RTL path that finishes an instruction must: clear `oreg`; pulse
`trace_valid` with *post*-execution register values; set `insn_first <= 1`;
and advance `ibyte` or restart the fetch. The trace comparison checks these
requirements against the golden model. If you add a new execution path, check
all four against the relevant existing path. Interrupted moves follow the suspension
exception: emit one record at suspension, resume without a second move record,
and attach resumed writes to the next emitted instruction record. Scheduler
switches emit no records.

Also remember the trace shows *post*-execution values: for a push (`ldc`,
`ldlp` or `ldl`), `B` and `C` in the record are the shifted stack, not the
values before the push. Use the same convention in your expected results.

## Exported HDL package

Keep `rtl/t425/t425.core` in step with the hardware hierarchy and public
parameters. Its source paths are relative to that directory; the package
includes the algorithm header and every module required by both wrappers.

Run `make hdl-check` after changing the descriptor. This checks the exported
source list through FuseSoC rather than relying on the Makefile's separate
list. The `lint` target elaborates `t425_top`; the `synth` target checks
`t425_hw` and Xilinx RAM inference before full logic mapping. Packaging was
verified with FuseSoC 2.4.7 and Edalize 0.6.8.

## Verilog style: LowRISC, Verilog-2001 subset

The RTL follows the rules in [lowRISC (n.d.), *Verilog coding style guide*](../reference.md#lowrisc)
that plain Verilog-2001 can express: file headers, `lower_snake_case`
signals with `_i` / `_o` port suffixes, `ALL_CAPS` constants, `StX` FSM states,
explicit literal widths, `default:` in every case, blocking assigns in
combinational blocks and
non-blocking in sequential ones. The RTL uses these documented deviations:

- **No `logic`/`always_ff`/`always_comb`**: ISE 14.7 and Quartus II
   13.0sp1 must build this; use `reg`/`wire`, `always @(posedge clk_i)`,
   `always @*`.
- **Reset is synchronous, active-high (`rst_i`)**: not the guide's
   asynchronous active-low default. This keeps register initialisation compatible
   with block RAM inference on the target FPGAs. Real Link bootstrap retains
   architectural Iptr/Wdesc across Reset; release captures that context into
   A/B once. Control and pending-operation state still reset synchronously.
- **Existing parameter names**: public parameters use `ALL_CAPS`, retaining
  the established HDL interface instead of renaming it to the guide's
  `UpperCamelCase` convention.
- **No SVA assertions**: behavioural checks live in Python and C++
   regressions. Trace comparisons check architectural results; direct
   harness tests check pin behaviour, handshakes and ownership.

## Code conventions

When changing debugger paths, keep final-opcode acceptance, instruction commit
and next target acceptance distinct. Breakpoint clock counts include target
refill; flag/control execution counts exclude sequential refill and prefixes.
Guard side effects in shared execution states with both function and operand;
an EQC operand equal to a secondary opcode must not trigger that opcode.

Standalone `link_engine` instances must connect `analyse_i`, or tie it low
when Analyse is unused. Analyse blocks new output-read admission without
cancelling an issued memory request or offered byte. `t425_top` supplies
independent link service after CPU halt. Keep scheduler idle distinct from
architectural stop in both RTL integration and the golden model.

- Comments explain *why* and *where the semantics come from* (cite the
  `.occ` procedure), not what the Verilog does mechanically. A reader who
  knows the transputer should be able to check an implementation against
  the microcode without opening the spec.
- The Python tools live in `tools/`, share `tp_isa.py`, and run on the
  standard library alone. Tests run with `PYTHONPATH=tools`.
- Harness C++ lives in `tb/`, one `main` per DUT (`tb_t425.cpp` for the
  core, `tb_cpu_boot.cpp` for ROM/parallel-link boot). Verilator object directories
  live under the ignored top-level `obj/` directory. Built-in `run_sim.py`
  models keep named executable aliases per top and parameter profile (for
  example, `obj/t425_top` and `obj/rom_boot`), pointing to immutable shared
  executables in `obj/test-cache/`. Traces, reports and temporary fixtures remain in
  `sim/build/`. `make clean` removes both output trees and any legacy
  root-level `obj_dir*` directories.
- Shared regression builds use `scripts/verilator_cache.py`; see
  [Reusing regression executables](../verification/running.md#reusing-regression-executables).
  Extend its provenance coverage when adding build inputs. Keep generated images
  and run outputs outside the shared cache, and preserve per-key locking and
  atomic publication before introducing parallel test workers.

### Generated HDL in regression fixtures

Capture the complete fixture HDL tree before creating compiler outputs using
`GeneratedSources.capture(directory)` from `scripts/verilator_cache.py`.
Generate all variants before capture, then pass the snapshot to `build_model`
with `generated_sources=`. Keep source order, relative layout and existing
tracked include paths; do not add an override file's sibling directory to
include lookup. Equal bytes at a different temporary location must reuse the
executable, while changed source/header bytes must invalidate it. Runtime
images and traces stay private and outside the captured tree.

Use repository dependency scope for these mixed HDL/C++ builds. The generated
interface deliberately accepts a narrow audited set of flags; extend its
validation and tests before using additional options. Keep private inputs
separate from compiler outputs so dependency checks cannot exempt them.
Original or materialised snapshot mutation must prevent publication. Preserve
caller timeout policy explicitly: the migrated engine-wake, current-word and
FP-peer fixtures use `timeout=None`. Helper edits invalidate helper-hashed
entries, so freeze the implementation before measuring cold and warm builds.

### Shared control, branch and debugger builds

`scripts/control_build_cache.py` owns the fixed bundles used by
`tests/test_control_records.py`, `tests/test_branch_timing.py` and
`tests/test_debug_break_rtl.py`. `build_all()` requests modes 0, 1 and 2
(native timing, accurate instruction timing and virtual ticks). The bundles
contain five executables per mode and the additional mode-1 debug-control
executable, for 16 in total. The native external-memory debugger executable
continues to use the ordinary `build_model` interface separately.

Publish only completed executables and their manifest under
`obj/test-cache/control-bundles/`. Keep generated model headers, archives and
Verilator runtime objects in private staging. Preserve complete-family hash
validation, per-key locking and atomic publication. The bundle fingerprint
includes repository source/header inputs, the model and native link recipes,
toolchain identity and helper implementation. The debug-control driver includes
`tb/tb_control_records.cpp`; changes to that input must invalidate its bundle.

Keep all three fixture setups on the same complete bundle recipes. A direct
class or method selection eagerly requests all three modes, adding seven,
four or three native links on a cold cache for control, branch or debugger
selection respectively. Preserve the runtime tests and their command lines
when changing build ownership. Runtime images and traces still share
`sim/build/test_control_records/`, so these fixtures must remain serialised.
The nested bundle directory is covered by the existing CI cache archive and
by `make clean`; cache-only requests must raise `CacheMiss` before compiling
or deleting an invalid entry.

### MOVE-word executable bundle

`scripts/move_build_cache.py` owns the seven final executables used by
`tests/test_move_words.py`. Keep the native, accurate and virtual
`--public-flat-rw`, `-j 1` model recipes and explicit timing parameters.
Native wake/reset must link against the native physical-time model's matching
headers, archive and runtime objects; accurate wake/reset must use the accurate
model's matching files.
The generated probe depends on `tb/tb_t425.cpp`; preserve its evaluated bytes
and require each of its three substitution anchors exactly once. Fingerprint
both original and generated bytes. Keep the probe/wake/reset tick policies,
Python timeout policy and runtime assertions unchanged when extending reuse.

The nested `obj/test-cache/move-bundles/` directory contains seven executables
and a manifest per key. Private compiler staging is removed after publication;
per-key locks, input rechecks and executable hashes guard reuse. Preserve the
`T425_CACHE_ONLY` contract. Runtime aliases, images and traces remain outside
the bundle, in `sim/build/test_move_words/`, which still requires serial use.

### Routing witness inputs and hosted diagnostics

`tests/test_ispy_topologies.py::TestIspyLinkRouting` captures only its generated
boundary HDL under a private `inputs/` directory. The original C++ checker is
tracked as `tests/fixtures/ispy-routing/routing.hpp`; three small drivers define
`NET_TOPOLOGY` before including it. Keep these native inputs outside `tb/` to
avoid invalidating unrelated repository-scope cache entries. Preserve topology
parameters, explicit unit stimulus inputs, production interface extraction and
all 256 routing checks. Outputs must stay outside the captured input tree.

`scripts/quick_profile.py` observes ordinary model, fixed control-bundle
and MOVE-bundle requests separately. Preserve the original calls and hook restoration;
profiling must not add fingerprint, compiler or link requests. A bundle's
internal model fingerprint must not capture an ordinary request's identity.
The hosted archive inventory and uploaded manifests must include both ordinary
entries and nested `control-bundles/` and `move-bundles/` entries. Archive presence alone does not
establish a validated executable hit.

## Known limitations

The scheduler, timers, soft channels, hard-link DMA and link boot are
implemented, including the fixed-point/software-floating support instructions
covered by TVS1. The final TVS1 run passes all 54 cases
byte-for-byte, including documented silicon compatibility values. Optional T800 instructions and
undocumented test instructions follow their elaboration parameters.

| Limitation | Remaining work |
|------------|----------------|
| Native and attached T425 memory paths are available | Board clocks/pads and physical timing qualification |
| ISPY discovery coverage | Preserve exact full maps and ALT wake and START polling regressions |
| Whole-design FPGA fit, timing closure and physical operation remain unvalidated | Vendor implementation and board bring-up |
| TVS2 startup context | Preserve ordered loader Reset/Analyse, retained I/W, held-reset capture and final Poke drain; both integer sets pass 690/690 |
| Complete FP instruction inventory, numerical engines, asynchronous completion and auxiliary priority state are integrated | Preserve full FP acceptance, smoke/full regression, synthesis and focused concurrency checks; audit device-level timing/interfaces separately following the [FP numerical contract](../design/t805-fpu-numerics.md) |

Bounded BRAM checks establish memory inference only. Separate arithmetic
mapping reports count resources for standalone units; neither check establishes
whole-design fit, clock frequency or physical operation. See
[Verification](../verification.md) for the gate scopes and ISPY assertion policy.

Current ISPY tests require exact full maps for all five topologies. The
soft-input scheduler repair and START polling restore cyclic discovery with
the correct hard ALT State.s offset at Wptr - 12. Earlier success with the
incorrect +12 offset is superseded and must not be used as validation of the
current scheduler.
See [Verification](../verification.md) for timing controls and their limits.

## Reference material

The authoritative source list - with links to every original document - is on
the [References](../reference.md) page: the ISA guide, the T414 occam microcode,
the datasheets, the TRAM module specification (technical note 29) and the
microcode listings. `scripts/fetch_docs.sh` optionally downloads copies for
offline reading. Published documentation cites the public originals.

## Documentation style

Follow the [philpem (2026), *Technical documentation style guide*](../reference.md#philpem)
for documentation prose. Use plain active sentences, consistent British
spelling and sentence-case headings. Keep commands, signal names and quoted
interfaces unchanged. Preserve incoming section links when you rename a
heading, or update the links in the same change.

Summarise completed investigations in [Findings and decisions](../decisions.md),
with the question, checks, important findings, limits and resulting decision.
Keep the page concise and link to maintained technical contracts where needed.
Track unresolved defects and qualification tasks in GitHub issues, including
reproduction details. Historical logs and intermediate JSON belong in Git
history or local working output; avoid committing machine-oriented reports as
reader documentation. Retain machine-readable source only where a maintained
tool requires it, such as the Archify diagram specifications.

Use Harvard author–date citations linked to the [References](../reference.md)
page. Give the source section or printed page where it helps locate the
behaviour. Document source discrepancies in [Source errata](../reference-errata.md)
with the original reading, corrected interpretation and tracked discriminating
test. Distinguish confirmed errors from undefined results, ambiguous wording
and implementation policy. Cite public originals and tracked tests; keep local
scratchpads and historical build-output paths out of published explanations.
Commands may name generated outputs when the instructions explain how to
create them.
