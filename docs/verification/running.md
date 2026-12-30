# Running checks and CI

## The pieces

The verification tools have these roles:

- `tools/golden.py` implements the *golden model*, an instruction-level
  transputer written in Python. Its semantics follow the T414 high-level
  [microcode (Brüstle, n.d.)](../reference.md#inmos-microcode). Treat it as the executable
  specification and implement each new instruction here first.
- `tools/tp_isa.py` defines the encoding and decoding tables. Independent
  assembler test vectors check these tables.
- `tools/tpasm.py` assembles the hand-written corpus programs in `tests/asm/`.
  Separate integration tests also use compiler-generated programs.
- `scripts/run_sim.py` builds and runs the Verilator model, then compares its
  commit trace against the golden model's trace.

### Four-state reset checks

Verilator is the main regression simulator. Targeted Icarus Verilog checks
exercise literal `X` propagation where the property depends on unknown state.
Verilator's mostly two-state model replaces unknowns with binary values;
its `--x-initial` and `--x-assign` options support initialisation stress testing,
but do not preserve general four-state propagation (Snyder et al.,
n.d., [Unknown States](https://verilator.org/guide/latest/languages.html#unknown-states)).

The stock multiplier intentionally leaves private partial-state registers
unreset. `tests.test_mul_block.TestMulBlock.test_four_state_reset_and_restart`
uses `iverilog` and `vvp` to check that those unknown bits cannot escape through
`done_o` or the visible result after reset. It starts with unknown operands,
cancels the operation, checks that the public result remains known zero, then
requires a fresh request to produce and hold the correct product. The Verilator
multiplier tests separately check numerical results, native completion edges,
busy isolation and reset across all three algorithms.

Run the focused four-state check with:

```sh
make test-one T=tests.test_mul_block.TestMulBlock.test_four_state_reset_and_restart
```

The shared CI HDL setup installs Icarus for this test. Required quick coverage
rejects skipped tests, so an unavailable four-state simulator fails the gate.

## Running the gates

Choose a gate for the checks you need:

```
make smoke         # pure-Python golden/unit tests, no Verilator   (a few seconds)
make test-one T=tests.test_boot   # one module
make test          # syntax + lint + full unit/corpus regression   (depends on cached builds)
make check         # syntax + lint + yosys synthesis (merge gate)  (depends on the selected profiles and tools)
make synth-check   # yosys synthesis only (minimal covering set)
make ci            # everything: test + synth-check
```

Before committing code, tests or build changes, run `make smoke`, `make test`
and `make synth-check` against the complete working source. Documentation-only
changes require strict MkDocs, `git diff --check`, link/citation review and
checks of changed command examples and tracked evidence. They do not require
hardware regression, ISPY, TVS or synthesis replay; see `AGENTS.md`.
Use `make test` during development. `make synth-check` synthesises the hardware modules: the core
(`t425_top`, in its default and `INCLUDE_T800_OPS=1`/`INCLUDE_TEST_OPS=0` configurations) and the C011/C012 adaptors. It
also checks standalone serial CRC, four-step division and inferred-DSP
multiplication. The optional core profiles cover both MOVE2D selectors with the
faster arithmetic selectors. These checks catch unsynthesisable RTL. `make lint` checks
the simulation wrappers (`soc2`, `ispy2`, `ispy_net`) through Verilator elaboration. `t425_hw`
is the separate hardware integration boundary.

Latch inference fails both gates: Verilator uses `-Werror-LATCH`, including
profiles whose other warnings are nonfatal, and every `make synth-check`
profile rejects generic or mapped latch cells with a Yosys selection assertion.
`tests/test_latch_gates.py` injects an incomplete combinational assignment
through the actual Makefile targets and checks that each gate rejects it.

`make synth-fpga` runs `scripts/check_fpga.py` to check Xilinx memory mapping
for representative zero, tiny, odd and power-of-two RAM geometries and
selected instruction configurations. This
bounded check stops at `map_ffram` before ABC, with logic cells unmapped. It does not
validate logic area, clock frequency, place-and-route, device fit or physical
operation. Record which configurations were actually checked with each
validation result.

The t425 corpus runs the top-level `*.asm` files in `tests/asm/`, `tests/sched/`,
`tests/timer/` and `tests/channels/`:

1. `tpasm.assemble_file` assembles each file to a raw binary and label listing
   in the test process.
2. The selected boot route runs the golden model for the requested test-body
   steps (`; steps=N` in the source, default 80), including complete software
   startup in the expected trace. Network cases compare each core separately.
3. The Verilator model uses the same route and records startup plus the
   requested test-body instructions.
4. The runner compares record by record: `pc, fn, op, A, B, C, Wptr` plus
   the list of `(address, old, new)` CPU writes attached to each record.

The assembler CLI delegates to the same file operation. The corpus avoids a
separate assembler interpreter for each program; binary/listing formats and
assembly diagnostics stay the same. Golden and RTL execution still run for
every program.

An interrupted move emits one record at suspension. Resumption emits no second
move record; its remaining writes attach to the next instruction record.
Scheduler switches emit no records, and engine DMA writes stay off the CPU
write channel.

A failure prints up to twenty differing fields, including the record index.
Start at that index. The runner writes traces to `sim/build/<test>/rtl.jsonl` and `golden.jsonl` for side-by-side
inspection. Generated Verilator models and their build files are cached under
the ignored top-level `obj/` directory, in separate subdirectories for each
top and parameter profile. Traces, reports and temporary fixtures remain in
`sim/build/`. `make clean` removes both trees and legacy root-level `obj_dir*`
directories.

### Reusing regression executables

The built-in `run_sim.py` models, arithmetic core and unit fixtures, selected
FP fixtures, static SystemVerilog fixtures and static C++ control fixtures use
`scripts/verilator_cache.py` to share completed executables under
`obj/test-cache/`. Test images and outputs remain private to each fixture.
The key includes effective parameter overrides, compiler flags, source
contents, included headers, build environment and toolchain identity.
The default dependency scope conservatively hashes repository RTL and testbench
trees. Audited HDL-only `--binary` fixtures use an explicit scope: listed sources
and their literal include closure are hashed, including potential include
shadows in the source, root and `-I` directories. Verilator's generated
dependency file must confirm that every consumed input was fingerprinted
before the executable can be published. This scope accepts only the audited
fixture options. Macro includes, symlink lookup paths and injected native
compiler/linker inputs are outside this scope. Unrelated source edits can
retain compatible explicit-scope builds.

Generated-HDL fixtures can pass a `GeneratedSources.capture(directory)`
snapshot as `generated_sources=` to `build_model`. The snapshot freezes relative
HDL paths and bytes before compiler outputs exist. Equal trees captured in
different temporary directories share a key. Compilation uses a private copy
with the same directory layout; source operands and joined `-I` paths are
relocated explicitly, while tracked source/header paths keep their original
lookup. The original tree and private copy must remain unchanged, and the
Verilator dependency file must validate consumed inputs before publication.

This interface retains repository dependency scope. It accepts the audited
C++ fixture flags and rejects generated native sources, unsafe paths, symlinks,
response files, injected native inputs and path-sensitive HDL constructs.
The engine-wake and current-word fixtures preserve their core-override hooks;
only selected bytes enter the snapshot, without adding the override file's
sibling directory to include lookup. The generated FP activation peer keeps
its tracked production inputs and public-port wrapper. Their build calls use
`timeout=None` to preserve the previous unbounded compilation policy.
`tests/test_generated_source_cache.py` compiles a small mixed generated/tracked
fixture to check relocation reuse and observable invalidation for generated
HDL, generated/tracked includes and a native header.

Explicit numeric selector defaults share an entry with omitted
defaults; unrecognised default expressions remain distinct. Output directory,
executable name and compiler job count do not affect the key.

A per-key lock serialises builders. A successful build publishes its executable
and provenance manifest together; failed builds and inputs changed during
compilation cannot populate the cache. Hits verify the manifest and executable
hash. Generated makefiles are discarded because they contain temporary paths.
`make clean` removes the cache. `run_sim.py` preserves its named executable
paths, such as `obj/t425_top/t425_top_sim`, with atomic symlinks to validated
cache executables. Relative targets remain valid when Docker and host tools
mount the workspace at different paths. Existing generated makefiles are not
reused. Builds that select the same legacy named path must remain serialised; these aliases do
not make the remaining build/run paths safe for parallel test workers.

The control-record, branch-timing and debugger-exchange fixtures share fixed
executable bundles through `scripts/control_build_cache.py`. The nested cache
`obj/test-cache/control-bundles/` stores 16 completed executables across three
configurations: mode 0 uses native timing, mode 1 uses accurate instruction
timing and mode 2 uses virtual ticks. Each configuration includes the audit,
trace, control probe, branch probe and debugger-exchange drivers; mode 1 also
includes the debug-control driver. The native external-memory debugger build
remains a separate `build_model` entry with its original parameters.

Each bundle fingerprints the model recipe, repository source/header inputs,
native link recipes, compiler identity and helper implementation. A per-key
lock protects publication, and reuse requires a complete manifest with matching
hashes for every executable. Generated headers, model archives and runtime
objects stay in private build staging. CI's existing `obj/test-cache/` archive
includes these nested bundles; `T425_CACHE_ONLY=1` rejects a missing or invalid
bundle with `CacheMiss`.

Selecting any one of these classes or methods requests all three bundles.
On a cold cache this adds seven native links for control records, four for
branch timing or three for debugger exchange compared with the previous
individual setup. All selected tests, runtime arguments, images, traces and
assertions still execute. Their shared runtime directory,
`sim/build/test_control_records/`, remains serialised.

The MOVE-word fixture uses `scripts/move_build_cache.py` to reuse a fixed
six-executable bundle under `obj/test-cache/move-bundles/`: native, accurate
and virtual-tick instrumented probes, a native wake driver and reset drivers
for both physical-time profiles. Its key includes both the original production driver and the
exact generated instrumentation, model/native-link recipes, repository inputs
and actual tools. Each instrumentation anchor must occur exactly once.
Matching model headers, archives and runtime objects stay in private staging;
only verified executables and their manifest are published. Cache-only misses
raise `CacheMiss` before compiling. The fixture still executes all four test
methods and 67 simulator launches, with private runtime aliases and outputs in
`sim/build/test_move_words/`; those outputs require serial execution.

Quick and manual regression CI restore this executable cache. Every selected
test still executes after a cache hit. The helper checks compatibility after
restore; the Actions archive key alone does not establish compatibility.
The workflow uses the cache action's
[restore-prefix support](https://github.com/actions/cache/blob/main/README.md#inputs)
to carry compatible executables between revisions.

`build_model(..., allow_build=False)` accepts only a validated hit and raises
`CacheMiss` otherwise, without compiling or deleting an invalid entry. The CI
policy `T425_CACHE_ONLY=1` applies that restriction to real repository builds,
including child `run_sim.py` processes. Temporary roots used by cache unit
tests retain their intentional fake builds. This policy does not change the
fingerprint. Generated-source fixtures that still call Verilator directly
remain outside this restriction. The boundary routing witness in
`TestIspyLinkRouting` uses generated-HDL snapshots and tracked native drivers
under `tests/fixtures/ispy-routing/`; edits there select the routing class.
Its ring, ring3 and all configurations retain all 256 data/valid/ACK checks.
Full network discovery remains a separate release gate.

Explicit relative `cache_dir` arguments in the general and control-bundle
helpers resolve against the caller's working directory. Both cold builds and
warm hits return absolute executable paths, so callers can launch them from
private runtime directories. With builds enabled, the general helper replaces
invalid file or symlink entries under the cache lock; removing a symlink leaves
its target untouched. Cache-only requests preserve invalid entries and report
a miss.

Multiply, divide, long-shift, NORM and BITCNT core tests submit independent cases
in batches. Each case
constructs a fresh DUT and performs the original reset/load sequence. The
scoreboards retain result, latency, alignment, flag, halt and cancellation
checks. Batch failures report the record number and complete arguments;
standalone invocations remain available for reproducing a case.
`scripts/batch_args.py` quotes arguments for the native `std::quoted` readers;
it escapes quotes and backslashes and preserves other characters literally.
The shared reader in `tb/batch_args.h` ends a record at a newline outside
quotes, so image paths can contain tabs, newlines and Unicode. The multiply
and divide compatibility tests compare standalone and batch execution with
these paths and reject an unterminated quoted record.

### Reusing hosted HDL packages

The quick, regression, packaging and performance jobs use
`.github/actions/setup-hdl-tools/action.yml` to reuse downloaded Verilator, Yosys
and Icarus Verilog packages. Icarus supplies `iverilog` and `vvp` for four-state
checks; the setup report records both executables and their versions. Standard GitHub-hosted jobs
start in fresh VMs; the cache retains package archives across those jobs
(GitHub, n.d., [GitHub-hosted runners reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
and [Dependency caching](https://docs.github.com/en/actions/concepts/workflows-and-actions/dependency-caching)).

The action refreshes authenticated APT indexes, validates restored `.deb` bytes
against the corresponding package, version and architecture hashes, and runs
the usual `apt-get install` with package recommendations unchanged. Invalid or
obsolete cached archives are removed before installation. A cache miss or a
new package version can still download packages; APT and installation failures
remain failures. The normal eight-minute quick limit is unchanged.

Cache keys include runner image version, architecture, setup implementation
and UTC ISO week. Exact keys are immutable; weekly rotation refreshes the
archive, while new package versions can cause repeated downloads before that
rotation. Only completed `.deb` files are archived, excluding locks and
partial downloads. Executable caches continue to fingerprint actual tools;
package-cache restoration alone does not prove executable compatibility.
Setup evidence is saved as `sim/build/quick-check/hdl-tools.json` and included
in the quick and performance artifacts.

The cold-continuation and package-cache comparison jobs download JSON/report
evidence with the pinned artifact action's `skip-decompress: true` input
(GitHub, n.d., [download action inputs](https://github.com/actions/download-artifact/blob/9000827ccba6bdab643e8b6fd33ac0654aef8333/action.yml)).
The action retains transport and digest verification. Each job requires one raw
archive and extracts it with Python's standard `zipfile` tool into the original
destination, avoiding the upstream extractor's deprecated `Buffer()` call.
Saved-selection and package-identity checks still run after extraction.

To measure provisioning on two fresh hosted jobs at the same source revision:

```sh
REVIEW_REF=$(git branch --show-current)
gh workflow run ci.yml --ref "$REVIEW_REF" -f validation=toolchain
```

Run these dispatch commands from a named branch that you have pushed.
The first job skips package-cache restoration, installs and saves its archives.
The second requires the exact cache key from the first job. This diagnostic
uses an isolated run/attempt generation; rerun the complete pair. Artifacts
retain setup timings,
package hashes, installed package versions and actual compiler, Verilator,
Yosys and Icarus identities. The diagnostic compares both identities and archive bytes;
its ten-minute setup-only ceiling is separate from routine quick checks.
An index refresh still uses the package network. A prebuilt tool image would
also need its own image transfer and compatibility measurements.

### Measuring hosted cache reuse

The manual `ci.yml` validation choice `performance` runs two diagnostic jobs
at the same head revision and explicit base commit. The cold job starts with an empty executable cache and saves its successful
executables under a unique run key. HDL package archives are reused separately.
The key uses the regular cache prefix so compatible entries can also seed
quick checks; the comparison's restored job requests its exact key.
The second job requires that exact archive and repeats the same smoke, lint
and selected checks. Both jobs use Ubuntu 24.04 and Python 3.11. Their
45-minute diagnostic ceiling accommodates the larger cold workload. Routine CI
uses an eight-minute fast tier and a separate cold tier as described under
[Routine PR checks](#routine-pr-checks).

Push the tested branch before dispatching the comparison. Supply a full base
commit SHA matching the intended change selection. For example, select the
pushed checkout branch and its common ancestor with `origin/main`. Check that
this is the intended comparison before dispatching:

```sh
REVIEW_REF=$(git branch --show-current)
COMPARISON_BASE=$(git merge-base origin/main HEAD)
gh workflow run ci.yml --ref "$REVIEW_REF" \
  -f validation=performance \
  -f comparison_base="$COMPARISON_BASE"
```

The comparison rejects missing or invalid bases. `selection.json` is written
before test loading and records head, base, suites, trace programs and a
workload digest. Compare those identities before comparing timings.
Artifacts also retain runner/tool versions, archive identity, ordinary and
nested control-bundle manifests, results and streaming `profile.jsonl`
diagnostics. `archive.json` lists ordinary `executable_keys` and separate
`control_bundle_keys`. Profile `control_bundle_request` events record the
mode, key, roles, validated executable hashes and hit/build/miss/failure
outcome; ordinary `cache_request` events keep their existing schema. Bundle
fingerprint and build requests are observed without extra compiler calls. The regular quick job
uploads the early selection too, including when no final results are available.
Rerun the complete comparison pair: a new attempt gets a new archive key.

An archive restoration does not guarantee executable hits: the helper still
checks all build fingerprints. Profile events distinguish a validated hit
from a rebuild of an executable that was present. Cache request time includes
fingerprinting and any build; its nested subprocess durations overlap and
must not be added to it. Build requests can be incremental no-ops. Direct
`Popen` calls and subprocesses inside Python child drivers are not intercepted;
retain that unclassified time as execution and harness overhead.

`results.json` times selected unittest execution, including fixture setup;
it excludes preceding smoke/lint and archive transfer. Use
`scripts/report_actions_runtime.py` for end-to-end job and individual step
durations. A successful diagnostic with a larger ceiling does not establish
that every routine selection completes within the fast tier's eight minutes.

## Test programs

Each program starts with its contract in comments: what it exercises and how
many steps to run. It ends in a spin loop (`end: j end`) so both sides produce identical
trailing records. Keep ordinary corpus workspaces in the configured
internal-memory window. The reserved low page is register storage; user RAM
begins at MemStart (`0x80000070`). Golden address checks and the RTL external-memory
stub have different policies outside this window.

`tests/test_current_word_coherence.py` covers fast and routed word stores, byte stores, changed prefixes and
nonaliasing stores. It checks the project's per-byte fetch contract, not
measured silicon self-modification behaviour. `tests/test_fetch_coherence.py` checks successor-word
prefetch invalidation with independently specified executed results.

To add a corpus test, write the `.asm` file, add a `; steps=N` line and run `make test`. The
runner discovers it automatically.

## The golden model's limits

The golden model implements T425 integer behaviour, the scheduler, timers,
channels and fixed-point/software-floating support. Its optional T805 FPU
implements numerical operations, stack state and priority context; the
[numerical contract](../design/t805-fpu-numerics.md) describes its scope.
Unsupported secondary opcodes raise `NotImplementedError`; optional instruction groups follow
their configuration gates. The default memory model is bounded and raises `MemoryError`
outside its supported window. This differs from the RTL external-memory
placeholder, which acknowledges accesses and returns zero for reads. The instruction model does not reproduce the attached RTL controller's
physical pin waveforms or establish board timing.

Cold timer-queue heads are unspecified. Software and test bootstraps initialise
them before enabling alarms; Analyse and `start` preserve low-page memory,
following T425 section 3.8 and Table 3.3. `tests/test_analyse_bootstrap.py` checks this lifecycle. Memory
reset clears handshake and ownership state without clearing stored contents.

## Routine PR checks

`QUICK_ARGS="--base BASE_SHA" make quick-check` runs smoke and lint, then three
real RTL programs checking primary instructions, arithmetic and RAM ordering.
The existing golden/RTL comparator checks committed results and memory writes.
It adds instruction-block unit checks and relevant assembly cases for changed
multiplier, divider, shift, NORM, BITCNT and CRC files. Optional-instruction cases
enable the T800 integer group explicitly. Changed test modules run directly;
full ISPY discovery stays a release gate even when its test code changes.

FPU module and model changes select their relevant FP unit suites plus
enabled-core numerical execution and CPU/FPU overlap tests. Stack changes also
select priority save/restore checks. Shared-core and memory-wrapper changes
include enabled-FPU execution: the default assembly corpus alone cannot cover
parameter-gated FP paths.

The selected suites and programs are printed in CI and recorded in the job
summary. Renames include both old and new paths. Shared-core, memory, link or
unclassified implementation changes broaden coverage to the existing assembly
trace corpus, without launching the complete regression. A missing or
unusable base revision uses the same visible fallback. Use `--smoke-only` for an
explicit minimal local execution probe.

Routine PR CI first runs `quick-warm`, limited to eight minutes. A missing or
invalid managed executable produces an explicit deferral, with `passed: false`
and runner exit status 75. It stops the fast attempt and starts `quick-cold`,
limited to 45 minutes. The cold tier verifies the saved head, base, suite list,
trace-program list and workload digest before running the complete selection.
It repeats the selected tests from the beginning; it does not treat a partial
fast run as completed coverage. Only successful validation saves a cache.

For tests that invoke `run_sim.py` as a child, the CLI reports a typed miss as
exit 75 and a reserved JSON record on stderr. During a cache-only attempt, the
runner recognises only this repository's script under the current Python
interpreter, with one valid record containing a cache key and repository root.
Captured stderr, including stderr merged into captured stdout, preserves this
record; uncaptured or malformed reports cannot request deferral. Ordinary
child failures retain their existing failure handling.

Assertion failures, ordinary errors, skips and unexpected successes fail
validation; they do not request a cold retry. Timeouts, cancellation, missing
artifacts and inconsistent selection evidence also cannot produce a passing
required check. The final `quick` job keeps the required check name and accepts
only completed warm coverage or explicitly deferred coverage followed by a
successful cold tier. Superseded PR runs are cancelled.
Cold-job retries use the selection artifact named by their warm parent, so
rerunning only a failed cold job retains the original workload. A missing
artifact name fails explicitly.

For a local cache-only probe, call the runner directly:

```sh
MAKEFLAGS='' PYTHONPATH=tools python3 scripts/run_quick_checks.py --base BASE_SHA --defer-cold
```

Exit status 75 means that cold execution is required. A surrounding `make`
command converts a failing recipe's status to its own status, so CI invokes
the runner directly after smoke and lint. Blank `MAKEFLAGS` matches the build
identity used by Make and CI. `scripts/quick_ci.py` validates the
exit status against the saved evidence before choosing a route. Generated
builders outside the shared helper can still compile in the fast tier; this
routing is not a global prohibition on compiler execution.

The `ci` workflow's manual **validation** input selects `quick`, `performance`,
`regression`, `synthesis`, `packaging` or `full`. Supply **comparison_base** to
`quick` when reproducing a particular change selection; an explicit manual
base must resolve to a commit. Without it, manual quick retains the visible
missing-base fallback. The full choice runs regression,
generic synthesis, FPGA mapping and HDL packaging jobs in parallel. These
heavyweight checks are not automatic PR jobs.

Full TVS and the complete ISPY topology matrix are release gates. Their manual
qualification workflow runs stock and fast profiles as separate parallel jobs,
with at most three replay workers per runner. The initial measured pilot used
sequential profiles; no elapsed-time claim is made for the parallel layout until
it is measured.

Local pre-commit requirements remain `make smoke`, `make test` and
`make synth-check`. CI's shorter feedback loop does not waive those gates.

Measured October 2026 full regressions took approximately 11–41 minutes
locally. The 25-minute two-CPU hosted measurement predates the expanded FPU
suite. Older 90-second estimates no longer represent the expanded suite. PR
timing must be measured separately from these complete gates. The short job
installs Yosys for selected fast elaboration checks; it does not run full
synthesis automatically.
