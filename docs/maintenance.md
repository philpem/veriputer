# Maintenance

Use this page when you extend or repair the core. It describes the coding
conventions, regression checks and behaviour that existing repairs protect. The
[HDL user guide](hdl-user-guide.md) describes module interfaces and integration
settings.

## Choose a maintenance task

| Task | Guidance |
| --- | --- |
| Find the relevant code | [Repository map](#where-maintained-support-code-lives) |
| Add or correct an instruction | [Change procedure](#how-to-add-or-correct-an-instruction), [commit contract](#the-commit-path-checklist) and [coding conventions](#code-conventions) |
| Change a CPU test fixture | [Booted control fixtures](#maintaining-booted-control-fixtures) and [build/cache contracts](#generated-hdl-in-regression-fixtures) |
| Change memory or link integration | [RAM portability](#internal-ram-portability), [host adaptor](#parallel-host-adaptor-maintenance) and [attached configuration](#attached-configuration-ownership) |
| Change arithmetic or scheduling | [Arithmetic selectors](#maintaining-arithmetic-selectors) and [scheduler timing](#maintaining-scheduler-timing) |
| Evaluate an FPGA optimisation | [Comparison policy](#fpga-comparison-policy) and [screening before full qualification](#screen-before-full-qualification) |
| Update documentation | [Documentation style](#documentation-style) and the prose-only checks in `AGENTS.md` |
| Investigate a regression | [Repair contracts](#repair-contracts) and [verification commands](verification.md#running-the-gates) |

## Preserve execution and observation

New CPU harnesses should use [ROM boot](verification.md#booting-a-cpu-test-from-simulation-rom)
or the existing parallel-link bootstrap. Initialise CPU workspace and test data
with executed setup code. Keep the complete startup trace and validate the
entry state before applying test-body assertions. Module unit tests can still
drive their own interfaces. CPU preload ports and injected entry overrides
have been removed. See the [architecture](architecture.md) for the boot and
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
separate [acquisition instructions](reference.md#other-useful-documents-and-tools).

## Maintaining booted control fixtures

Keep software setup outside the measured instruction interval. Check the exact
accepted-decode entry and the required registers, flags and queues before
applying the original scoreboard. Preserve complete setup/body traces and
transmitted images in the ignored artifact directories. The scheduler image
emitter and Python builder must continue producing identical bootstrap bytes;
run their focused comparison when either changes.

Count offered timer ticks through startup. Derive slice expectations from the
external stimulus calendar and public process/context events, then check timer
outputs independently. Do not reset elapsed clocks at payload entry or use an
observed timer value as the expected value. A fixture that withholds ticks must
state that stimulus policy explicitly.

Use the native external-memory response interface for controllable memory
waits. Align its word index before applying byte enables, require a stable
request until completion and prevent a held request from completing twice. Keep exact
bank read/write and pending-response assertions when migrating debugger tests.

Reset-state assertions depend on the selected entry mode: genuine link boot
returns to `StStart` (110). Keep write
suppression, cancellation and retained-state assertions when changing that
expected state. Analyse warm-bootstrap tests must preserve their raw count-load
and avoid reinitialising the captured context or stale queue heads first.

Explicit micro-operation fault injections remain useful for inaccessible reset
collisions and memory stalls. Label them as module fault stimuli and prepare
normal CPU state through software. Do not present those injections as an
architectural boot path. TESTPRANAL's live-pin/reset-latch interpretation remains
qualified; changing its golden semantics requires separate reference evidence.
Cold-Analyse raw-body relocation requires explicit acknowledgement from the
caller, because absolute addresses may need a different image.

FP harnesses must preserve global issue indices across startup and completion
draining after a payload cap. Keep the existing owner/PC/opcode checks and
CPU-trace-absent coverage. Integer bootstrap must not initialise the FP bank.
For START cancellation, an atomic numerical model cannot supply pending-job
state: use independently derived retained operands until software reinitialises
the stack, retain every raw frame, and compare golden where its semantics apply.

For network harnesses, retain original diagnostic bytes and actual boot-link
election. Removing private writes must not remove the synchronous reset edges
that used to accompany them. RAM and reserved timer heads survive host reset;
software owns timer-queue initialisation when it needs those queues.

`tb/ispy_reserved_observer.h` reads actual pre-edge engine register writes.
Build the ISPY models with `tb/ispy_observation.vlt`, which publishes only the
required signals read-only. The network driver also requires `ISPY_NODES` to
match the elaborated `NODES` parameter. The central runner supplies both settings. Observe each enabled byte lane, retain mirrors across
reset, and discard pending logical writes from cancelled instructions. Existing
`tb/ispy_ram_observer.h` captures actual pre-edge fast-RAM DMA acceptance
(`!rst_i && bram.b_acc_wr`) and applies its payload to the mirror once after
that edge. Request-level `e_*` outputs remain a separate observation interface;
they cannot establish acceptance of a request cancelled by reset.
Sample the actual reserved-bank write ports on reset edges too. Reset can
cancel a decoded store before its write edge while allowing an already routed
MOVE byte or engine POKE to reach the retained bank; the observer must follow
the physical write, as the real-protocol collision tests demonstrate.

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

- Derive semantics from the [T414 high-level microcode](reference.md#inmos-microcode)
  and instruction manual. When sources disagree, use a discriminating test
  and document the original reading, corrected behaviour and evidence in
  [Source errata](reference-errata.md).
  Independent encoding vectors check `nfix`, for example. Follow the
  repository handoff requirements in `AGENTS.md`.

For documentation-only changes, run strict MkDocs and `git diff --check`.
Check changed links, citations, tracked evidence and command examples. You do
not need the hardware regression or synthesis gates for prose, navigation or
agent-instruction changes. Mixed changes use the code gates above. The complete
verification policy is in `AGENTS.md`.

## How to add or correct an instruction

Work in this order; each step has a fast feedback loop:

1. **Read the semantics** in the [T414 microcode (Brüstle, n.d.)](reference.md#inmos-microcode), in the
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

<a id="the-commit-path-checklist-again-because-it-bites"></a>

## The commit-path checklist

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

## FPGA comparison policy


Use a small device matrix and one relevant functional profile per matched
baseline/candidate pair. Installed device-family coverage and the 19 generic
synthesis profiles serve separate purposes; neither requires a whole-core
vendor build for every supported family or parameter combination.

| Role | Part and tool | Fabric grade | Use |
| --- | --- | --- | --- |
| Primary performance target | XC6VLX365T-1FF1156, ISE 14.7 | Commercial -1 | Routine internal-clock area and timing comparisons |
| Altera portability control | Generic 5CGXFC7C7F23C8, Quartus II 13.0sp1 | Commercial C8 | Detect adverse Altera area/inference/timing effects; board ownership is not assumed |
| Conditional compact target | XC7Z010CLG400-1, ISE or separately qualified Vivado | -1 | Capacity checkpoints for plausible compact implementations and Vivado hand-off |

Hold part, speed grade and implementation settings fixed within each before/after
pair. Xilinx -1 and Altera C8 are not equivalent performance units. The 7
immediately before F23 in the Cyclone V part number is a transceiver grade;
the final C8 specifies fabric timing. The C7 member code identifies density. This benchmark does not use the transceivers (Altera, n.d.,
[Cyclone V ordering information](https://cdrdv2-public.intel.com/666729/cv_51001-683694-666729.pdf)
and Altera, 2025, [device datasheet](https://docs.altera.com/r/docs/683801/current/cyclone-v-device-datasheet/cyclone-v-device-datasheet?contentId=AmtrMticvXFSX9~_nWivLQ)).

Use these platforms as independent engineering controls, not an equal-class
family-performance contest. Virtex-6 is a performance-oriented 40 nm family;
Cyclone V targets cost and power on 28LP (Xilinx, 2015,
[DS150, p. 1](https://docs.amd.com/api/khub/documents/lQIMkz9EbNKvrHsjwRDEpA/content);
Altera, n.d., [Cyclone V overview](https://www.altera.com/products/fpga/cyclone-v)).
The retained Virtex-6 parent uses 16 ns and MAP cost table 3; the Cyclone V
parent uses 20 ns and seed 1. These different timing-driven placement targets
also limit raw cross-family Fmax comparisons. Report gains and regressions
against each platform's own matched baseline. Do not credit changes in clock
constraint, placement cost or seed to an RTL rewrite.

Use actual timing-model corners. The retained V6 report uses commercial -1
production speed model 1.17; C5 uses final slow/fast 1100 mV models at 0°C and
85°C. Xilinx's specifications represent worst-case voltage/temperature, rather
than typical room-temperature measurements (Xilinx, 2014,
[DS152, p. 1](https://docs.amd.com/api/khub/documents/GRRaI1PYC72hSlTsT66Dig/content)).
Neither report is a board I/O timing qualification. Future deployment choices
should prioritise total board/programmer/tool cost, availability and native
capacity with integration headroom; benchmark-class similarity alone does not
make a device a suitable hobbyist target.

Retain historical Artix-100T and Cyclone II results with their original source
and profile identities. Repeat them to resolve a specific comparison, rather
than expanding routine full-core sweeps. Installed part data and counter
smoke results qualify toolchain setup; processor fit and timing require their
own controlled comparisons.

The routine profile is one T425-equivalent core with accurate instruction
timing, 1,024 words (4 KB) of internal RAM, one parallel C012 host,
B008-style reset/Analyse/Error controls and no external memory. Disable the
optional T800 instructions, FPU and observation. Keep the default algorithm
selectors at zero. For `tb/ebaz_t425.v`, explicitly set `INCLUDE_T800_OPS=0`
and `ACCURATE_INSTRUCTION_TIMING=1`; its current defaults enable T800
instructions. Keep `CLOCK_HZ=50000000` and record the wrapper's
`SELF_TICK=0`, `SYNC_TICK=0` and `INCLUDE_TEST_OPS=1` settings. `CLOCK_HZ`
sets the tick divider; declare a separate timing constraint for `clk_i`. The
wrapper hardwires FPU disable, so enabled-FPU experiments require separately specified
tops and profile records. Keep standalone unit and integrated results separate.

Cache a baseline only by the complete source/wrapper and parameter hashes,
exact part, tool/image digest, constraints, seed and optimisation effort.
Change one implementation at a time and keep other pair inputs fixed. Report
resources, warnings and percentage deltas within each vendor/device/profile;
LEs, ALMs and Xilinx LUTs are not interchangeable capacity units. A modest
logic increase can be worthwhile when useful throughput improves.

Distinguish synthesis estimates, routed internal-clock timing and board timing.
Generic fits may use declared arbitrary/tool-selected pins. External I/O paths
without input/output timing budgets remain unconstrained; report them and make
no board-interface closure claim. Record whether the requested clock constraint
was met, even when routing exits successfully. Use controlled constraints,
seed and effort for finalists, adding fixed seeds if a small gain needs checking.

Evaluate cycles per useful operation and clock frequency together: useful
throughput is frequency multiplied by useful IPC. Preserve or explicitly state
changes to instruction timing and stalls. Do not predict multicore deployment
by dividing total device resources by one-core use; qualify the actual composed
top and its shared infrastructure separately.

Past [FPGA findings](decisions.md#fpga-implementation) inform this policy. Preserve
the unchanged 50 MHz functional profile separately from 16/17/18 ns headroom
constraints. Small single-fit clock differences do not establish robust speed
gains or a deployment frequency. A completed bounded attempt budget does not
authorise another target, seed or constraint sweep.

A historical area win on a different device or older core does not establish
value on current main. Preserve a negative current-platform result, hold the
candidate when its trade-off is unsuitable, and keep its old qualification
record unchanged. PR23 and PR34 were closed without merging after their
selector/routing trade-offs did not justify adoption. PR24/25 FPU work and the
comparison policy landed through PR33 after fresh combined qualification on
the PR32 core. Current enabled-FPU physical performance is unmeasured.

### Screen before full qualification

For an isolated uncommitted optimisation, use this order:

1. Prove the changed expression and actual consumers with source-bound types,
   boundary cases and meaningful negative controls. State the proof limits.
2. Run smoke and named tests that discriminate the changed behaviour. Preserve
   assertions, timeouts and skip handling; compare consuming-edge/cycle results
   against a valid matched baseline where timing is part of the contract.
3. Measure one matched candidate on each relevant platform. Stop a poor probe
   here; it does not need the full regression or TVS campaigns.
4. Promote only a worthwhile candidate to the complete frozen-source gates
   below. These establish landing acceptance, separately from screening.

For example, an ENDP eligibility-only probe can start with the existing alias,
Analyse/reset/stall and store/prefetch-coherence methods:

```sh
T='tests.test_scheduler_alias.TestSchedulerAlias.test_code_aliases_use_current_memory_and_preserve_ordered_writes tests.test_scheduler_safety.TestSchedulerSafety.test_analyse_reset_and_long_stall tests.test_fetch_coherence.TestRtl.test_store_on_prefetch_completion'
export T
make smoke
make test-one
```

This is three methods with many scenarios, not full scheduler coverage. Empty
and other-priority queues, general scheduler matrices and unrelated numerical
packet suites remain deferred. Broaden the screen if the actual diff changes
storage, arbitration, other instructions or FP ownership. Passing a screen is
not full qualification. The automatic quick selector uses a committed Git diff
and cannot see an uncommitted probe; select its tests explicitly. Pass `T` through
the environment when preserving a cache-compatible `MAKEFLAGS` matters.

Use completed content-addressed executables only when their source, tool and
build-environment fingerprints validate. Changed core bytes must produce a new
key. Some scheduler fixtures still build directly, so do not claim cache reuse
for them or substitute old baseline binaries. Never copy private headers,
archives or object trees across source variants.

Before publishing a changed RTL combination as qualified, complete the required
smoke/full/synthesis gates and all five source-specific full TVS profiles, with
independent source, executable, configuration, inventory, consumption and
unmasked byte-output verification. Keep assertions, deadlines and zero-skip
requirements unchanged. Run full regressions serially and protect ISPY from
competing owned compiler/CAD jobs; do not pause unrelated sessions. Exact module
reuse preserves implementation identity but does not transfer whole-core
acceptance. Apply strict documentation and diff checks to the final prose.

## Internal RAM portability

`mem_core` uses a shared 32-bit array with four byte write enables by default.
ISE 14.7 can pack the default 4 KB storage into one RAMB36. Quartus II 13
selects four `mem_tdp_byte` banks through its built-in `ALTERA_RESERVED_QIS`
define; its inference does not accept the shared-array template. Keep
`mem_tdp_byte` in every source closure that includes `mem_core`.

Both storage forms use separate clocked port processes and unconditional
WRITE_FIRST results. Preserve public last-read holding in `mem_core` when
changing either template. The common controller excludes colliding writes
and masks undefined raw read results from inactive ports. Zero initial
contents, retention through reset, byte masks and response latency apply to
both forms.

Run `python3 scripts/check_quartus_ram.py` with Quartus on `PATH`, or select
an existing image with `--docker-image`. This standalone mapping gate checks
the default RAM capacity and a register budget; the generic Xilinx inference
gate alone does not catch the Cyclone II failure. Use the public-port protocol
and reset tests to check behaviour separately from resource mapping.

Verilator inspectors call `peek_word(index)` to read storage on demand.
Avoid reconstructing a full word array on every storage change: that creates
simulation work proportional to RAM depth. The function is read-only, is
excluded from hardware, and provides no image-loading path.

### Comparing storage forms in Vivado

Use the same PR revision, top module, part, parameters, constraints and
synthesis settings for two clean builds:

| Build | Verilog defines | Internal storage |
|---|---|---|
| Default | Leave `T425_RAM_BYTE_BANKS` undefined | One word-wide array |
| Byte banks | Add `T425_RAM_BYTE_BANKS` to the existing defines | Four byte-wide banks |

The override applies to every `mem_core` in the build. It tests whether the
previous byte-bank implementation or the new word-wide form maps better in
Vivado. Selection is by presence: defining `T425_RAM_BYTE_BANKS=0` still
selects byte banks. Remove the define to restore word-wide storage. Quartus
always selects byte banks, including when the override is absent.

Record the Vivado version, source revision, effective defines and parameters,
hierarchical LUT/register usage, RAMB18/RAMB36 counts and synthesis warnings.
Compare RAM usage in the `mem_core` hierarchy as well as the complete design;
whole-design LUT counts can include unrelated logic. Inference and simulation
checks with ISE, Quartus, Yosys and Verilator do not establish which form
Vivado will prefer. Vivado qualification remains pending.

## Parallel host adaptor maintenance

`rtl/adapters/c012_parallel.v` reuses `c011_mode2` as its C012 register front
end. Preserve the held-valid byte-lane handshake: acknowledge host output
only when the core consumes the byte, and release core input only after the
host data-read cycle has ended. The delayed receive acknowledgement prevents
the next byte from changing an active host read. Keep the shared clock and
reset contract explicit when adding bus wrappers. Preserve the receive-offer
gap inside the bridge: boot peek replies may advance the byte on
acknowledgement while keeping physical valid high.

Keep hardware source inventories in `Makefile`, `scripts/rtl_sources.py` and
`rtl/t425/t425.core` consistent when changing adaptor dependencies. The direct
adaptor needs `c011_mode2`, with no serialiser dependency. Include its
standalone elaboration in syntax, lint and synthesis checks; run the normal
code-change gates after changing RTL, tests or build integration. The
[adaptor verification](verification.md#direct-parallel-host-adaptor-tests)
checks both lane ownership and host-to-core integration.

## Verilog style: LowRISC, Verilog-2001 subset

The RTL follows the rules in [lowRISC (n.d.), *Verilog coding style guide*](reference.md#lowrisc)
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
  [Reusing regression executables](verification.md#reusing-regression-executables).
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

`scripts/move_build_cache.py` owns the four final executables used by
`tests/test_move_words.py`. Keep the two original `--public-flat-rw`, `-j 1`
model recipes and default parameters. Wake/reset must link against the real
model's matching headers, archive and runtime objects before publication.
The generated probe depends on `tb/tb_t425.cpp`; preserve its evaluated bytes
and require each of its three substitution anchors exactly once. Fingerprint
both original and generated bytes. Keep the probe/wake/reset tick policies,
Python timeout policy and runtime assertions unchanged when extending reuse.

The nested `obj/test-cache/move-bundles/` directory contains four executables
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
| Complete FP instruction inventory, numerical engines, asynchronous completion and auxiliary priority state are integrated | Preserve full FP acceptance, smoke/full regression, synthesis and focused concurrency checks; audit device-level timing/interfaces separately following the [FP numerical contract](design/t805-fpu-numerics.md) |

Bounded BRAM checks establish memory inference only. Separate arithmetic
mapping reports count resources for standalone units; neither check establishes
whole-design fit, clock frequency or physical operation. See
[Verification](verification.md) for the gate scopes and ISPY assertion policy.

Current ISPY tests require exact full maps for all five topologies. The
soft-input scheduler repair and START polling restore cyclic discovery with
the correct hard ALT State.s offset at Wptr - 12. Earlier success with the
incorrect +12 offset is superseded and must not be used as validation of the
current scheduler.
See [Verification](verification.md) for timing controls and their limits.

## Reference material

The authoritative source list - with links to every original document - is on
the [References](reference.md) page: the ISA guide, the T414 occam microcode,
the datasheets, the TRAM module specification (technical note 29) and the
microcode listings. `scripts/fetch_docs.sh` optionally downloads copies for
offline reading. Published documentation cites the public originals.

## Repair contracts

These entries record the behaviour protected by each repair regression. The
tracked tests provide the executable checks for these contracts.

### Repair: fetch

Prefetch completion cannot override a same-cycle store invalidation. The successor-word self-modifying-code regression checks the executed result independently of trace agreement.

### Repair: mul

Signed mul checks the sign-corrected high product word, including a zero high word with a negative low word. Unsigned lmul and wrapping prod remain unchanged.

### Repair: div

Division error detection uses the original signed operands: MinInt / +1 is valid; MinInt / -1 and divisor zero set Error.

### Repair: shr

[Inmos (1988)](reference.md#inmos-acwg), section 5.3.7, specifies zero-filled shifts. `shr` is logical in both model and RTL. Counts at least 32 return zero as the project convention beyond the formally specified range.

### Repair: lsum

`lsum` returns the 33-bit sum carry directly. An exact total of 2^32 has carry 1; the transcription’s strict-greater-than test does not match the carry contract in
[Inmos (1988)](reference.md#inmos-acwg).

### Repair: ispy-ack

An unequal-index link must return ACK from its connected receive port. Check
both directions independently of the CPU. All five topologies require exact
full maps after the soft-input and START polling repairs. Preserve the
reference hard ALT State.s offset at Wptr - 12 and the independent soft ALT
wake regression when investigating the remaining discovery behaviour.

### Repair: timer

Timer expiry uses the same modulo-2^32 ordering as timer queue insertion. A tin spanning clock rollover waits until its deadline; valid intervals are below half a timer period.

### Repair: slice

SliceCount advances from the selected timer tick while a process runs.
External-tick slices no longer depend on instruction or copy latency;
`SELF_TICK` retains virtual quanta. Public scheduler traces compare register
and divide workloads at two tick rates.

### Repair: memory-reset

Clear response and ownership state on synchronous reset. Preserve memory contents; test reset before setup writes and after accepted CPU or engine transactions.

### Repair: memory-collision

Mixed-port accesses to one word are undefined when either port writes. Include fast reads in arbitration and stall conflicting fetches or DMA.

### Repair: link-lanes

Byte stores and input DMA must preserve the other bytes of a channel word. Pass CPU byte enables through to the link register bank and merge each lane.

### Repair: link-completion

`step_i` starts work; the owning DMA must still retire once memory is ready.
Deliver the byte, advance its cursor and acknowledge input exactly once.

### Repair: link-command

[Brüstle (n.d.)](reference.md#inmos-microcode) LinkIn and LinkOut finish a selected memory operation before
returning to their PRI ALT. Retain overlapping commands and the DMA payload.
LinkInData precedes an input command; commands precede new transport work.

### Repair: link-event

A pending ReadyRequest waits for AckReady rather than keeping the pump active. Prevent the same guard from re-entering before its event is acknowledged.

### Repair: hard-alt

Hard-channel ReadyRequest reads and updates State.s at Wptr - 12, matching
[Brüstle (n.d.)](reference.md#inmos-microcode) HandleChannelRequest and the other ALT paths. A blocked hard-link
ALT wakes and selects its input guard.

### Repair: event-alt

T425 section 6 requires ALT readiness without acknowledging the event. Keep guard enable separate from EventWaiting and consume only with the selected input.

### Repair: move-wakes

[Brüstle (n.d.)](reference.md#inmos-microcode) Move, from line 1019, saves the copy cursor for interruption;
FinalStep, lines 847-860, completes a soft rendezvous. Service timer, link and
event wakeups at copy checkpoints, resume exact bytes and commit IO once.

### Repair: analyse-bootstrap

T425 section 3.8, Table 3.3, passes the halted Iptr and workspace descriptor to
the bootstrap. Retain that snapshot, mask reset flags and hold ROM entry while
Analyse stays high. Preserve low-page memory; software initialises timer heads.

### Repair: event-fetch-adoption

Adopt a prefetched word only when the current opcode is allowed to execute. An event service at a word-end prefix must resume that prefix rather than skip it.

### Repair: diss-fetch-route

[Brüstle (n.d.)](reference.md#inmos-microcode) diss, lines 1589-1597, calls IsThisSelectedProcess, lines 775-787.
Route diss through its selection sequencer before adopting the next word.

### Repair: serial-retirement

A synchronous producer retires valid on the ACK edge. Do not capture its old byte again on that edge; verify exact wire-frame and retirement counts.

### Repair: serial-parser

The wire parser must keep receiving ACK tokens while parallel RX waits for its consumer. Keep parsing separate from the held receive byte.

### Repair: serial-ack

Determine ACK ownership when its token starts. Idle or queued-byte ACKs must not complete a later transmission; preserve ACKs overlapping active DATA.

### Repair: boot-serial-retirement

Remove the old serialiser workaround that changed data during ACK. Use the
registered reply index and check four distinct bytes, the final retirement and
transfer of a queued command to the next owner. Four reply bytes need only a
two-bit index.

### Repair: boot-handover

A boot re-arm must not replace an outstanding memory request. Stop new launches, retire accepted work once and clear obsolete channel requests. Keep pending wire data unacknowledged while draining. On explicit START, release the retained port shadow so the next bootstrap can poll the still-held byte, as specified by [Harriman (1988)](reference.md#harriman), section 2.

### Repair: lint-failures

Stop the lint recipe on the first failing command so a later successful check cannot hide an earlier RTL error.

Keep latch warnings fatal with `-Werror-LATCH`, even when other warnings use
`-Wno-fatal`. Every generic synthesis profile must reject remaining latch
cells explicitly: Yosys `check -assert` accepts legal latches. The negative
controls in `tests/test_latch_gates.py` exercise both Makefile gates with an
intentional latch; preserve those checks when changing the tool commands.

### Repair: required-yosys

A required synthesis check must not silently succeed without its tool. Honour
the selected YOSYS executable and report missing tools as errors.

### Repair: required-builds

Keep optional-tool skips, but fail throughput and occam tests when an installed tool cannot build their required program or RTL model.

### Repair: handover-activity

A losing bootstrap byte is captured only on the handover edge. Present its candidate independently of memory ready to break the combinational path from boot completion through engine activity and CPU requests back to ready. Normal RX remains disabled during boot; retained ownership and ACKs are unchanged.

### Repair: hardware-validation

Keep RAM writes on ordinary memory ports so RAM can infer block memory. Retain bounded Xilinx BRAM checks and CI coverage. The resource reports precede ABC and are not LUT or timing estimates.

### Repair: current-word

[Brüstle (n.d.)](reference.md#inmos-microcode) BuildNextInstruction, lines 1097-1117, reads each instruction byte.
Reload the current buffered word at the next undecoded byte after an aliasing
store drains. Retain consumed prefix state and prevent stale decode strobes.
This enforces the project trace model; [Inmos (1988)](reference.md#inmos-acwg) 11.1 does not specify a silicon
self-modification interlock. Nonalias stores retain their cycle counts.

### Repair: link-reset-wire

[Brüstle (n.d.)](reference.md#inmos-microcode) LinkOut, lines 282-291, resets logical ready/requested state.
Preserve the transport ownership of an already offered byte until its ACK. The
parallel API has no capture or cancellation signal, so offers are irrevocable.
This is an explicit interface policy, not a measured silicon cancellation
guarantee. Cover reset during DATA, ACK wait, queued offer and DMA retirement;
a new output must survive the old ACK.

### Repair: engine-wake-pc

[Brüstle (n.d.)](reference.md#inmos-microcode) j/cj update IptrReg (1166-1177); Run saves that register (560-576,
479-490), and the main loop handles channel tokens between instructions
(2176-2182). Save the actual branch continuation instead of its fallthrough.
Preserve the saved copy cursor for interrupted moves.

### Repair: core-command

A link port can defer a CPU token until accepted DMA or input data retires.
Keep one command outstanding and wait for `cmd_done` before using its reply.
Submit each token only when its state advances, preventing repeated commands
while a memory transfer holds that state. Pause decode during the wait and
allow StatusEnquiry followed by Enable without a spare cycle. [Brüstle (n.d.)](reference.md#inmos-microcode)
resetch HandShake (1524-1539), enbc (1617-1629), and disc (1654-1666) require
the handshake or status reply before continuation.

### Simulated host read deadlines

Keep deadline accounting in `tb/ispy_read_protocol.h` shared by all three
ISPY socket harnesses. Use declared nominal processor cycles, including
reset clocks, for semantic expiry. Keep the host's monotonic wall watchdog
separate and terminate each demand-read reply even after partial expiry.
Never restart a read deadline when a byte or frame arrives. Test exact-cycle
boundaries, queued excess bytes and execution-speed independence alongside
legacy socket clients and complete ISPY maps.

## Functional-block timing choices

Algorithm selectors use module-local named constants from
`rtl/t425/t425_algorithms.vh`. Include that header inside each module body and
add `-Irtl/t425` to Verilator and Yosys source commands. The header
intentionally has no global include guard: each module needs its own local
constants. Verilog-2001 permits the parameter defaults to reference those local
constants.

`SHIFT_ALGORITHM=SHIFTER_SERIAL` and `CRC_ALGORITHM=CRC_SERIAL` are the stock
zero defaults. `SHIFTER_BARREL` and `CRC_PARALLEL` select faster
implementations. Both parameters pass through `t425_top`, `t425_hw`, `soc2`,
`ispy2` and every `ispy_net` node. The previous `CYCLE_ACCURATE_SHIFT` API is
superseded. Keep timer-source selection independent of algorithm selection.

Give further blocks their own selectors and independent reference-derived
clock tests. Do not claim whole-processor timing accuracy from these blocks.
Default synthesis covers stock hardware; the optional core configuration covers
both accelerated implementations, and a standalone serial CRC synthesis pass
retains the CRC datapath that the default disabled T800 feature gate removes.

### Multiplier completion


The multiplier's `done_o` describes the impending final iteration edge, and
`product_o` exposes the final sum before that edge. Start is combinational from
accepted decode, guarded by the same dispatch conditions as shift/CRC. Retain
operand shadows for signed high-word correction and FMUL rounding; the unit
latches its own operands directly. Starts during an active request are ignored.
Do not register either launch or completion again: doing so adds clocks to
LMUL's 33-clock interface. Keep instruction padding in the core, outside the
bit-iteration unit.

### Aligned MOVE and trace writes

Aligned MOVE uses the coupled RAM port only in real-time mode. The top passes
`SELF_TICK` to the core's `VIRTUAL_TICK` parameter; retain the legacy byte path
for virtual scheduling. Read/write pairs remain atomic, and copy checkpoints
yield to an active engine pump. An engine waiting for link input must not block
the copy merely because it is busy. Advance saved source/destination/count only
after the write, and invalidate instruction buffers on actual word stores.

`wr_copy_word_o` is trace metadata, not another memory operation. Every JSON
harness must expand marked word writes into four ascending byte tuples and
update its mirror per lane. Other word stores retain word tuples. Never infer
this from the instruction committed on that edge: resumed MOVE writes belong to
a later instruction under the established trace contract. Synthesis covers the
virtual byte path in the default core and the real word path in the optional
`SELF_TICK` =0 configuration.

### Deferred instruction timing

Accurate instruction timing is an explicit whitelist controlled by
`ACCURATE_INSTRUCTION_TIMING`. Count elapsed edges from accepted final decode;
the final padding edge is itself the architectural commit. `StPad120` holds
A/B/C and Error actions until then. Select TESTERR's count from old Error and
FMUL's count from the actual rounding decision. Keep reset, HaltOnError's
0-to-1 transition and timer progression identical to the native paths.

Prevent final-byte prefetch adoption from overriding a routed timing state; EQC
must leave `dec_reg_only` when accurate mode is enabled. Stock shifter/CRC
units already meet their counts, and accelerated choices must bypass padding.
Keep virtual MOVE timer policy intact; its word path remains real-time only.
Default synthesis covers native timing, while the optional accurate mode,
real-time MOVE and accelerated unit configuration retains the new logic.

## Maintaining scheduler timing

Accurate scheduler budgets are priority/queue/path dependent. Use the clean
internal-memory contract in
[Architecture](architecture.md#scheduler-priority-and-queue-timing-contract)
and preserve the published ENDP 13-clock count versus recovered Rev C
11/12-clock discrepancy; recovered control paths are reference inference, not a
silicon timing capture. Keep prefixes, refill, commit and idle entry separate.
Native mode stays accelerated, and asynchronous callers and resumable contexts
require their own tests. Document new discrepancies with their discriminating tests and
gate each repair independently. Do not add native external-bus waits to
imitate the optional T425 pin controller.

### Continuation checkpoints


For bounded continuation timing, keep checkpoint execution and first read
request separate from next-byte acceptance. The resume pad must issue no
RAM request and no virtual timer quantum. MOVE's entry flag blocks the
unaligned source read until the following edge; reset clears it and the
private resume selector. Preserve the deferred high opcode's trace fields
while restoring the low timer frontend. Unsupported continuation flags
retain the routed fallback rather than inheriting ordinary restore budgets.

## Maintaining arithmetic selectors

`MUL_ALGORITHM` is forwarded through all processor wrappers and network nodes.
Its named values are `MULTIPLIER_SHIFT_ADD=0`, `MULTIPLIER_BOOTH_RADIX4=1` and
`MULTIPLIER_INFERRED_DSP=2`. Use `--mul-algorithm serial|booth|dsp` with
`scripts/run_sim.py` or `scripts/run_tvs1.py`; non-default builds use a
separate cache suffix and TVS provenance records the selector. Synthesis must
cover all three generated implementations. Non-zero algorithms skip artificial
timing padding for their affected instructions in both instruction timing
modes. The DSP option uses portable HDL inference; see the pipeline constraints
below. Resource mapping and clock frequency require separate measurement.

### Divider selectors

`DIV_ALGORITHM` follows the same forwarding and timing policy as
`MUL_ALGORITHM`. Its values are `DIVIDER_NONRESTORING=0`,
`DIVIDER_NONRESTORING_2BIT=1` and `DIVIDER_NONRESTORING_4BIT=2`; CLI names are
`--div-algorithm serial|two-bit|four-bit`. The two-bit build suffix is
`_div2bit`, independent of the multiplier suffix. The four-bit build has its
own cache suffix, `_div_four_bit`. TVS provenance verifies all three
selections. The divider preserves its existing restart-on-start behaviour even
while busy; the core issues one start pulse per operation. This differs from
the multiplier's ignore-while-busy protocol.

### DSP pipeline and mapping checks

The inferred DSP multiplier is selected with `MUL_ALGORITHM=2` or
`--mul-algorithm dsp`; simulation and TVS builds use a separate `_dsp` cache.
The selector uses the same no-padding policy as Booth. Preserve the distinction
between resettable validity/result state and unreset private datapath registers
when modifying it: resetting every pipeline register can prevent DSP packing.

Run `python3 scripts/check_arithmetic_fpga.py` to compare standalone multiplier
and divider mappings for Xilinx 7-series and Lattice ECP5. The script retains
source snapshots, source/tool hashes, synthesis scripts, logs, mapped netlists
and Markdown/JSON resource tables. `--output` changes the artefact directory;
`--jobs 1` limits synthesis concurrency. This is a full mapping comparison,
separate from the bounded BRAM gate in `scripts/check_fpga.py`. It does not
run placement or routing and does not report physical maximum clock frequency.

## Maintaining explicit write selection

Keep the narrow write-source defaults at the start of the main clocked
process and the destination's nonblocking case after every original write
site. Source IDs are local labels: when adding a source, update its final case
and check its width. Do not turn the architectural write into a blocking
assignment, move it to another clock edge, or move a task-local expression
outside its input's lifetime. Check late overrides, reset priority and held
values when changing a write site.

For link-bank changes, preserve priority independently for each byte lane,
including writes to different word addresses. The public `bank` mode in
`tb/tb_link_engine.cpp`, selected by `tests.test_link_engine`, checks masked CPU
writes against real boot and DMA traffic, initialization and reset retention.
The bank's reset-independent storage is intentional.

## Maintaining shifts and bit operations

`SHIFT_ALGORITHM` also controls LSHL/LSHR. Their serial word-skip unit shares
the core's serial completion state with SHL/SHR, using the saved opcode to
select outputs. Counts above 64 stay on the direct compatibility path. Avoid
computing both dynamic 64-bit barrel directions for the serial option: the
barrel hardware belongs only in its generate branch. TVS accepts
`--shift-algorithm serial|barrel`, checks it in replay provenance, and gives
barrel models a separate `_barrel` cache. The FPGA comparison includes both
long-shift choices.

### Normalisation

NORM uses `--norm-algorithm serial|parallel` in simulation and TVS. The
parallel choice maps to `NORMALIZER_CLZ_BARREL=1` and adds `_norm_parallel` to
its cache. All hardware wrappers and serial boot forward `NORM_ALGORITHM`;
replay provenance verifies it. Compute the serial reference target from its
final count, not a separate leading-zero detector at decode. The serial
completion state shares the existing deferred result/trace path with shifts.
Reset must cancel the unit and any pending reference-overhead packet.

### Bit count

BITCNT uses `--bitcnt-algorithm serial|parallel` in simulation and TVS. The
parallel choice maps to `BITCOUNTER_PARALLEL=1` and adds `_bitcnt_parallel` to
its cache. All wrappers forward `BITCNT_ALGORITHM`; TVS replay provenance
verifies it. Serial BITCNT shares the serial completion state, gated by the
T800 instruction option. Its final bit contributes to the result before
retirement, avoiding an extra completion clock. Zero uses direct decode. The
parallel population-count tree belongs only in its generate branch.

### Bit reversal

Keep BITREVWORD and BITREVNBITS on the current parallel datapath with accurate
padding. The core has no BITREV algorithm selector. Check native one-clock
execution separately from BITREVWORD's 36-clock accurate count and
BITREVNBITS's `n+4` count for zero through 32. Preserve out-of-domain
compatibility values without extending the reference timing claim. See the
[findings and decisions](decisions.md#parallel-bitrev) for the
decision.

## MOVE2D filter restoration

MOVE2D resume must restore the private filter latch from status bits 11:10.
High-priority handlers may execute MOVE2D and replace that latch before the
interrupted process resumes.

## Aligned MOVE2D maintenance

MOVE2D shares the aligned MOVE read/write states. `SELF_TICK=0` selects the
core's `VIRTUAL_TICK=0` path; keep virtual-tick copies on the byte loop. Check
whole-row eligibility before issuing word reads. Filter masks come from the
latched source word, and a zero mask must suppress both the physical write and
`wr_valid_o`. Advance the MOVE2D cursor even when its filter skips every lane.
Keep read/write pairs atomic and update row state only after the transfer.

`wr_copy_word_o` also marks filtered MOVE2D stores. Harnesses must expand only
the enabled `wr_be_o` lanes, in ascending address order, updating their mirrors
per lane. Preserve the metadata for resumed writes even when they attach to
the next instruction's record. Instruction-buffer invalidation follows actual
stores, including partial masks; skipped words do not invalidate code.

Keep accurate row padding separate from native transfer state. Its
uninterrupted aligned-row contract with `MOVE2D_ALGORITHM=MOVE2D_T425` is T425
table 11.21's `(2*p+23)*r`; native timing is `2*P+r+9`. MOVE2DINIT keeps
three ordered parameter stores and delays its final store/commit only for the
accurate eight-clock count. Reset must suppress direct word strobes, trace
outputs and stale padding. A high-priority MOVE2D may change the live filter,
so restore it from the suspended process's status before the next low-priority
word. Preserve the existing byte fallback and saved-cursor layout when changing
shared copy states.

`MOVE2D_ALGORITHM` uses `MOVE2D_T425=0` and `MOVE2D_FAST=1` from
`t425_algorithms.vh`. Gate both initialisation and row padding on the T425
selector and accurate timing together. FAST omits this padding in either global
timing mode. Forward the selector through every core, network, hardware and
serial-boot wrapper. Simulation and TVS expose `--move2d-algorithm t425|fast`;
FAST uses a separate build cache and TVS replay provenance records the
selection.
## Documentation style

Follow the [philpem (2026), *Technical documentation style guide*](reference.md#philpem)
for documentation prose. Use plain active sentences, consistent British
spelling and sentence-case headings. Keep commands, signal names and quoted
interfaces unchanged. Preserve incoming section links when you rename a
heading, or update the links in the same change.

Summarise completed investigations in [Findings and decisions](decisions.md),
with the question, checks, important findings, limits and resulting decision.
Keep the page concise and link to maintained technical contracts where needed.
Track unresolved defects and qualification tasks in GitHub issues, including
reproduction details. Historical logs and intermediate JSON belong in Git
history or local working output; avoid committing machine-oriented reports as
reader documentation. Retain machine-readable source only where a maintained
tool requires it, such as the Archify diagram specifications.

Use Harvard author–date citations linked to the [References](reference.md)
page. Give the source section or printed page where it helps locate the
behaviour. Document source discrepancies in [Source errata](reference-errata.md)
with the original reading, corrected interpretation and tracked discriminating
test. Distinguish confirmed errors from undefined results, ambiguous wording
and implementation policy. Cite public originals and tracked tests; keep local
scratchpads and historical build-output paths out of published explanations.
Commands may name generated outputs when the instructions explain how to
create them.

## Standalone T425 memory timing modules

Keep `mem_t425bus` and `mem_t425_bridge` in the package RTL fileset, with
separate strict Verilator lint and Yosys synthesis tops. They are not yet
instantiated by `t425_top`; synthesis of the main core alone would remove
them and leave their implementation unchecked.

Direct controller bounds are T1–T6=1..4Tm, EARLY_WRITE=0..1, S1=0..31 and
S2–S4=0..31. Constant invalid-configuration branches must fail elaboration
and Yosys hierarchy checking. Zero S2–S4 follows the special waveform in
table 5.3 note 7 and figure 5.19, correcting the contradictory §5.2 prose.
Keep its first actual T6 period distinct from the rest of T6/E. For ROM configuration, table
5.10 contains ROM bits; MemConfig receives their inverse. Late write is the
ROM bit, while high MemConfig means early write, despite the contradictory
sentence in §5.7.2 on page 35.

Preserve controller reset phase and both domains' common-reset contract.
Do not connect a one-Tm ready pulse directly to a processor-domain arbiter,
or remove the controller's low rearm gap. Before enabling backend 0, add
physical board qualification. The explicit attached wrapper provides external
DMA and configuration, the initial eight refresh/dummy burst and reset/link readiness.
Periodic refresh and its two R periods are supported. The post-scan delay is not quantified by the current reference corpus.
Expose any chosen delay as a documented model convention until further
evidence establishes its authentic duration. Pin waveform tests and synthesis remain separate
from board setup/hold and clock validation.


## ISPY topology build selection

The topology regression explicitly selects the external-timer profile and uses
its `_external_tick` build directory. It must run the model just produced by
`run_sim.py`, including in a clean checkout. An older untagged simulator must
not mask a missing build or test a different timer profile.

`tests/test_ispy_topologies.py` attaches its bounded process coordinator only
when module loading selects each discovery method exactly once. Keep normal
unittest fixture/result ownership, per-topology cleanup stacks and the barrier
before case cleanup. Partial, direct and decorated-skip selections retain
their original work. `tests/test_ispy_overlap_lifecycle.py` exercises failure,
failfast and cleanup paths without Verilator; it belongs in `make smoke`.
Preserve every map/boot assertion and subprocess timing argument when changing
this plumbing. Trace lengths alone are not a stable invariant for asynchronous
host-driven discovery; retain raw records when investigating differences.


### Maintaining external waits

Keep the last falling sample before nominal end-T4 distinct from a sample on
that end edge. The latter cannot cancel an already required W or introduce a
wait after the decision. While waiting, sample each falling boundary and allow
T5 only at the following rising boundary after low. Preserve legal falling-edge
T5 starts when no wait was inserted. Section 5.4 and figure 5.9 are the reference
witnesses; undocumented silicon sampling circuitry is not inferred from them.

Strobe age must saturate after every programmable threshold, rather than wrap
or stall with the nominal T4 position. Calculate E from actual phase after
waiting. Keep read capture at final end-T5 and emit one response at actual cycle
completion. Run `tests.test_mem_t425_wait` and the waited native-port ROM case
when changing this logic. Core memory timing and arbitration are outside this
controller's responsibility.

### Static memory timing profiles

`rtl/t425/t425_memory_presets.vh` defines module-local source/preset constants
and table 5.9 fields. Custom fields remain the default source; a selected preset
overrides all fields. Do not forward these parameters into the CPU or hardware
wrapper while the T425 backend remains unavailable. The dedicated FuseSoC
memory timing targets expose the standalone module.

For S2–S4 zero, keep the first-T6 marker separate from nominal state position.
One-Tm T6 followed by E must produce one high Tm, then low E. Idle/reset high
is an implementation convention, rather than a recovered idle silicon trace.
Compare table 5.3 note 7 and figure 5.19 when changing this rule. Positive
coefficients and wait strobe ages retain their existing meanings.

Run the preset and zero-strobe waveform matrices, including byte masks, waits
and odd E. Cover both preset selection and custom early-write/zero configurations
in synthesis. Refresh fields now control the periodic sequencer when reference
ticks are supplied.

### Maintaining periodic refresh

Keep `clockin_tick_i` synchronous to the controller clock and documented as a
single enable per 5 MHz reference period. Do not use it as a generated clock
or silently round a non-integer clock ratio. The CPU/native interface, bridge
and internal RAM paths stay independent of this periodic sequencer.

Reference cadence reloads on a deadline; it is not delayed by memory service.
Due events coalesce into one pending bit, published at processor rising
boundaries. Clear pending at refresh T1; a deadline on that edge is consumed
by the starting cycle. Preserve the documented zero seed, ten-bit rollover
and completion increment as model conventions. The source does not establish
those hidden counter policies. Reset must cancel work without producing ready.

Do not preempt a captured normal cycle. Reserve R,R before refresh T1, drive
refresh address/indicators only from second R through T2, and release every
lane afterwards. Keep Rd/WrB inactive and Rf low through T6/E. Shared waits
must not generate native responses or alter captured read data. Zero delayed
strobes start their active waveform at T1; the R prefix is inactive by the
portable ownership convention. No CPU-wide hold belongs in this controller.

Run the refresh pin matrix and normal-cycle/preset/zero regressions after
changes. Tie the reference input low explicitly in fixtures which exclude
periodic operation. Maintain strict lint and separate synthesis coverage for
enabled timing and disabled preset 8; constant pruning must not hide either
path. The attached scheduler supplies initial refresh, configuration and
Analyse retention and external DMA. Board qualification remains separate work.

## Attached configuration ownership

Keep native transaction ownership separate from configuration and refresh.
The runtime 47-bit controller load is accepted only at a fully idle edge; it
suppresses launch on that edge and applies all fields atomically. It belongs
to the memory scheduler, not a CPU software configuration interface. Normal
ready, manual refresh done and configuration load status are separate channels.

Use power reset only for retained fields/valid initialisation. Ordinary raw
reset cancels the controller and bridge tokens but retains the last complete
selected configuration for Analyse. A partially scanned stream must not replace
it. Analyse without prior valid configuration leaves readiness low and reports
a diagnostic. Soft START must not restart physical configuration.

Pin-source configuration must retain the 144+144 ClockIn counts, actual driven
pin transitions, all 36 default-timed reads and preset precedence. Capture
MemConfig at actual end of T5, invert each bit and decode LSB first only after the
full stream. ROM high means late write; physical MemConfig high means early.
This corrects the isolated page 35 prose using table 5.10, figure 5.20 and the
tied-ground example ([SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425),
printed pages 34–38). Preserve this corrected reading and its regression
when changing the scanner.

Initialisation is one held manual request for eight cycles. The controller must start the
next first R interval at the previous terminal processor rising edge, with no native or
periodic interleaving and one final done. Quiet cycles use the same duration,
suppress pads/strobes and ignore wait. After the final done, sample request low
before publishing memory readiness. A series of eight independently rearmed
requests would add gaps and does not implement this burst contract.

The CPU startup hold is independent of link count-load and only applies before
execution begins. Raw reset continues to reach link receive logic; internal
engine RAM and reserved-register accesses remain available while held.
`memory_ready_o` crosses as a sticky level through two CPU synchroniser stages;
other attachment diagnostics are Tm-domain levels. Preserve the bridge's stable
bundled paths and common-reset contract. Do not add fabric clocks or blanket
pin synchronisers to claim board timing equivalence.

`POST_CONFIG_CLOCKIN_PERIODS=0` is a documented simulation/model default.
Neither the datasheet nor the reviewed family references quantify the
configuration-dependent delay. Keep that limitation, refresh counter model
conventions and physical DMA qualification limits explicit in documentation
and release claims.

### Analyse ROM wait is boot time

Keep `!analyse_rom_wait` in the process slice-accounting predicate. A reset
ROM descriptor is valid before bootstrap executes, so `wptr != NOT_PROCESS`
alone does not establish a running process. When reused memory is already
ready, the distinct Analyse pin hold still suppresses bootstrap execution.
Do not remove that exclusion when adding another startup hold.

The global hi/lo clock update remains independent. Do not gate all ticks with
Analyse: an ordinary running process may continue until its permitted Analyse
descheduling halt, and its execution time still counts. Ordinary instruction
memory waits also retain their process accounting. This repair excludes only
the existing ROM startup wait predicate; it changes no timer rate or memory
protocol.

Use §3.8's explicit bootstrap wait and the project's existing idle/boot slice
contract together. The implication that startup consumes no process slice is
a model accounting decision, corroborated by the independent immediate-release
comparison, rather than an undocumented silicon seed assertion. Run the
Analyse startup slice regression after editing these gates.

### Maintain external DMA ownership

Keep accepted normal/manual/refresh cycles indivisible. Outstanding refresh
precedes initial grant; new refresh debt during grant stays visible and cannot
revoke it. Quiet grant/recovery means pad OE zero and inactive Rd/WrB/S/Rf,
with RefreshPending still driven. `busy_o` includes grant; configuration cannot
load fields while DMA blocks ownership. Preserve the normal low-request rearm
and stable pending payload: a DMA grant never acknowledges a native request.

The attachment alone gates `dma_enable_i` during scan and initialisation. Its
startup handover waits for sampled request/grant before publishing readiness.
Do not lower readiness during Run DMA or add a global CPU hold: internal CPU
and link transfers remain live. Scope `dma_pending_o` to latest sampled request
OR grant, independently of a newly offered native transaction.

Keep the F0 aperture model and inclusive edge counts explicit. Four-Tm notice
is relative to end of T6 rather than a following E interval. Late notice and
reassertion during recovery need a deterministic documented model policy;
physical setup/hold and reset-time driver release remain board obligations.

Before an RTL commit, run smoke, full test, synthesis and strict documentation.
Full regression duration depends on hardware configurations, tool versions
and cache state; historical timings are not a planning guarantee. Routine CI
selects short
pin/ownership witnesses; full TVS/ISPY and synthesis remain release/on-demand.

The configured BootDMA handover starts periodic cadence even while CPU
startup readiness is LOW. Do not gate that cadence solely with memory
readiness: refresh debt must remain observable during a held-reset grant.
An actual grant blocks normal transfers and configuration loads independently
of `dma_enable_i`; lowering admission permission cannot revoke ownership.
A deadline coincident with an initial grant wins refresh priority. New debt
during an existing grant remains pending until the external owner releases it.

## Maintaining FPU helper optimisations

Keep the exponent guards, signed nine-bit bound and caller positions 31/63
consistent when changing integer checks. Preserve MinINT inclusion, positive
exclusive bounds, fractional acceptance and post-rounding checks. In shift-jam,
each selected fixed-distance stage must retain discarded information before
the next shift. Numerical bits and completion cycles are separate assertions.

Preserve both synthesis-exclusion guards on the simulation references and their
unknown-input overrides. Run the manual four-state fixture from the repository
root with Icarus and `vvp` on PATH:

```sh
python3 tests/fixtures/fp-helper-xz/check.py
```

It compiles the current modules, compares independent wide-math references and
requires mismatches from unguarded synthesis-view negative controls. Temporary
builds honour `TMPDIR`. The fixture is a manual supplement to the existing
numerical and whole-core suites; it introduces no CI tool dependency or skip.
