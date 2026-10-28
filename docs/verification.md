# Verification

**Run the trace comparison before completing an RTL change.** The golden model
and RTL must agree on every committed instruction and CPU memory write in the
corpus.

Use this guide to run the checks and interpret their evidence. For hardware
parameters and integration examples, see the [HDL user
guide](hdl-user-guide.md). The recorded validation stages below identify their
own configurations, revisions and artefacts. Their test counts and passing
external matrices describe those stages; they do not imply a fresh replay on
the current source. Source corrections and their discriminating regressions
are collected in [Source errata](reference-errata.md).

## The pieces

The verification tools have these roles:

- `tools/golden.py` implements the *golden model*, an instruction-level
  transputer written in Python. Its semantics follow the T414 high-level
  [microcode (Brüstle, n.d.)](reference.md#inmos-microcode). Treat it as the executable
  specification and implement each new instruction here first.
- `tools/tp_isa.py` defines the encoding and decoding tables. Independent
  assembler test vectors check these tables.
- `tools/tpasm.py` assembles the hand-written corpus programs in `tests/asm/`.
  Separate integration tests also use compiler-generated programs.
- `scripts/run_sim.py` builds and runs the Verilator model, then compares its
  commit trace against the golden model's trace.

## Booting a CPU test from simulation ROM

The shared ROM harness executes through the CPU's native external-memory
interface, with `BootFromROM` asserted.
For example:

```
PYTHONPATH=tools python3 scripts/run_rom.py --source tests/boot/rom_smoke.asm \
    --workdir sim/build/rom-smoke --steps 20 --golden
```

`tools/cpu_boot.py` assembles the source at its actual ROM address and builds
a 64 KiB image at `0x7FFF0000..0x7FFFFFFF`. The reset vector at `0x7FFFFFFE`
jumps through a trampoline to startup code. Startup uses ordinary instructions
to select the workspace, write empty timer-queue heads, and clear A/B/C before
falling through to the test. The default workspace is `0x80001000`, just above
internal RAM; allocate downwards or use negative workspace offsets for data.
Payload source must be contiguous, without `.org` directives. Relative branches
and labels are assembled at the payload's actual address.

`tb/cpu_boot.v` connects the processor to `tb/sim_rom.v`. The host installs the
ROM image while reset is held; it never writes internal RAM or reserved CPU
registers. CPU writes to ROM and reads outside the modelled window fail
explicitly. `--read-latency` changes native ROM wait cycles, independently of
the attached T425 pin-bus controller. CPU reset cancels a pending ROM response
and preserves the installed image.

The runner saves **every** committed instruction, including startup, in
`rtl.jsonl`. `--steps` counts test-body instructions from the known payload
entry, or stops when that process becomes idle. `--golden` executes the same
image from the ROM reset vector and compares the entire startup and body;
`golden.jsonl` contains the oracle records. `mem.json` is the observed word
mirror, including the loaded ROM and CPU writes. The golden register bank
starts with the RTL's elaboration-time zeros; the startup stores, rather than
the model's convenience constructor defaults, establish empty timer queues.
`tests/test_rom_boot.py` checks those writes and independently checks payload
results, wait-state equivalence, rejected ROM writes and unmapped reads.

The shared integer harness also supports parallel-link boot into internal RAM:

```
PYTHONPATH=tools python3 scripts/run_link.py --source tests/boot/rom_smoke.asm \
    --workdir sim/build/link-smoke --steps 20 --link 3 --golden
```

The host sends a real count-load primary, followed by a software loader and the
payload on the selected link. The primary captures the boot channel, establishes
a temporary workspace and empty timer queues, and receives the second stage at
`0x80000F00`. That stage receives the final payload at `MemStart`, installs the
requested workspace, clears A/B/C and jumps to the payload. No CPU preload or
boot-protocol poke initialises the RAM or timer queues. All four incoming links
are covered; on-chip transport remains parallel.

The current loader reserves the top 256 bytes during bootstrap, leaving a
maximum payload of 3,728 bytes below `0x80000F00`. The final workspace needs at
least 32 bytes above the aligned payload end. This reservation bounds bootstrap
storage; it does not reduce the hardware RAM configuration. Temporary loader
code and context remain in RAM after boot, so tests must explicitly establish
any data they require. Source payloads use their actual signed assembly origin
at `MemStart`; the raw-image API preserves already-assembled bytes.

`tb/tb_cpu_boot.cpp` drives either boot path and keeps one integer trace observer.
For link boot, both the primary and payload start at `MemStart`; the second
visit marks payload entry. `--steps` applies after that boundary. A missing
stream tail times out while the loader waits, rather than passing after the
primary's first instruction. The runner saves the stream in `boot.btl`, and the
complete instruction trace remains in `rtl.jsonl`.

`--byte-delay` adds idle cycles between offered bytes and exercises ACK
backpressure. Those cycles can advance virtual timer quanta while the CPU waits.
The existing golden stream peer pumps transfers atomically, so its full-trace
comparison does not model arbitrary boot-delay timer readings. The link tests
compare non-time-sensitive traces and separately assert that delayed boot
preserves elapsed timer time. Timer-sensitive migrations must account for this
entry phase; they must not reset clocks or discard mismatches implicitly.

The ordinary corpus and arithmetic scoreboard migration is complete. Its
scope and deferred fixtures are recorded in the
[cleanup sequence and preload inventory](design/cpu-harness-cleanup.md).

### Migrating existing instruction tests

The `run_sim.py --cpu-boot link` route accepts an already assembled
binary rather than reassembling or relocating its source. For example:

```
PYTHONPATH=tools python3 tools/tpasm.py tests/asm/sec_alu.asm \
    -o /tmp/transputer-sec-alu.bin
PYTHONPATH=tools python3 scripts/run_sim.py --top t425_top --cpu-boot link \
    --prog /tmp/transputer-sec-alu.bin --entry 0x80000070 --steps 80 --golden \
    --workdir sim/build/sec-alu-link
```

The route preserves device identity, T800 instruction selection, arithmetic
configuration and final memory assertions. It writes the transmitted `boot.btl`
and compares complete `rtl.jsonl` and `golden.jsonl` streams, including startup.
`--steps` counts payload instructions after verified entry. The route accepts
MemStart and the debugger entry at `0x80000080`. Debugger entry uses a small
vector while preserving the body's raw bytes and addresses. The final loader
jump qualifies entry before service pins become active, so an address shared
with the primary cannot consume the body budget early. Unsupported loopback
controls fail explicitly. FP capture uses the dedicated FP-enabled general-driver
route described below.

`tests/test_sim_t425.py` owns explicit selections for ordinary instructions,
scheduler and timer programs, and the reviewed reset/service-pin cases. The
channel corpus uses software setup and real peers; `four_link_concurrent`
uses a separate two-core ROM fixture with all four parallel lanes connected.
A separate reviewed extension selection boots `sec_t800_move2d` with T800
instructions enabled. Quick checks use the same selection and prewarm the matching
link-boot model variant, including T800 profiles.

The START corpus case uses `--boot-runs 2`: the host offers the second stream
only after an actual START retirement. RAM and the START handoff's register
values survive into that bootstrap; both complete startup traces are retained.
The repeated-boot route requires inactive service pins, both complete transfers
and a final halt. A truncated warm stream must fail.

Cold Analyse uses a count-loaded straight-line setup with Analyse asserted
through real reset. Setup contains no descheduling instruction, preserving the
body's intended first halt boundary. This prepends setup to the raw body and
therefore requires explicit `--relocatable-payload` acknowledgement. Use it only
when the body tolerates relocation; the runner does not repair absolute code
references. Analyse is asserted through reset, so the existing RTL and
reset-latched golden reading agree for this qualified case. The live-pin
interpretation remains unresolved; the migration does not change
`tools/golden.py` to conceal a live-pin/reset-latch disagreement.

Eight arithmetic CPU suites (29 CPU configurations) use their existing C++ scoreboards with the shared
parallel-boot helper. Their raw payload files retain the original PC alignment
and independent expected results. A generated `.boot` sidecar supplies the
matching count-load stream; these are test outputs, not tracked references.
The helper verifies stream/payload agreement, normal entry state and complete
receipt before handing control to the accepted-decode measurement loop.

Accepted-decode latency, unchanged pending registers, retirement results,
error and halt behaviour, and reset cancellation remain independent assertions.
External tick accounting includes bootstrap cycles. A reset test reboots the
same processor and preserves the intended RAM/mirror history; it must not
zero hardware clocks or assume pristine RAM at payload entry. Each reset epoch
retains its complete startup and body trace under the ignored
`sim/build/cpu-boot-traces/run-XXXXXX/epoch-N/` directory, relative to the
current working directory (normally the repository root). A unique `run-XXXXXX`
directory is allocated per host process; its epoch counter spans batch cases
and resets.
This keeps profiles and repeated executions separate. Each directory contains
`payload.bin`, `boot.btl`, `source.txt` (quoted original image and executable
paths) and `trace.jsonl`. The helper prints the artifact directory to stderr
and flushes each committed record, so failure paths retain completed work.
`CPU_BOOT_ARTIFACT_DIR` selects another artifact root. Pending writes without a
retirement are not emitted as fictitious instructions. All eight fixtures
create matching sidecars, including batched and restart images.
The migration passes 356 smoke tests, 938 full regression tests (8 optional
toolchain skips), all 19 synthesis profiles and strict documentation checks.
Recent artifact sets were also checked for complete traces and matching payloads.

The ordinary MOVE matrix in `tests/test_move_words.py` uses the generated
instrumented general driver with real parallel-link boot. Its 28 cases run
under both timer policies. Full startup/body traces remain in
`sim/build/test_move_words/cases/`, with the transmitted stream and golden
trace. Independent MOVE accepted-decode latency, physical word strobes and
word-path suppression checks remain. Pin/link wakes, timer preemption and
reset-cancellation probes in that module migrate separately in PR4. Their
copy source and reserved-bank setup now execute through ordinary instructions,
with complete startup/body traces retained. Pin/link wakes preserve partial-copy
and cursor-save assertions, timer wakes retain the continuous offered tick
calendar, and reset cases retain word-read/write strobe cancellation checks.

Sixteen ordinary edge classes explicitly select link boot through
`tests/core_edge_utils.py`. Their original body-indexed assertions remain,
preceded by a checked full bootstrap. PR4 adds reviewed timer, ALT and register-byte
classes individually. PR5 migrates FP classes through the general driver.
CALL/RET/LEND and ordinary branch/prefetch probes
also use link boot. PR4 migrates their sensitive control cases separately,
retaining explicit micro-operation fault stimuli where needed.

The general `tb/tb_t425.cpp` driver accepts `--link-stream` and selects its
parallel boot lane with `--boot-link 0..3` (default 0). This lets control-bundle
and FP tests keep their existing executable family and internal observation
probes. Link mode excludes direct preload and unsupported loopback/service-pin
combinations; FP capture is supported on an FP-enabled build. Startup remains
part of the complete CPU trace.

### FP CPU harness boot

PR5 is in progress. The shared stack, numerical, predicate, sequence and
preemption fixtures execute real link startup before their existing FP programs.
`--max-instructions` counts payload retirements; FP issue/completion indices
remain global across startup and warm bootstrap. The existing observer queue
checks completion PC, opcode and owner workspace. A final pending job drains
without an extra CPU retirement, including when no CPU trace file is requested.
The version 1 FP schema is unchanged.

For a small FP program, create and assemble the input before running the same
public trace-diff route with both instruction gates enabled:

```sh
cat > /tmp/transputer-fp.asm <<'ASM'
ldc 0x9c
fpentry
fpldzerosn
fpldzerosn
fpldzerosn
fptesterr
stopp
ASM
PYTHONPATH=tools python3 tools/tpasm.py /tmp/transputer-fp.asm \
    -o /tmp/transputer-fp.bin
PYTHONPATH=tools python3 scripts/run_sim.py --top t425_top --cpu-boot link \
    --prog /tmp/transputer-fp.bin --entry 0x80000070 --steps 100 \
    --t800 --t805-fpu --golden --workdir sim/build/fp-link-example
```

This retains `boot.btl`, full integer traces and `rtl_fp.jsonl` /
`golden_fp.jsonl`, and checks both streams. Shared FP suites preserve their
existing software-initialised comparison boundary; constructor values are not
silicon reset guarantees. Their raw pre-initialisation observations remain
available under `sim/build/cpu-boot-traces/fp/` with replay commands and outputs.

The four dedicated SV fixtures use `tb/fp_parallel_boot.vh` and
`tests/fp_sv_boot.py`. They transmit the explicit 3472-byte code/data window
`0x80000070..0x80000dff`, leaving the real loader/context region at
`0x80000f00..0x80000fff`. External timer ticks remain low as in the original
fixtures. The helper checks the loader exit, full payload DMA mirror and an
unmeasured first LDC before the existing timing scoreboards run. It retains
canonical CPU traces, reset/write/FP events, global completion identities and
memory snapshots at each boot boundary. Integer bootstrap must leave the FP
bank unchanged. Native-memory tests retain their exact FP transfer counts.

Activation tests boot on Link3 so their runtime Link0 peer remains independent.
START cancellation sends a second real stream without overwriting its retained
RAM flag or input data. The atomic golden division cannot represent a job that
hardware cancels before completion: the cancellation fixture therefore checks
literal retained operands and each zero-load transition, then compares complete
FP frames with golden after full stack initialisation. It also checks owner,
opcode, indices and controls throughout; no frames are discarded.

Lifecycle reset tests retain their 250-cycle cancellation/retention interval
while the receiver waits without a stream, then receive a full second bootstrap.
All startup remains captured. Standalone FPU module tests and observer protocol
stubs remain independent unit coverage.

Throughput and current-word coherence tests use `test_cycles` from
`tb/tb_cpu_boot.cpp`: the inclusive interval from the first payload retirement
to the last, alongside `test_records`. This is a retirement window, not total
boot time or the execution latency of the first instruction. Throughput still
compares two body instruction counts to assert its steady-state rate.
Coherence tests retain fast/routed variants and literal result assertions.
Their full streams and traces remain under `sim/build/throughput/` and
`sim/build/current-word-coherence/`; the unsigned identity link test retains
its artifacts under `sim/build/device-id-link/`.


## Running the gates

Choose a gate for the checks you need:

```
make smoke         # pure-Python golden/unit tests, no Verilator   (~1 s)
make test-one T=tests.test_boot   # one module
make test          # syntax + lint + full unit/corpus regression   (depends on cached builds)
make check         # syntax + lint + yosys synthesis (merge gate)  (~3 min)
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
four-executable bundle under `obj/test-cache/move-bundles/`: real- and
virtual-tick instrumented probes plus wake and reset drivers linked against
the real model. Its key includes both the original production driver and the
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
`.github/actions/setup-hdl-tools/action.yml` to reuse downloaded Verilator and Yosys packages. Standard GitHub-hosted jobs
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
gh workflow run ci.yml --ref work/test-harness-improvements -f validation=toolchain
```

The first job skips package-cache restoration, installs and saves its archives.
The second requires the exact cache key from the first job. This diagnostic
uses an isolated run/attempt generation; rerun the complete pair. Artifacts
retain setup timings,
package hashes, installed package versions and actual compiler, Verilator and
Yosys identities. The diagnostic compares both identities and archive bytes;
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
commit SHA matching the intended change selection. For example, this compares
the harness branch with its original base:

```sh
gh workflow run ci.yml --ref work/test-harness-improvements \
  -f validation=performance \
  -f comparison_base=757f81e68275fac168293d785682fb5a17008cc8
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

## Two-core tests

Use the optional `soc2` harness (Phase 4b) for programs that exchange data over a
cross-wired parallel link. Its two images live together so the single-core
discovery never picks one up on its own:

- `tests/channels/soc2_exchange/core0.asm` sends 8 bytes on Link1.
- `tests/channels/soc2_exchange/core1.asm` receives them on Link2.

`rtl/simulation/soc2.v` joins the two cores port-to-port (core0 Link1 to core1 Link2) with no glue,
and `tb/tb_soc2.cpp` records one trace per core. Assemble both images, then run the
pair on a shared clock and compare each trace against `tools/golden_trace2.py`.
The runner builds a canonical stream for each core and sends it through the
unused host Link0 endpoints. The direct Link1/Link2 connection stays parallel;
complete startup records remain in both trace comparisons:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/channels/soc2_exchange/core0.asm -o sim/build/soc2_core0.bin
python3 tools/tpasm.py tests/channels/soc2_exchange/core1.asm -o sim/build/soc2_core1.bin
python3 scripts/run_sim.py --top soc2 --golden \
    --prog  sim/build/soc2_core0.bin --prog2 sim/build/soc2_core1.bin \
    --entry 0x80000070 --entry2 0x80000070 \
    --steps 400 --workdir sim/build/soc2_exchange
```

`tests/test_soc2.py` drives this under `make test`. The golden pair co-steps round-robin: machine 0,
then machine 1, skipping any halted machine, and ending when both halt. One
step is one committed instruction or one idle iteration, and idle iterations
emit no trace records, so each core's record sequence is independent of the
interleaving. Engine DMA writes stay off the CPU write channel, so the receiver
reads the payload back into its workspace to make the transfer visible in its
trace.

The same cross-wire also bootstraps a core. `tests/channels/soc2_boot/` holds a sender (`core0.asm`) and a tiny
payload (`core1.asm`): core0 boots through its host link and sends `[N, code...]` through its hard output
channel on Link1. Core1 starts in link-boot mode with no RAM image, so its
engine boot receiver count-loads the stream to MemStart and runs it there. The
harness option `--boot-core1` enables core1's boot receiver; `tests/test_soc2_boot.py` drives it:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/channels/soc2_boot/core0.asm -o sim/build/soc2_boot_core0.bin
python3 tools/tpasm.py tests/channels/soc2_boot/core1.asm -o sim/build/soc2_boot_core1.bin
python3 scripts/run_sim.py --top soc2_boot --golden \
    --prog  sim/build/soc2_boot_core0.bin --prog2 sim/build/soc2_boot_core1.bin \
    --entry 0x80000070 --steps 400 --workdir sim/build/soc2_boot
```

The golden oracle `tools/golden_trace_soc2_boot.py` attaches a sink to core0's Link1 transmitter,
acknowledges each byte, and feeds the completed stream to a `BootReceiver` on core1, so
the two per-core traces diff as before. The sink also checks that the bytes
which actually crossed the link equal core1's intended image, so a passing run
proves the transfer rather than two unrelated programs both running.

Boot, serial-adaptor, C012, TVS and ISPY drivers do not privately initialise
timer heads. Programs arrive unchanged through their original boot routes.
`tests/test_c012_parallel.py` and `tests/test_ispy_transport.py` additionally
write heads and RAM through the real POKE protocol, perform a real reset, then
PEEK the retained values. ISPY checks its final memory dump against those actual
writes; reserved-register writes are observed separately from RAM DMA without
adding hardware ports.

The hard-channel corpus dispatch in `tests/network_boot_corpus.py` uses real
peer CPUs. Its four-link case uses `tb/four_link_pair.v`: two genuine ROM boots,
all four lanes directly connected, and all eight original local workers.
Software posting order and completion tokens establish the communication
sequence. The test compares every CPU/write record and checks all 16 readback
words, 16 payload bytes per lane in each direction and one additional outgoing
completion byte per lane. ROMs, both full traces, memory dumps and accepted-byte
logs remain under `sim/build/cpu-boot-traces/soc2/`.

## CPU/engine memory arbitration

Internal user RAM is `mem_core`, with CPU data accesses on port A and instruction
fetch sharing port B with engine DMA. The engine has priority over fetch. A
same-word access involving a write on both physical ports is serialised in
favour of the CPU; the engine retries when ready is withheld.

`tests/test_mem_core_protocol.py` exercises the public memory ports at depths
3, 29, 257 and 1024 words. It checks all 16 byte masks on both ports,
concurrent writes to different words, collision retries, engine/fetch
ownership, read-data holding through idle and write cycles, consecutive fast
reads, and reset retention. Existing geometry tests cover disabled and
single-word RAM. The byte-bank WRITE_FIRST results are internal; these tests
check the unchanged request/ready and last-read behaviour exposed by
`mem_core`.

External requests share the single-outstanding `mem_arb` port. The arbiter grants CPU
priority on a same-cycle tie and holds ownership until backend ready, so an
in-flight transfer is never pre-empted. The default simulation backend is `mem_ext`,
which acknowledges transfers and returns zero on reads. Hardware integrations
can select the native interface or the attached T425 memory wrapper. The core normally
freezes in `StEngPump` during engine service, so the arbiter's priority behaviour needs
a direct block-level test.

`tests/test_mem_arb.py` (with `tb/tb_mem_arb.cpp` and `tb/tb_mem_arb.v`) tests the arbiter directly: it drives both masters
against a two-clock backend and checks that the CPU wins a same-cycle tie, that
an engine-only transfer completes, and that a late CPU request cannot pre-empt
a granted engine transfer.

## Serial link tests

`rtl/t425/links/link_serial.v` (Phase 4c) implements the serialiser that converts between the core's
parallel link lane and the Inmos bit-serial wire. Its framing, acknowledgement,
and backpressure rules are checked at bit resolution against an independent
Python oracle, `tools/serial_link.py`, rather than at instruction level.

The wire protocol follows [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425), section 7. The
quiescent line is low. A data byte is sent as a high start bit, a one marker
bit, eight data bits least-significant-bit first, and a low stop bit. An
acknowledge is a high start bit followed by a zero bit. The marker bit selects
the frame length: one starts an 11-bit data frame, zero a 3-bit acknowledge
frame.

The wire timing is defined by two parameters:

- `CLKS_PER_BIT` sets the bit rate as a division of the reference clock. A
  40MHz reference with `CLKS_PER_BIT = 4` gives 10Mbit/s; `CLKS_PER_BIT = 10`
  gives 10Mbit/s at 100MHz.
- `OVERSAMPLE` sets the sample spacing and must divide `CLKS_PER_BIT`.
  Values of at least three select a three-sample majority centred on the bit,
  with spacing `CLKS_PER_BIT / OVERSAMPLE`. Values one and two select the
  existing single-sample path. The complete majority window lies inside each
  bit, allowing the receiver to recognise the next start edge immediately
  after a full stop bit.

`tb/tb_link_serial.cpp` is a bit-level harness with two builds. The single build drives one
serialiser from a per-cycle stimulus file and dumps its pre-edge outputs, so
the golden model can be replayed and diffed cycle for cycle. The pair build
(`tb/link_serial_pair.v`) cross-wires two serialisers at the pins and drives both parallel TX
sides, auto-acknowledging received bytes.

`tests/test_link_serial.py` builds both harnesses and checks:

- Bytes complete framing round trips in both directions with per-byte
  acknowledgement.
- Two serialisers exchange identical bytes through a pin loopback and
  complete each transfer.
- The receiver rejects a missing stop bit, a spurious start glitch, a flipped
  marker bit and an ACK in place of data. It produces no spurious byte and
  resynchronises before the next valid frame.
- Adjacent DATA/ACK and ACK/DATA pairs complete without extra idle clocks,
  including while an incoming byte remains unconsumed. Every reference-clock
  offset within a bit period is exercised with payloads `00`, `55`, `80` and
  `FF`; assertions check the byte, one TX retirement and the outgoing frames.
  The additional parameter pairs are (5,5), (9,3), (12,4), (12,6) and (15,3).
- Isolated one-clock glitches at every payload-bit centre are outvoted by the
  other two samples for each majority-sampled configuration above.
- The oversampling and bit-rate combinations include 40MHz / 10Mbit/s with
  `CLKS_PER_BIT = 4`, and 100MHz / 10Mbit/s with `OVERSAMPLE = 10`.

The main sweep runs over `CLKS_PER_BIT`/`OVERSAMPLE` pairs of (4,4), (4,2),
(4,1), (6,3), (12,3), (8,4), (8,8), (8,1), (10,10), (16,8), (16,16) and (40,8).
The loopback runs over (4,4), (4,1), (6,3), (12,3), (8,8), (8,1), (10,10) and
(40,8). The build directory is `sim/build/link_serial/`, and the Verilator models are cached per
parameter set under `obj/`.

## C011/C012 link adaptor tests

The Phase 5 adaptor wraps the Phase 4c serialiser in an IMS C011/C012 link
adaptor. The C011 has two modes, and the C012 is the C011 in Mode 2. Mode is a
static pin on the real part, so the design chooses it when elaborated, not at
run time. `rtl/adapters/c011_serial.v` is the complete adaptor: it instantiates `link_serial` and one of two front
ends, selected by its `MODE` parameter. `rtl/adapters/c011_mode1.v` is the Mode 1 peripheral interface
(I0-7/IValid/IAck and Q0-7/QValid/QAck); `rtl/adapters/c011_mode2.v` is the Mode 2 bus interface (the
register file, D0-7, RS0-1, RnotW, notCS and the two interrupts). `rtl/adapters/c012.v` is a thin
pin wrapper over the Mode 2 core that adds the bidirectional D0-7 bus and the
LinkSpeed pin.

`tools/c011.py` is an independent, cycle-accurate model of the two front ends, written from
the behaviour in [SGS-Thomson Microelectronics (1995a)](reference.md#sgs-thomson-c011) rather than from the RTL. `tb/tb_c011.cpp` drives one front end
from a per-cycle stimulus file and dumps its pre-edge outputs, so the golden
model can be replayed and diffed cycle for cycle. The front ends are tested
without the serialiser, which the earlier serial-link tests already cover on
its own, so a failure points at the front end rather than the wire.

`tests/test_c011.py` covers:

- the Mode 1 input handshake: IValid, the DATA frame, the returned
  acknowledgement, then IAck
- the Mode 1 output handshake: a DATA frame, QValid, QAck, then the outgoing
  acknowledgement
- Mode 2 register reads and writes for all four registers, including Invalid
  selectors
- data-present and output-ready transitions, including InputInt and OutputInt
- the reset state
- a round trip between Mode 1 and Mode 2 adaptors over a bit-serial engine
  (`tb/c011_pair.v`)

The round-trip build writes to `sim/build/c011/`; the front-end models are cached under `obj/c011_*`.

The [host adaptor interface](hdl-user-guide.md#host-link-adaptors)
describes the chosen status-register write rule and static LinkSpeed handling
where the datasheet leaves those details unspecified.

### Direct parallel host adaptor tests

`tests/test_c012_parallel.py` tests `rtl/adapters/c012_parallel.v` without
serial framing. The standalone harness `tb/tb_c012_parallel.cpp` checks
transmit backpressure and stable data, receive acknowledgements issued only
after a host read ends, and consecutive identical bytes with either one
valid-low clock or continuous valid between them. A held chip-select read checks that the next core byte
cannot change the data bus before deselection. Further scenarios cover a
256-byte bidirectional stream, status and interrupts, and reset with traffic
pending followed by new traffic.

`tb/c012_parallel_boot.v` connects the same adaptor to Link0 of a real
`t425_top`. Its harness, `tb/tb_c012_parallel_boot.cpp`, uses host register
polling to poke and peek RAM and count-load `tests/boot/boot_exec.asm`.
Assertions check returned words, untouched RAM, CPU hold before loading,
first instruction at `MemStart` and the program's expected stores. This
exercises boot service replies and executable loading through the host bus.

Run the focused tests with:

```sh
make test-one T=tests.test_c012_parallel
```

`make test` includes these regressions. `make lint` elaborates the direct
adaptor, and `make synth-check` synthesises it independently with its shared
register front end. These checks establish simulation behaviour and generic
synthesis, without establishing placed FPGA timing or a physical host-card
interface. See the [parallel host bus contract](hdl-user-guide.md#direct-c012-parallel-host-interface).

Set `SIM_WAVES=1` to build the harness with FST tracing; the runner then writes `sim/build/<test>/waves.fst`,
which GTKWave opens directly:

```
SIM_WAVES=1 make test
gtkwave sim/build/smoke_direct/waves.fst
```

## Boot-from-link tests

The boot tests (Phase 4d) check boot-from-link over the parallel link interface
and, from Phase 4d-2, end to end over the bit-serial wire. The boot receiver
lives in the link engine, not in CPU microcode: `rtl/t425/links/link_boot.v` is instantiated inside `rtl/t425/links/link_engine.v`
and owns a link's RX lane, the peek-reply TX lane, and the engine RAM port
until the load completes. `t425_top` holds the core in its fetch state while boot
reception is in progress and releases it at MemStart (0x80000070) once the
engine signals completion.

The link engine is split into two levels. `rtl/t425/links/link_port.v` is one physical link: its TX/RX
lanes plus the DMA state and handshakes for its two hard channels (out channel
`hc = LINK_IDX`, in channel `hc = 4 + LINK_IDX`), with the channel numbers and ALT scan positions derived
from its `LINK_IDX` parameter. `link_engine` instantiates four of them and keeps only the
cross-link coordination: it routes the CPU token to the addressed link,
arbitrates the single engine RAM port (one out send read and one in consume
write per transport pass, lowest link index wins), and scans the eight
channels' pending events in channel order. The extraction preserves behaviour:
the same tests pass before and after.

Each core has one central boot receiver. The first bootstrap message may arrive
on any link, as specified by [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425), section 3.5. The first control byte that
arrives commits the core to that link; all further address and data bytes
travel on it. No priority among links is published, so the RTL uses a
deterministic first-arrival scheme (the earliest byte wins; a same-cycle tie
goes to the lowest link index). While boot is committed to one link, a byte
arriving on any other link is retained (latched) with no acknowledge and is
later consumed by a normal `in` from that link, exactly as the datasheet
requires.

The protocol follows [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425), sections 3.5 and 3.6. The first byte on the
chosen link is the control byte:

- A value greater than 1 gives the number of bytes to load. The receiver
  writes the following bytes to MemStart, then the core starts there as a
  low-priority process. It sets A=B=0, C to the bootstrapping link's
  input-channel word, and the workspace immediately above the loaded code.
- A value of 0 requests a poke. The receiver accepts four little-endian
  address bytes and four little-endian data bytes, then writes the word.
- A value of 1 requests a peek. The receiver accepts four little-endian
  address bytes, then sends the addressed word back in little-endian order
  on the same link's output lane.

Any number of pokes and peeks may precede the count-load, all on the committing
link.

`tb/tb_boot.cpp` is the iserver-like host peer: it drives the RX lane and the peek-reply TX
lane, performs the control-byte protocol, then lets the core run and records
the commit trace. It loads no image through the RAM port (only
software-initialised timer-queue heads), so a successful run proves the bytes
really arrived over the link. With `--race-win`/`--race-lose` it drives two peers at once to
exercise the cross-link arbitration.

`tools/boot.py` is the host-peer and boot-receiver golden model, and `tools/golden_boot_trace.py` runs it and emits
the CPU trace in the harness format. `tests/test_boot.py` drives both and checks:

- The golden model handles count-load, poke, peek, workspace rounding and
  little-endian peek replies.
- A count-loaded program executes with the same RTL and golden trace,
  including its writes.
- A peek reads back a poke on the same link.
- Peeks also work on Link2 and return zero for an untouched location.
- In a race between links 3 and 0, the first link-3 byte boots the core.
  The engine retains the losing link-0 byte without acknowledging it until
  a normal `in` consumes it. The loaded `tests/boot/boot_race.asm` reads the
  byte back so its value appears in the trace.

Run a boot trace-equivalence check directly with:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/boot/boot_exec.asm -o sim/build/boot_exec.bin
python3 scripts/run_sim.py --top boot --golden \
    --prog  "$PWD/sim/build/boot_exec.bin" \
    --entry 0x80000070 --steps 12 --workdir sim/build/boot_exec
```

Boot DMA writes are engine-side, so they never appear on the CPU write channel.
The host peer seeds the harness's RAM mirror with the bytes it sent, so the
write-channel old values match the engine's real writes.

### Top-level serial boot (Phase 4d-2)

`tb/tb_boot_serial.v` closes the loop between the parallel boot path and the Phase 4c serialiser:
it instantiates the real `t425_top` with `link_serial` on physical Link0, and a second `link_serial`
acting as the host peer's wire front end, the two cross-wired at the serial
pins. The C++ peer (`tb/tb_boot_serial.cpp`) drives the host serialiser's parallel side with the
same sections 3.5 and 3.6 control-byte protocol as `tb_boot`, so every bootstrap byte
really crosses the wire as Inmos start/data/stop frames before the engine loads
it. The run is selected with `--top boot_serial`; with `--golden` the CPU runner compares the commit
trace against `tools/golden_boot_trace.py`. Identical records show that this serial transfer lost or
duplicated no bytes.

`tests/test_boot_serial.py` checks:

- A count-loaded program executes over the wire with the same trace as the
  golden boot model and a parallel boot of the same image.
- A poke/peek round trip returns varied bit patterns from core to host.
  This catches duplicate reply bytes; an
  all-zero or all-one payload would miss it.

Run one directly with:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/boot/boot_exec.asm -o sim/build/boot_serial_exec.bin
python3 scripts/run_sim.py --top boot_serial --golden \
    --prog "$PWD/sim/build/boot_serial_exec.bin" \
    --entry 0x80000070 --steps 12 --workdir "$PWD/sim/build/boot_serial_exec"
```

### Booting a real occam `.btl` end to end (Phase 4d-2b)

The `--raw-prog` mode streams a whole file onto the link with per-byte flow control.
Streaming a real `.btl` runs the Inmos loading protocol itself: the engine boot
receiver count-loads the 240-byte primary bootstrap to `MemStart`, the CPU starts it
with `C` set to the boot link's input-channel word (`Link0In`, `0x80000010`),
and the primary bootstrap loads the rest of the image through the hard
in-channel.

`tests/test_occam_btl.py` compiles `tests/occam/compute.occ` with the
D7205A toolset and checks program-level equivalence. The resulting `.btl` is
a generated build output, not a checked-in test input:

- The RTL halts after the same number of instructions as the golden model:
  11231 for `compute.btl`.
- Final on-chip RAM matches the golden model word for word, including the
  eight results from `compute.occ`. Loader DMA bypasses the CPU-write mirror,
  so the harness dumps the `mem_core` user RAM array directly. The
  `/*verilator public*/` annotation exposes it to C++ without affecting
  synthesis.
- Every commit record matches in pc/fn/op/A/B/C/Wptr and write *new* values.
  The test excludes write *old* values because loader DMA bypasses the CPU
  write channel.
- If the pahihu t4 emulator is installed, its final processor state matches
  the golden model. The emulator boots at `MemStart = 0x80000048`, contrary
  to the datasheet's `0x80000070`, so the test reruns the golden
  model at the emulator's base. It compares `IPtr`, `WPtr`, `AReg`, `BReg`
  and the four queue pointers exactly.

The emulator has no non-interactive memory-dump path: `save_dump` only fires on a real
`Error` flag, and the `sp_core` SP request needs analyse mode plus an iserver client. The
final-memory comparison is therefore RTL against the golden model; the emulator
cross-check covers the register and queue-pointer state.

With the occam toolchain installed as described above, build the raw stream
and run it directly:

```sh
scripts/build_occam.sh compute
python3 scripts/run_sim.py --top boot_serial --workdir "$PWD/sim/build/btl" \
    --raw-prog "$PWD/sim/build/occam/compute.btl" \
    --entry 0x80000070 --steps 20000
```

Simulation ROM boot and the general CPU driver have separate Verilator object
directories (`obj/rom_boot`, `obj/t425_top`); builds reuse immutable cached models.

## Hardware event channel (Phase 7c)

The T425 hardware event channel (`EventReq`/`EventAck`/`EventWaiting`; [SGS-Thomson Microelectronics, 1996a](reference.md#inmos-t425), section 6) has
instruction, pin and guard tests:

- **Golden unit tests** (`tests/test_event_channel_golden.py`): an `in` on hc 8
  parks the process, stores its descriptor and raises EventWaiting; EventReq
  high wakes it (word cleared, EventAck high, EventWaiting low); EventAck
  follows EventReq low; `enbc` on the event channel does not raise
  EventWaiting.
- **Trace corpus** (`tests/asm/sec_event.asm`, `; eventreq=1`): the RTL trace
  matches the golden model record-for-record across the park and wake.
- **Pin test** (`tests/test_event_pins.py`, `tests/pins/event_pins.asm`): the
  real `t425_top` is driven with EventReq initially low, then high, then low
  again; the harness records every EventWaiting/EventAck change (`--pins-out`) and
  the test asserts the figure 6.1 handshake.

`tests/test_event_alt.py` checks both priorities, readiness before and during enable, parked guards,
a competing skip guard, and held-request rearm. ALT readiness does not
acknowledge the event: the pin checks require Ack only after a consuming input.
The instruction tests also check the shared State.s wake path rather than
treating the event word as an ordinary soft channel.

Event at `0x80000020` is a core service channel, not a ninth link-engine channel or
ordinary software rendezvous. EventWaiting describes a blocked input, not an
enabled ALT guard. Reset ignores a held request until it goes low. A consuming input
acknowledges the next request; an ALT guard alone does not.

## ISPY host-link transport (Phase 7f)

`INMOS-ispy` is the Inmos network spy: host tools for booting and diagnosing transputers
over a link. Its byte-level link layer wraps device `read`/`write` calls, so a
simulated core connects through its parallel byte lane.

`tb/tb_ispy.cpp` is a Verilator harness for `t425_top` that exposes Link0's parallel byte lane (`link0_in_*`
/ `link0_out_*`) over an AF_UNIX `SOCK_STREAM` socket. It speaks a small framed protocol: `D`
carries host to DUT bytes, `d` carries DUT to host bytes, and `R`, `A`, `E` and
`Q` reset, pulse Analyse, query the Error pin and quit. The harness prints
`LISTEN <path>` before it accepts, so a test can synchronise.

`tb/verilatorlink.c` implements ispy's LINK API (`OpenLink`/`ReadLink`/`WriteLink`/`ResetLink`/`AnalyseLink`/`TestError`) on top of the same
protocol, so ispy's own tools can be built against it with `LINKMODULE=verilatorlink` without changing
the submodule.

`tests/test_ispy_transport.py` drives the transport as a host link tool would: it resets the core, pokes a
word through the boot receiver and peeks it back (both directions of the lane),
then count-loads a program and checks the first commit trace record is at
MemStart.

`tests/test_ispy_topologies.py` requires exact full maps for all five topologies: `single`, `line`, `ring`, `ring3` and
`all`. The cyclic maps pass with correct hard ALT State.s notification at Wptr -
12, the soft-input wake repair and START polling of already-received bytes. A
zero exit status alone does not establish complete discovery.

Full module loading overlaps five independent simulator/client pairs while
keeping the three public unittest methods, their assertions and class fixtures
serial. Each pair has private socket/trace paths. All workers finish before
cleanup; failfast also releases resources for cases left unrun. Direct class
or method selections retain their existing work. Clock/read-timeout policies
are unchanged. Host arrival and final disconnect can vary timer values,
scheduler writes and terminal trace length between runs; see the
[retained-trace investigation](investigations/test-harness-performance.md#retained-traces-and-bounded-ispy-overlap).

The scheduler repair clears stale `ch_run_after` state when a soft input parks in `StChanW`.
Previously, a worker could resume without its feeder running and rendezvous
with its own descriptor. Independent timed and untimed regressions in `tests/test_soft_channel_alt.py` fail
before this change and pass after it. Earlier full `ring3` results used an
incorrect State.s offset at Wptr + 12; the current result uses the reference
`HandleChannelRequest` offset -12.

Timer-queue deletion also reloads the surviving head's Time.s before installing
the next deadline. `tests/test_timer_delete_deadline.py` wakes one of two queued ALT receivers through a channel:
the other timer must remain asleep until its own deadline. Before the missing
`StDistD5` read was restored, it ran at clock 6 instead of 201.

`TALTWT` also reads State.s after clearing the selection word. The independent
ready-guard regression in `tests/test_taltwt_ready.py` verifies that an already-ready guard skips
parking and leaves the documented Ready value in Creg. A missing `StTaltwt2` memory
read previously used stale bus data.

Software `START` must also poll bytes already received on the link inputs in
ascending link order ([Harriman (1988)](reference.md#harriman), section 2). A retained
nonwinning byte stays unacknowledged during the first bootstrap. On START, its
port shadow releases ownership to the next bootstrap while the sender continues
holding the wire byte. `tests/test_start_buffer.py` checks two successive boots, the selected link,
execution and exact-once wire ACKs.

Before the START repair, node 1's helper received 27 bytes: 24 bytes from the
earlier bootstrap and three identity bytes. Its comparisons against 3 and 24
both failed. This describes the observed stream; it does not assign a timing
cause. The START repair prevents that old bootstrap block from being delivered
to a later normal-input helper.

The network harness also supports controlled timing experiments. Build the
usual model with `scripts/run_sim.py --top ispy_net --topology ring --build-only`. Pass `--link-delay 28` to the printed executable to delay each offered
byte by 28 processor clocks, including both host directions. Bytes remain owned
by their source until ACK; this adds latency without a queue. Zero delay
preserves the direct connection. `--link-trace-out links.jsonl` records consumed bytes with their cycle,
source node and link, bounded by `--max-link-events` (default 100000).

The `run_sim.py --top ispy_net` command defaults to elapsed processor-clock timers. `--ispy-timer external` selects this
policy explicitly; `--ispy-external-tick` remains its legacy alias. Its harness `--tick-period 20` supplies one
tick per 20 clocks, corresponding to a nominal 20MHz processor and 1
microsecond timer tick. Keep `--clock-mhz` equal to `--tick-period` for this interpretation. `--ispy-timer virtual`
selects instruction/copy/idle quanta instead, using a separate `_virtual_tick` cache.
Direct Python calls to `scripts.run_sim.build()` retain their existing RTL parameter defaults. The
legacy single-node `--top ispy` harness needs runtime `--clk-mhz 20` for elapsed-clock timers;
legacy `--top ispy2` remains virtual-only. Use `ispy_net --topology single` or `line` for the corresponding
elapsed-clock network. Vary timer policy independently of byte delay: delayed
transfers alone do not establish serial-link equivalence or a particular speed
ratio. The harness prints a `TIMING` JSON record with the configuration and cycles.

Host `ReadLink` deadlines use simulated processor time. `OpenLink` first negotiates
demand-read protocol version 1 with the simulator. Each read sends its
requested byte count and timeout duration; the simulator buffers output,
returns up to that count and terminates the reply with completion or expiry.
The LINK API timeout is in tenths of a simulated second: timeout 40 allows 4
simulated seconds, or 80 million processor cycles at 20MHz. Nonpositive API
timeouts retain the previous 10-second default. One deadline covers the whole
read; receiving partial data does not extend it. Bytes at the deadline are
included. Expiry returns the partial count or zero, rather than a negative
result that ISPY could misinterpret.

All three ISPY harnesses accept `--clock-mhz MHz` to declare the nominal processor frequency
used for read deadlines. The single-node harness uses its existing positive `--clk-mhz`
setting, or 20MHz when unset; the two-node harness defaults to 20MHz. `ispy_net`
defaults to its `--tick-period` value (20). An explicit `--clock-mhz` overrides these defaults. This
frequency is independent of measured wall-clock throughput and of
instruction-driven versus external RTL timer policy. The read cycle counter
includes reset clocks and never resets during a connection.

`T425_HOST_WATCHDOG_MS` sets a separate wall-clock watchdog, default 300000 milliseconds, for a
complete read or protocol query. Partial frames and bytes do not restart it. It
detects a hung simulator, socket failure or unusable transport, reports a
transport fault and closes the connection; it does not report simulated expiry.
The former `T425_READ_TIMEOUT_MS` workaround is removed. Keep the harness cycle limit and overall
test-run watchdog as independent bounds.

The negotiated extension uses `V`/framed `v` for version 1, `r` followed by a
little-endian 32-bit count and 64-bit timeout in microseconds, framed `d` data
and framed `t` with status 0 (complete) or 1 (expired). `P`/framed `p` queries
readiness without consuming bytes. Legacy raw clients that omit negotiation
retain the original unsolicited `d` frames. Clients using the C LINK adapter
require the new simulator capability; rebuild both sides together.

The recorded negotiated-read matrix passed all 32 cases with no timeout
overrides. Each row below requires the exact complete map, T425a parts and zero
exit codes from both processes. External timers use period 20; the separate
wall watchdog uses its 300-second default. At most three independent harnesses
run concurrently.

| Topology | Instruction-driven timers, delays 0/14/28/56 | External timers, delays 0/14/28/56 |
|----------|---------------------------------------------|----------------------------------|
| `line` | All four pass | All four pass |
| `ring` | All four pass | All four pass |
| `ring3` | All four pass | All four pass |
| `all` | All four pass | All four pass |

The longest
case took 110.228 seconds of wall time; no semantic timeout depends on that
runtime. That stage passed 354 regression tests, including 16 deadline/protocol
tests and five actual RTL checks. The initial external matrix's host timeouts were misleading: even its
fourfold per-read allowance could expire before a simulated response, after
which the host mishandled negative read returns. Those controls isolated the
RTL repairs; the negotiated protocol now establishes the same complete
discovery using simulated-time read deadlines. The tested byte delays do not
reproduce the earlier missing-edge failure.

At zero delay, captured gaps between consumed network bytes have a minimum of
six and a median of nine processor clocks. At a nominal 20MHz, an 11-bit
serial data token takes 11 clocks at 20 Mbit/s or 22 clocks at 10 Mbit/s; ACK
traffic may overlap. These observations do not establish a fixed speed ratio
between the parallel and serial interfaces.

## The golden model's limits

The golden model implements T425 integer behaviour, the scheduler, timers,
channels and the fixed-point/software-floating support exercised by TVS1. The
six support instructions missing in the initial baseline are now implemented.
Unsupported secondary opcodes raise `NotImplementedError`; optional instruction groups follow
their configuration gates. The default memory model is bounded and raises `MemoryError`
outside its supported window. This differs from the RTL external-memory
placeholder, which acknowledges accesses and returns zero for reads. Physical
external memory behaviour remains Phase 8 work.

Cold timer-queue heads are unspecified. Software and test bootstraps initialise
them before enabling alarms; Analyse and `start` preserve low-page memory,
following T425 section 3.8 and Table 3.3. `tests/test_analyse_bootstrap.py` checks this lifecycle. Memory
reset clears handshake and ownership state without clearing stored contents.

## Memory reset and collisions

`tests/test_memory_reset.py` exercises the memory backends without an image load first. It starts
control state nonzero, resets pending transfers, and checks that accepted
writes survive reset. This prevents Verilator's usual zero startup from hiding
missing control resets.

The memory collision tests cover fast and routed CPU accesses against engine
reads/writes, plus a CPU store against fetch. They require a withheld response
on collision and the correct data after retry, independent of FPGA-specific
read-during-write behaviour.

## Copy interruption checks

`tests/test_move_wakes.py` checks event and link wakeups during 1D and 2D copies, exact byte values
and addresses after resumption, and soft-channel peer completion. `tests/timer/timer_softcopy_preempt.asm` compares
complete RTL/model traces for a timer interrupt during a soft rendezvous.

The existing trace convention emits one instruction record even when a copy is
suspended. That record contains the writes completed before interruption;
resumed writes accompany the next committed instruction. Tests therefore check
the saved cursor and final data separately from the record count.

## ROM instruction-byte entry

`tests/test_bootfromrom.py` checks the ROM entry state through the ordinary
simulation wrapper. The first trace PC is `0x7FFFFFFE`, while the memory bus
fetches the containing word at `0x7FFFFFFC`.

`tests/test_rom_entry_bytes.py` supplies a functional two-cycle external ROM
model through the existing memory interface. The entry word contains different
instructions in its lower half and `nfix 15; j 0` in its upper half. Correct
execution skips the lower bytes, commits the jump with trace PC `0x7FFFFFFE`,
then executes the target at `0x7FFFFF00`. This distinguishes the instruction
entry byte from the aligned fetch address.

The fixture covers ordinary entry, external reset, `start`, ROM Analyse hold
and release, and a genuine parallel-link bootstrap. It checks the link image's
workspace and channel register before an `ldc` pops that register. These cases
run with stock and fast algorithm profiles, each with accurate timing disabled
and enabled. Golden tests independently check the jump and reset lifecycle.
The ROM model verifies core entry and fetch behaviour; it does not implement
or validate the physical T425 memory controller or ROM configuration scan.

## Analyse lifecycle tests

`tests/test_analyse_bootstrap.py` drives Analyse and reset on an already running core, checks the retained
A/B values and flags, and exercises ROM hold/release and link bootstrap. It
also preserves stale timer heads across the restart, initialises them in the
loaded program, and verifies a fresh tin. Initial preparation uses real Link3
boot; warm reset uses the original raw count-load so no startup routine erases
the retained state before observation.

### Control-harness migration status

PR4 is complete: 363 smoke tests, 956 full tests with eight optional toolchain
skips, all 19 synthesis profiles and strict documentation checks passed. Scheduler image construction lives in
`tb/scheduler_image.h`, with model-specific entry checks in
`tb/scheduler_boot.h`. `tests/test_scheduler_boot_image.py` compares the C++
bootstrap stream byte-for-byte with the Python builder at transfer boundaries.
The six scheduler C++ drivers execute setup through real boot while preserving
literal queue, alias, saved-context, write-order and accepted-decode assertions.

Timers advance according to each fixture's offered tick calendar through
bootstrap and body execution. `tests/test_timer_rate.py` derives its slice
bounds from external pulse counts, prior worker jumps and public context-save
writes. Timer-register readings are checked against that calendar; they do not
supply the expected slice duration. Fixtures whose physical stimulus deliberately
withholds ticks until TIN waiters are armed retain that policy during bootstrap.

Debugger context exchange uses software stores for its bank and real RUNP for
priority entry. Internal timing cases retain their instruction occupancy checks.
Response-delay cases use the native external RAM handshake, including byte-lane
boot DMA, stable requests and exact bank read/write counts. The testbench no
longer clears BRAM pending bits to manufacture those waits.

Analyse lifecycle tests boot initial setup on Link3, leaving Link0 available
for the transfer under inspection. Software establishes deliberately stale
queue heads before the halt. The later warm-reset count-load is kept raw: it
must expose retained Analyse A/B, queue heads and pending DMA before subsequent
software initialisation. Replaying the ordinary startup at that boundary would
erase the state being tested.

Some safety probes deliberately inject an internal reset collision or a memory
stall at an otherwise inaccessible micro-operation boundary. These remain
explicit module fault stimuli after genuine software setup. They are distinct
from ordinary workspace, register, queue or program initialisation. For link
boot, mid-save reset checks expect `StStart` (110), while continuing to assert
cleared control state, suppressed writes and bootstrap ownership.

The ROM entry lifecycle uses immutable simulation ROM and software setup.
`tb/cpu_setup_rom.vh` emits software setup into immutable simulation ROM for
`tb/tb_timer_resume.sv` and `tb/tb_scheduler_resume.sv`. These fixtures withhold
the external tick source until the third unsuccessful low timer-walk comparison;
the CPU clock and memory responses continue normally. The subsequent offered
ticks expire the already armed high timer deadline, or EventReq wakes the parked
high process. This deliberately controlled stimulus replaces the earlier
continuous-tick setup and direct alarm injection. No CPU timer is reset or assigned
a new phase. Checkpoint, alarm, continuation, reset and Analyse assertions remain.
MOVE wake/preemption/reset probes now boot their software setup and retain their
independent partial-copy, cursor, ordering and reset-strobe checks. The dedicated
MOVE2D word probe executes RUNP and a complete 4 KiB fixture-copy MOVE from
immutable ROM, preserving all guard bytes and exact body timing checks. Event
pin cases retain body-relative 100/400-clock pulses and full startup trace
comparison. Virtual-timer CALL/RET/LEND/CJ probes boot from simulation ROM,
avoiding blocking link-loader idle quanta while preserving their relative code.
They compare the global retirement count divided by 64 with the timer, including
an original baseline and a 50-LDC software prefix that crosses the first
64-quantum boundary; clocks are not seeded.
Transport fairness retains explicitly labelled internal port/service-due fault
stimuli after software architectural setup. Control-record/branch diversion
probes passed their focused checks and the complete regression. FP, network and
ISPY migrations are complete. Loader removal is phase seven; retirement and
observation separation follow in phases eight and nine.

## Link ownership and command checks

`tests/test_boot_wire_handover.py` connects the engine to real serialisers and tests delayed ACKs, active
DATA, offers not yet captured and new normal output on every port. Software
reset cases cover DATA, ACK wait, queued offers and deferred DMA. Boot tests
also check progress on unrelated ports.

`tests/test_link_rearm_ack.py` connects every output port in turn to a real
parallel boot receiver. It asserts re-arm with ACK already high, raises ACK
within the re-arm cycle, and delays ACK until new producer data is queued.
Each case requires exactly one control byte and two payload bytes, the exact
receiver RAM writes, and no replay. A host timeout bounds combinational
non-convergence; the first two cases also fail Verilator's convergence check
on the previous RTL.

`tests/test_engine_wake_pc.py` checks RunRequest and ReadyRequest after taken `j` and `cj` at all four byte
alignments. The saved Iptr must contain the branch target, and the low-priority
process must not run its fallthrough.

`tests/test_core_link_commands.py` checks delayed command completion and state holds caused by memory
transfers. It requires one token per operation and prevents stale replies or
early instructions from passing the wait.

## FPGA memory mapping gate

`make synth-fpga` runs a bounded Xilinx xc7 memory-mapping check. Whole-wrapper checks cover
the default, optional-instruction and synchronised-tick branches at 1024 words.
Focused memory probes cover 0, 1, 29, 257, 1001, 1537 and 4097 words.
An explicit `--memory-only` run can also probe 1024 words. `--ram-words`
accepts any integer depth in the architectural range; `FPGA_ARGS` can request
a larger configuration matrix.

Post-map optimisation removes unused register-bank read-mux padding. Detailed
connectivity checks remain asserted and reject combinational loops. The gate
fails on missing tools, timeouts, unresolved memories, insufficient BRAM
capacity or absent BRAM at depths of 256 words or more. Smaller arrays may
map to distributed RAM or registers. Reports identify their
scope and stop before ABC; unmapped logic counts are not LUT estimates or
timing results. Board placement, routing and external-bus validation remain
separate work.

## External TVS1 silicon references

Michael Brustle's TVS1 exercises arithmetic and related instructions with
recorded transputer results. Keep the unpacked suite outside this repository;
the runner reads its programs, inputs and reference files in place.

```sh
make tvs1 TVS_DIR=/path/to/unpacked/tvs
# Equivalent command, with optional case selection or a sampled survey:
python3 scripts/run_tvs1.py --tvs-dir /path/to/unpacked/tvs --workers 3
python3 scripts/run_tvs1.py --tvs-dir /path/to/unpacked/tvs --cases add mul --sample 32
```

The default selects all 54 cases in `one/ref/t425a.cmd` and every input packet. The simulator
uses `INCLUDE_T800_OPS=1` for the seven additional instructions present in the T425 references,
and `SELF_TICK=0` with one external tick per 20 processor clocks. TVS1 remains separate
from `make test`; ordinary regression tests exercise the runner with original fixtures.

Results go to `sim/build/tvs1/results.md` and `results.json`. The matrix reports requested coverage, inputs
consumed, output records compared, raw mismatch counts and the first differing
input. Each case retains the observed output and run statistics. Reusing a case
directory clears only the runner-generated files, so old failure replays cannot
accompany a new passing result. Failures receive a bounded single-input replay
trace; a diagnostic failure cannot replace the primary outcome. References,
boot programs and inputs are identified by hashes. Reusing an executable
requires a matching build manifest. The three workers run separate simulator
processes and output directories; model compilation is shared and uses two
jobs.

Comparisons are byte-exact and unmasked. After the expected response, the
harness observes 10,000 additional cycles and rejects extra output. Sample
passes are labelled separately from full passes. A failed program may consume
only its first packet; its row must not imply that all requested vectors ran.
Most outputs contain A/B/C and `testerr`, whose value is one when Error is clear. `postnormsn`
instead consumes four words and returns workspace W0 as its fourth output. `alt`
and `talt` each have a special 40-byte response.

The initial T425A baseline had 41 matching cases and 13 raw failure rows. The
six missing instructions (`fmul`, `cflerr`, `ldinf`, `unpacksn`, `roundsn` and `postnormsn`) are now implemented
without an FPU and each passes its full silicon-reference corpus. MinInt
remainder negative one now returns zero without raising Error, following the
[Inmos (1988)](reference.md#inmos-acwg) remainder erratum; division still reports overflow for that pair.

Raw compatibility choices are documented in [Architecture](architecture.md).
[Inmos (1988)](reference.md#inmos-acwg) leaves several C outputs and exceptional results undefined. The
implementation reproduces observed T425A divider, multiplier and shift tails,
exceptional division results, long-shift count 65 and noncanonical part-word
sign extension. These choices keep every comparison byte-exact; they do not
extend the formal instruction guarantees.

The combined replay at that stage passed all 54 cases byte for byte, consumed
all 3,179,360 input packets and rejected missing or extra output. Smoke, the
354-test regression, generic synthesis and strict MkDocs also passed, including
the simulator-time host reads. The FPGA BRAM checks and full replay used
matching RTL and TVS1 harness sources. All five ISPY topology maps were
complete, and all 32 timing cases passed. The external suite remains outside
the repository; use the TVS1 runner described above to generate a fresh matrix.

The three-worker local replay took 358.167 seconds using a prebuilt simulator
while regression ran concurrently; summed case durations were 978.398 seconds.
These are local execution timings, not GitHub Actions usage. A CI pilot must
measure setup, compilation, suite execution and whole-job time on its runner.
Publish the Markdown matrix in the job summary and retain JSON and failure
diagnostics as artefacts, including when the suite fails. Select a durable
external TVS download and checksum before enabling that workflow.

## Shifter timing selection

Serial `shl`/`shr` execution is the default. Select algorithms explicitly:

```sh
python3 scripts/run_sim.py --top ispy_net --topology line \
  --ispy-external-tick --shift-algorithm serial --crc-algorithm serial --build-only
```

Accelerated builds use separate caches with `_barrel` and `_crc_parallel` suffixes; select them
with `--shift-algorithm barrel` and `--crc-algorithm parallel`. Run the network harness with `--tick-period 20 --clock-mhz 20` for a nominal 20MHz
processor. The selectors are also available for the single-core, timer,
link-boot and two-core processor harnesses. The serial boot integration wrapper
also forwards both selectors and the accurate instruction timing parameter to
its processor.

`tests/test_shift.py` checks both block implementations, intermediate one-bit results, completion
edges, operand latching and reset cancellation. `tests/test_shift_core.py` independently checks
architectural results and `n + 2` execution clocks from final opcode acceptance
through commit, including word alignment, counts above 32, and external ticks
during a long shift.

ISPY's CPU estimate times a shift by 1,000 places. Virtual `SELF_TICK` values cannot
measure its processor-clock latency; use external ticks for that experiment.
ISPY's link-rate column is bytes per second, calculated from a 256-byte
transfer. This rate comes from the target timer, not host wall clock: the
shipped `type32.h` firmware consumes one warmup byte, executes `ldtimer` at byte offset `0xd7`,
receives 256 bytes, and executes `ldtimer` at `0xe5`. It returns their difference as a
two-byte statistic, and `check.c:getstats` computes `256e6 / duration`. Root tests enqueue all 257 bytes in
one host frame; forwarded tests send tag 9 and the parent firmware outputs 257
bytes. `SELF_TICK=1` durations count virtual quanta, so values such as 32 Mbyte/s are not
elapsed-cycle throughput. At a nominal 20MHz, elapsed time is processor cycles
divided by 20 cycles per microsecond. Parallel-interface rates do not establish
physical serial-link throughput. Correct shifter timing alone does not validate
every instruction's latency or the complete CPU calibration interval.

With iterative SHL/SHR and external ticks every 20 processor clocks, all five
ISPY topologies (single, line, ring, ring3 and all) passed their exact maps.
Every node reported `T425a-20`. Root link rates were 4.7MB/s and forwarded rates 2.0
MB/s with zero added byte delay. These observations validate this calibration
workload, rather than every instruction or physical serial link. The tracked ISPY tests check complete maps and process exit codes.

### CRC checks

`tests/test_crc_block.py` checks serial and parallel CRC implementations against an independent
bit-step oracle. `tests/test_crc_core.py` checks 112 algorithm, operand and opcode-alignment cases,
including 35/11-clock serial timing, one-clock parallel timing, architectural
registers, unchanged Error, external ticks and no memory writes. Two further
cases cancel serial operations by reset.

### Native multiplier checks

The initial multiplier stage used these checks; later algorithm stages extend
their coverage.

`tests/test_mul_block.py` checks 21,874 standalone multiplier operations against native integer
arithmetic, including short signed operands, carry, completion edges,
busy-request rejection and reset. `tests/test_mul_core.py` checks 170 instruction cases with
independent Python integer results: LMUL33, native PROD early exit, MUL/FMUL33,
all final-opcode alignments, external ticks, register stability, sticky Error,
HaltOnError transitions and cancellation. These native measurements exclude
prefixes and instruction-fetch waits. The separate instruction-timing tests
verify accurate-mode overhead.

### Aligned MOVE checks

`tests/test_move_words.py` compares 56 full instruction traces against the golden model in real and
virtual timer modes. It checks `2*w+8` clocks for 4/8/16/32/64 bytes, aligned
forward/backward overlap, byte-order write tuples, boundary selection and
fallback. Pin/link wakes before a read and between read/write, three real timer
deadlines, and reset in all four word-copy phases check exact cursor journals,
complete ordered resumed bytes and a single MOVE record. External-range
fixtures use the existing zero-return stub; they establish unchanged fallback
selection, not arbitrary external-memory wait behaviour. The pre-existing
unaligned +1 overlap disagreement is excluded from this word repair and remains
a reference/golden-model investigation.

## Audited instruction timing mode

Build a processor harness with `--accurate-instruction-timing 1`; its executable uses an `_accurate` cache suffix.
For a nominal 20MHz ISPY network with stock algorithms and elapsed
processor-clock timers:

```sh
python3 scripts/run_sim.py --top ispy_net --topology line \
  --ispy-external-tick --accurate-instruction-timing 1 --build-only
```

`tests/test_instruction_timing.py` checks 792 independent result/timing cases across modes 0 and 1 and all
final-opcode alignments, including positive/negative PROD, FMUL rounding
branches, Error/HaltOnError, external ticks, accelerated algorithm bypass and
reset immediately before commit. [Architecture](architecture.md) lists the
covered instructions and timing that remains outside this mode.

TVS1 accepts the same explicit mode and records it in the JSON and Markdown
matrix. Builds have separate caches; reuse rejects wrong-mode or mode-less
manifests even when source and executable hashes otherwise match:

```sh
TVS_DIR=/path/to/unpacked/tvs
make tvs1 TVS_DIR="$TVS_DIR" \
  TVS_ARGS="--accurate-instruction-timing 1 --workers 3 --output-dir sim/build/tvs1-accurate"
```

TVS compares silicon-reference outputs, not instruction-cycle measurements. An
accurate-mode TVS pass therefore complements the independent timing tests; it
does not establish timing coverage for the rest of the ISA.

The earlier reference-timing validation passed all 54 full TVS1 cases
(3,179,360 input packets) with accurate instruction timing enabled. It also
passed 374 regression tests and 33 ISPY topology/timer/pacing cases: one
single-node external-timer case, plus line, ring, ring3 and all topologies with
virtual or external timers and byte delays of 0, 14, 28 and 56 clocks. The
recorded results establish functional
compatibility for those cases; timing coverage remains limited to the
instruction table in [Architecture](architecture.md).

### Priority response checks

`tests/test_scheduler_timing.py` drives a synchronous high-priority Event into an already armed waiter while
a low process executes DIV, MUL, serial SHL32 or aligned MOVE. It checks
architectural results and saved state before timing bounds, and exercises both
instruction-timing modes and low runnable queue sizes 0/1/2. It also restores
zero-valued registers/flags and resets during save. The reference 58-clock
maximum is a comparison for these isolated internal-memory cases; the harness
does not model physical pad synchronisation or establish a bound under
arbitrary transport traffic.

### Timer continuation checks

`tests/test_timer_resume.py` checks long low-priority insertion/deletion walks interrupted by either an
external high timer or a synchronous high Event. The high task executes its own
timer operation, so overwriting live scratch state discriminates a real saved
continuation from a merely delayed walk. The full-top fixture uses ordinary
mem_core responses, checks canonical save slots, successor PCs, exact queue
write ordering, head-deadline rearming and one original low commit. A reset
during suspension checks cancellation. Virtual timer corpus tests continue to
check atomic golden trace equivalence.

### Transport fairness checks

`tests/test_transport_fairness.py` drives actual low-priority link DMA with ordinary RAM and wire handshakes.
It checks high timer/Event progress before both 256-byte transfers drain,
including an in-flight accurate DIV case. It asserts byte order, DMA
address/lane/data, request stability, at most four issued pulses per real-time
burst, full-pass retirement before CPU credit, no CPU/engine memory overlap and
reset during a beat. Virtual-mode runs check that handlers still follow
complete transport drain.

### Scheduler overhead checks

`tests/test_scheduler_overhead.py` checks final-opcode acceptance, architectural commit and first
successor-byte acceptance separately. It covers RUNP/STOPP occupancy, both
timing modes, queue links, save slots, zero/flag restoration, reset after an
activation read, boot hold and reserved-bank routed fallbacks. The event
samples use internal memory and synchronous core requests.

### Control-flow trace checks

`tests/test_control_records.py` compares complete CALL/LEND instruction and ordered byte-write records
against the golden model in native, accurate and virtual modes. It checks all
final-opcode/target alignments, loop count cases, nested calls, nonzero
registers, stack/code aliases, reset in new states, engine arrival and slice
resumption. Timing observations separate commit from accepted successor byte.
The external-memory read-zero stub is not a RAM-backed golden comparison
target; routed behaviour remains covered independently.

### Branch timing checks

`tests/test_branch_timing.py` checks accepted final byte, commit and accepted successor byte separately
across all direct-target and opcode alignments. It compares complete golden
records, repeated prefix-crossing loops and virtual ticks, and checks reset
during padding, Analyse, engine arrival, slice/j0 diversion and Event/timer
diversion of decode.

### Speculative-fetch validation record

The speculative-fetch ownership repair completed its recorded validation. At
revision `a601844`, accurate-mode TVS1 passed all 54 cases and 3,179,360 input
packets. Its ISPY matrix passed 32 of 33 cases: the fully connected
external-timer, zero-delay case stalled at the root probe during the 600-second
run. A diagnostic rerun of the same binary passed. A bounded traced run reached
the second node probe before its cycle cap; its decoding and byte streams were
correct. Preserve the original matrix as failure evidence.

The branch fixture independently exposes stale decode after an invalidated
speculative fetch (an intended LDC 7 became J 0). Fixing that defect does not
by itself establish the cause of the original network stall. The fresh full
accurate-mode TVS1 and 33-case ISPY results use matching repaired sources and
executables. The ISPY matrix includes the single-node external control and four
topologies under both timer policies at delays 0/14/28/56.

| Final evidence | Recorded result |
|----------------|---------------------|
| Frozen revision | `3f1c13d` |
| Smoke, full regression, generic synthesis and strict docs | 165 smoke, 392 regression; synthesis passed; strict docs checked before commit |
| FPGA profiles, RAM geometries and accurate-stock profile | Standard profiles and RAM sizes 0/256/512/1024/2048/4096 pass; accurate-stock profile maps one BRAM at 1024 words |
| Full accurate-mode TVS1 | 54/54 cases, 3,179,360 packets, full byte-exact comparison |
| 33-case ISPY | 33/33 exact maps, both process exit codes zero |

The formerly failing fully connected, external-timer, zero-delay case also
passed two separate runs with the repaired sources. The original failure
was recorded, but its causal instruction trace was not captured. All five topologies required exact complete maps.

Earlier matrices belong to their recorded revisions. Functional acceptance, isolated timing coverage, pre-ABC BRAM
mapping and physical board validation are distinct claims. No result here
establishes whole-ISA timing or serial-link equivalence.

The memory-arbiter harness also holds an old backend ready high while offering
a fresh CPU, engine or simultaneous request. It requires no completion before
the request edge and checks fresh response data afterward. The original arbiter
fails all three cases; grant-qualified responses pass them and the existing
priority/ownership checks. The FPGA gate's flattened detailed loop check
remains enabled; simulation and generic synthesis alone did not detect this
dependency.

The branch fixture also checks engine activity on the speculative completion
edge. It requires the accepted target instruction to match the loaded word for
direct and conditional branches and GCALL, and checks demand refetch after a
discarded sequential marker. A six-edge withheld backend response checks that
the core waits even after an intent marker clears. The original accurate branch
path could interpret stale architectural read data as the target instruction.
This isolated reproduction does not establish the cause of every ISPY stall.

## Scheduler priority/queue validation

The clean scheduler contract separates accepted final opcode, architectural
commit, first successor-byte acceptance and terminal idle entry. `tests/test_scheduler_matrix.py` compares
864 fixtures per mode with the Python golden model: complete trace identity,
ordered writes, queue links, registers, save descriptors and successor PCs
before exact timing. It covers both priorities, empty/singleton/multiple queues
and prefix/fetch alignments. Idle paths have no finite successor deadline.
Synthetic NotProcess cases exercise idle dispatch branches. Do not reuse
synchronous RUNP budgets for asynchronous service or resumable MOVE/IO/timer
contexts.

The independent focused matrix passed all 1,728 fixtures. `tests/test_scheduler_safety.py` checks 29
one-clock Analyse requests, hard and soft reset on an ENDP count-write edge and
an 80-clock stall beyond the timing counter saturation point. `tests/test_scheduler_alias.py` compares 36
ENDP record/code alias cases with golden writes and context, including actual
overlap with a live prefetched successor. That stage passed the required gates:
165 smoke tests, 399 regression tests, synthesis and strict documentation.
Standard FPGA profiles/RAM geometries and the accurate stock profile passed.
The full pass followed correction of the old overhead probe. At the 399-test checkpoint, fresh accurate-mode TVS1 and ISPY
acceptance awaited the continuation repair and final source freeze. The later
`dca0a83` validation below completes that acceptance. Earlier matrices identify their
own revisions and cannot validate later repairs. Recovered-ROM cycle inference
and measured RTL occupancy must remain separate from independent silicon
evidence, which is not available here.

`tests/test_scheduler_resume_timing.py` checks 12 MOVE cases per mode, including aligned/unaligned internal cursors
and external-source fallback. Its 16 genuine timer cases interrupt actual
insertion/deletion walks with high timer/Event service, terminate through
STOPP/ENDP, and keep or redirect the public saved successor. Two reset and two
one-clock Analyse probes cover the continuation pad. They check original
high/low trace identities, ordered writes, saved state, completion and
inclusive checkpoints before timing.

That stage passed the required gates: 165 smoke tests, 401 regression tests,
synthesis, strict docs and additional standard/accurate FPGA checks. The full
TVS1 and 33-case ISPY acceptance used matching RTL from `dca0a83`. TVS1 passed all 54 cases and
3,179,360 packets byte-exact, without masks or sampling. ISPY passed 33/33
exact maps with zero process exits, including all four topologies under both
timer policies and delays 0/14/28/56 plus the single-node control. The public
elapsed-timer CLI reports `T425a-20` and `2.8M bytes/sec`, and rejects inconsistent clock/timer
periods. Two additional fully connected, external-timer, zero-delay runs
passed. The final stage passed its gates: 165 smoke tests, 401 regression
tests, synthesis and strict documentation. Standard FPGA profiles and supported
RAM geometries passed; the accurate stock profile mapped one BRAM.

These historical results describe `dca0a83`; rerun the tracked validation
scripts to establish acceptance for another revision. TVS aggregate case wall time is 1,492.046 seconds
under shared local load, which is not GitHub Actions usage. A CI pilot must
measure actual job minutes. Functional acceptance and recovered-reference
checkpoint timing remain distinct from whole-ISA cycle accuracy and physical
serial-link/board evidence.

## Parallel-link receive launch experiment

`tests/test_link_throughput.py` drives the standalone engine through complete 256-byte receive, transmit
and simultaneous transfers. Its synchronous memory model checks stable
outstanding requests, exact addresses and byte enables, and input ACK only when
the corresponding write retires. Additional cases stall memory, pause transport
steps, withhold output ACK and reset an outstanding receive before starting a
fresh transfer. A separate CPU ResetRequest check verifies that the command
waits for the captured write to retire while transport pumping is paused.

With an always-serviced engine and two-clock memory, capturing an incoming byte
and launching its write on the same step reduces the receive gap from four
clocks to three (1,024 to 768 clocks for 256 bytes). Transmit remains four
clocks per byte; simultaneous traffic remains five clocks per byte in each
direction. These isolated measurements exclude processor scheduling. The
accurate-instruction, elapsed-timer single-node ISPY measurement rises from 2.8
to 4.3MB/s at nominal 20MHz. ISPY includes scheduling overhead and prints
rounded rates; this comparison does not establish physical serial throughput.
Reproduce the isolated engine measurements with `tests/test_link_throughput.py`.

The branch experiment passed all 17 accurate-instruction, elapsed-timer ISPY
cases: a single-node control and line, ring, three-node ring and fully
connected networks at delays 0/14/28/56. Each case requires exact full map
agreement and zero exits from both processes.

The branch passed the required gates: 165 smoke tests, 409 full regression
tests, synthesis and strict documentation. The external full TVS1 acceptance
above belongs to its recorded scheduler revision; this experiment does not
claim a new full TVS1 replay.

## Multiplier algorithm verification

`tests/test_mul_block.py` checks both shift-and-add and radix-4 Booth choices against an independent
integer oracle. Each choice covers 23,746 operations, including unsigned
high-bit operands, short signed operands with nonzero addends, carry, random
inputs, exact completion edges, poisoned busy inputs and reset cancellation.
`tests/test_mul_core.py` checks MUL, PROD, LMUL and FMUL across both algorithms and both instruction
timing modes, byte alignments, external timer ticks, sticky Error, HaltOnError
and reset during execution. For Booth the expected execution cost is identical
with instruction timing on or off: 18 clocks for full products, and the short
group count plus one for PROD. The stock accurate costs remain MUL38, LMUL33
and FMUL35/40.

The Booth configuration passed the full external TVS MUL, PROD, LMUL and FMUL
cases: four cases, 281,600 packets, byte-exact with no sampling or masks.
Standalone Yosys generic synthesis reports 1,552 cells
for shift-and-add and 2,718 for Booth; this is not FPGA LUT utilisation or
measured maximum clock frequency. Use `scripts/check_arithmetic_fpga.py` for a fresh resource comparison.

A fresh fully connected ISPY model with Booth selected and accurate instruction
timing enabled also passed exact full-map discovery with zero exits from both
processes.

The multiplier stage passed the required smoke gate (165 tests), full
regression (414 tests), synthesis and strict documentation. The accelerated
synthesis profile explicitly selects Booth, while the default profile covers
shift-and-add.

## Divider algorithm verification

`tests/test_div_block.py` checks both divider options with 20,513 cases each: valid
quotient/remainder oracles, boundary and random inputs, deterministic
out-of-domain recurrence results, exact 32/16 iteration counts, busy restart
and reset cancellation. `tests/test_div_core_algorithms.py` uses 113 vectors across both algorithms, both
timing settings and all four byte alignments. It checks signed results, LDIV
high-word boundaries, DIV's quotient-parity C tail, zero/overflow errors,
sticky flags, HaltOnError, external timer ticks and reset before retirement.
The two-bit option must take 19 execution clocks with timing either enabled or
disabled, while stock budgets remain unchanged.

The complete external TVS1 `div`, `rem` and `ldiv` cases passed with Booth
multiplication, two-bit division and accurate timing selected: 256,000 packets
compared byte for byte, without sampling or masks. Together with the multiplier
stage, seven affected cases cover 537,600 packets. This is an arithmetic
subset; the full 54-case suite was not rerun for this branch. The suite remains
outside the repository; pass its directory with `TVS_DIR`.

The stage's freshly built fully connected ISPY network also passed with both
faster algorithms and elapsed processor timers: both processors identify as
T425a-20, the complete link map matches, and both process exit codes are zero.
Standalone generic Yosys synthesis reports 989 cells for the one-bit divider
and 1,281 for the two-bit divider. These counts describe generic mapped cells,
not FPGA LUT usage or measured maximum clock frequency. The two cascaded
recurrences increase the combinational path and need target-specific timing
measurement before claiming a wall-clock speedup.

The divider stage passed the required smoke gate (165 tests), full regression
(421 tests), synthesis and strict documentation. The optional synthesis profile
selects Booth multiplication and two-bit division together; the default profile
covers both stock implementations.

## DSP pipeline verification and mapping

The multiplier block test covers all three algorithms. Unsigned 16-bit limb
boundaries and cross-product/addend carries supplement the existing signed
short, high-bit, random and busy-input cases. The DSP option checks
cancellation after operand capture, partial products and reconstruction,
including reset on the completion edge; no cancelled result may escape. Core
tests cover all six algorithm/timing combinations, four byte alignments,
overflow/ErrorHalt, FMUL rounding, external timer ticks and reset/restart at
every DSP phase. All four multiply instructions must take four execution clocks
with the DSP option, including fixed-latency PROD.

The standalone full mapping comparison with Yosys 0.52 gives:

| Family | Multiplier | LUT cells | External flip-flops | DSP blocks |
|---|---|---:|---:|---:|
| Xilinx 7-series | Shift-add | 372 | 233 | 0 |
| Xilinx 7-series | Booth | 458 | 233 | 0 |
| Xilinx 7-series | Inferred DSP | 167 | 163 | 4 |
| Lattice ECP5 | Shift-add | 501 | 233 | 0 |
| Lattice ECP5 | Booth | 728 | 233 | 0 |
| Lattice ECP5 | Inferred DSP | 262 | 355 | 4 |

The Xilinx mapping packs input and multiply registers into all four DSP48E1
blocks (`AREG=BREG=MREG=1`). A flattened `t425_hw` probe through DSP mapping and memory
normalisation retains the same four packed DSPs and passes its connectivity
check. This Yosys ECP5 mapping retains the registers in fabric around its four
MULT18X18D blocks. External flip-flop counts exclude DSP internal registers;
LUT cells are not occupied slices. These isolated results exclude the rest of
the processor and do not establish device fit or routed maximum clock
frequency. A placed-and-routed device build remains needed to compare
achievable clock rates and wall-clock instruction times.

Reproduce the comparison with `python3 scripts/check_arithmetic_fpga.py`. The Markdown/JSON report also includes both
divider algorithms and preserves source/tool fingerprints. Synthesis without
FPGA DSP mapping can implement the portable multiplication expressions in
logic; selector 2 does not guarantee hard multipliers on every backend.

The DSP selector passed the complete external TVS1 MUL, PROD, LMUL and FMUL
cases: 281,600 packets compared byte for byte without sampling or masks. A
fresh fully connected ISPY network with DSP multiplication, two-bit division,
accurate instruction timing and elapsed processor timers produces the complete
expected map and zero exit codes for both processes. These are selected
arithmetic/network checks; the full 54-case TVS1 suite was not rerun for this
stage.

The DSP stage passed the required smoke gate (165 tests), full regression (424
tests), synthesis and strict documentation. The synthesis gate covers the DSP
datapath separately, while core lint and tests cover its integration with both
instruction timing settings.

## Long-shift algorithm verification

`tests/test_longshift_algorithms.py` checks both standalone algorithms and all four selector/timing core
configurations. Its independent arithmetic covers counts 0 through 65, large
unsigned counts, carry/word boundaries, byte alignments, sticky
Error/HaltOnError, elapsed ticks, poisoned busy inputs and cancellation before
retirement. T425 table 11.12 and recovered word-skip ROM paths establish the
stock piecewise costs; the barrel option must commit in one execution clock
even when accurate timing is enabled.

Standalone mapping with Yosys 0.52 reports 150 LUT cells and 72 external
flip-flops for serial long shifts on Xilinx 7-series, versus 675 LUT cells and
no flip-flops for the combinational barrel. On ECP5 the corresponding counts
are 279/72 and 1,541/0. These are isolated mapped resources, not whole device
usage or routed timing. The barrel trades more logic for fewer instruction
clocks.

Long-shift acceptance passed smoke (165 tests), full regression (428 tests),
synthesis and strict documentation. Complete external TVS1 LSHL/LSHR cases
passed for both algorithms: 337,920 byte-exact packets without sampling or
masks. The stage's freshly built accurate-timing barrel ISPY network passed its
full link map and both exit-code checks. ISPY's CPU-speed estimate assumes
stock instruction costs and must not be used as the physical clock for faster
selected algorithms.

<a id="normalizer-algorithm-verification"></a>

## Normaliser algorithm verification

`tests/test_norm.py` checks all leading positions, tails, random double words, serial steps, the
32-bit word-zero shortcut, busy requests and cancellation. `tests/test_norm_core.py` checks all four
selector/timing profiles and byte alignments using an independent arithmetic
and retirement scoreboard. It verifies pending registers, Error/HaltOnError,
elapsed ticks and reset. The stock piecewise timing comes from T425 table
11.12; the CLZ/barrel alternative must commit in one clock with accurate timing
enabled or disabled.

Standalone Yosys 0.52 mapping gives serial/parallel NORM counts of 91/393 LUT
cells and 72/0 external flip-flops on Xilinx 7-series. ECP5 gives 270/1,051 LUT
cells and 72/0 flip-flops. These are mapped block resources; no device fit or
routed maximum-clock claim follows from them.

Both NORM algorithms passed the complete external TVS1 case with accurate
timing selected: 409,600 packets compared byte for byte, without sampling or
masks. The stage's fresh parallel-NORM ISPY network also passed its complete
fully connected map and both process exit-code checks.

NORM acceptance passed smoke (165 tests), full regression (435 tests),
synthesis and strict documentation. The default synthesis profile covers serial
normalisation; the optional profile selects CLZ/barrel.

## Bit-count algorithm verification

`tests/test_bitcnt.py` checks the serial recurrence, balanced parallel count, accumulator wrap,
busy requests and reset cancellation, including a held reset with a zero
operand. `tests/test_bitcnt_core.py` checks both algorithms and timing settings across instruction
alignments, flags, elapsed ticks and reset during every serial bit, followed by
reuse. Nonzero serial execution must take `bit_length(A)+1` clocks; zero and parallel
execution take one.

Standalone Yosys 0.52 mapping gives serial/parallel BITCNT counts of 146/58 LUT
cells and 65/0 external flip-flops on Xilinx 7-series. ECP5 gives 224/116 LUT
cells and 65/0 flip-flops. These mapped block resources do not establish device
fit or routed maximum clock frequency.

The final sweep for the BITCNT stage ran full LSHL, LSHR, NORM and BITCNT cases
with accurate timing enabled in both configurations: stock selectors and barrel
shifts, parallel normalisation/bit count, inferred-DSP multiplication and
two-bit division. All eight runs passed, comparing 798,720 packets byte for
byte without sampling or masks. This is the affected-case sweep, not a rerun of
every TVS1 case.

The stage's fresh external-tick ISPY runs passed line, ring, three-node ring
and fully connected maps in both configurations: eight exact-map checks with
both process exit codes zero. Each uses `SELF_TICK=0`, tick period 20 and link delay
zero. ISPY's instruction-calibrated CPU estimate with fast algorithms is not
the physical clock.

BITCNT acceptance passed smoke (165 tests), focused checks (33 tests), full
regression (444 tests), synthesis and strict documentation. Synthesis covers
serial BITCNT in the default profile and the parallel tree in the optional
profile. Validation runs use at most three runtime harnesses concurrently.

## Four-step divider verification

The divider block and core scoreboards cover all three selector values. The
four-step unit must complete exactly eight iteration clocks after accepting its
start; DIV, REM and LDIV must retire in 11 execution clocks with either
instruction-timing setting. Tests retain independent valid quotient/remainder
oracles and the fixed-width recurrence oracle for raw invalid inputs. They
check flags, signed and high-word boundaries, stack tails, byte alignment,
external ticks, busy restart and reset, including the would-be completion edge.

CLI tests check the `four-bit` selector, separate cache and executable replay
provenance. The synthesis gate covers stock and two-bit core profiles plus a
standalone four-step divider. FPGA mapping compares all three choices; mapped
resources do not establish physical maximum clock frequency or device fit.

Standalone Yosys 0.52 mappings give serial/two-step/four-step divider counts of
201/269/404 LUT cells and 200/198/195 external flip-flops on Xilinx 7-series.
ECP5 gives 136/199/305 LUT cells and the same flip-flop counts. The four-step
implementation adds about 50% LUTs over two-step on Xilinx and 53% on ECP5.
These are standalone block mappings, with no placement or routing.

Four-step DIV, REM and LDIV passed their complete external TVS1 cases with
accurate timing enabled: 256,000 packets compared byte for byte, without
sampling or masks. A fresh fully connected external-tick ISPY build also passed
its exact map and both process exit codes. Block acceptance passed 22,638 cases
per algorithm, including raw invalid arithmetic. The focused 36-test run
confirms 11-clock core retirement with both timing settings.

Four-step acceptance passed smoke (165 tests), focused checks (36 tests), full
regression (447 tests), synthesis and strict documentation. Runtime validation
uses at most three harnesses concurrently; compiler builds use two jobs.
Eight-step remains deferred because its smaller incremental cycle saving comes
with greater area and arithmetic depth.

## MOVE2D filter restoration

The MOVE2D wake regression runs an independent MOVE2DALL in the high-priority
handler. Event and link wakes cover each interrupted filter in both native and
accurate instruction timing modes, checking the resumed destination bytes. The
test runs both algorithm selections with both global timing modes.

## Aligned MOVE2D verification

`tests/test_move2d_word.py` uses an independent mutable-byte oracle and checks the actual user-RAM
contents as well as ordered old/new byte-write tuples. It covers all three copy
variants, every four-lane zero mask, aligned row counts and widths, partial and
unaligned rows, positive/zero/negative strides, aligned overlap, executed-code
aliases, nonpositive dimensions and internal boundary/external-stub fallbacks.
A/B/C, Error, external timer progression and MOVE2DINIT's six/eight-clock
counts are checked alongside the results. Both `MOVE2D_ALGORITHM` selections run with both
global instruction-timing settings. T425 with accurate timing retains the
reference counts; FAST must keep the exact native counts even with global
accurate timing enabled. Eligible T425 accurate copies must take `(2*p+23)*r` clocks;
eligible native copies must meet or beat the T425 budget and the previous
byte-path cost.

Reset tests cancel the read, write and accurate row-overhead phases and rerun
the program with fresh RAM. The filtered-word event/link test in `tests/test_move_wakes.py` checks
interruption, restored filters and complete resumed bytes. Together these eight
focused tests passed at the aligned-MOVE2D stage. A separate 108-case
assessment covers widths 4/16/64, one/four rows, all three filters and
zero/nonzero/mixed source patterns in both timing modes. Its timing and ordered
writes agree with the independent oracle. The aligned-MOVE2D stage passed 460
regression tests, including 939 independent word-copy cases and 24 nested
event/link cases across the four parameter combinations. All 165 smoke tests,
synthesis of both selectors and strict documentation builds also passed at that
stage.

The unaligned ZERO-copy `destination=source+1` fixture also disagrees with the mutable-byte oracle
on parent revision `8e60e57`. [Inmos (1988)](reference.md#inmos-acwg) defines overlap as undefined, so it is excluded
from this independent defined-behaviour matrix; the existing fallback is
preserved. External fixtures use the top's zero-read stub and do not establish
timing for an arbitrary external-memory interface.

With observation enabled, the internal retirement event and public trace aliases
have the same cycle relationship. Control/branch, Analyse, timer, scheduler-resume, interrupted MOVE
and FP issue/completion tests retain their existing full traces and independent
timing assertions when retirement storage is renamed. Scheduler switches remain
invisible as standalone trace records.

## Focused protocol and observation units

The bare-core command and POSTNORMSN stall fixtures use immutable external ROM
and software workspace setup. Their full startup/body traces and input images
are retained under `sim/build/cpu-boot-traces/protocol/`. The original delayed
memory responses, poisoned command replies and literal result assertions remain.

`tb/fp_observer.h` shares FP issue/completion ownership, JSON output, START
cancellation and CPU-drain policy between the general CPU driver and the
pin-frame unit driver `tb/tb_fp_observer.cpp`. Authored unit frames exercise
malformed, missing and out-of-order observations without emulating CPU execution.
The general CPU driver requires a real `--link-stream`; the public Python runner
defaults CPU execution to that route and retains explicit `--cpu-boot link`.

## Execution with observation disabled

`tests/test_observation_equivalence.py` runs paired CPUs with separate immutable
ROM responders and identical public inputs. One processor explicitly enables
observation; the other omits the production parameter and exercises its disabled
default. The three profiles cover external
and virtual timer policies, accurate instruction timing, memory response latency
and an enabled T805 FPU. Host stimulus and completion use parallel-link byte
handshakes, Event pins, halt and independently literal software transcripts.
Trace and FP observation signals are assertions only, never host controls.

The witnesses exercise ROM/link MOVE and all four CPU byte-store lanes,
scheduler/TIN wakeup, Reset memory retention, START cancellation and retained FP
operands, Event FP context restoration, and raw link/ROM Analyse snapshots.
The Event witness checks restoration after low-priority computation; the existing
activation tests retain their separate computing-process preemption assertions.
A separate [baseline Event/OUT boundary issue](investigations/cpu-observation-event-boundary.md)
remains explicitly deferred; its original reproducer and unchanged literal
expectation are preserved.
The independent external-tick calendar uses host-known reset epochs; START and
virtual-clock cases compare public timer behavior continuously and retain their
existing independent timing tests. Artifacts include source assembly, input
images/streams, literal bytes, profile/build identity and public cycle logs.

`tests/test_ispy_ram_observer.py` checks actual coupled-RAM acceptance through
the same selective read-only observer used by ISPY. Functional-port stimuli
cover held requests, collision retries, canceled/retained reset writes, partial
and zero lanes and identical consecutive transactions. Real boot POKE/PEEK checks
internal RAM and excludes acknowledged external-stub writes. Existing reserved-
bank reset and transport-retention checks remain separate.

The synthetic `tb_stub` demo and `make sim-stub` target have been retired.
Genuine booted CPU trace/memory tests provide their coverage; runner and FP/memory
mismatch contracts remain tested. The active `mem_ext` compatibility backend is
retained for its existing discovery and address-boundary consumers.

### Measuring observation resources

Use a fresh output directory for each run:

```sh
python3 scripts/measure_observation.py --source-root . \
    --top t425_hw --observation off --profile integer \
    --output sim/build/observation-hw-integer
```

Select `--profile fpu` for the matching T800/FPU hardware profile. The helper
snapshots sources and records exact Yosys commands, hashes, generic leaf cells,
sequential bits and pre-map memory geometry. `--top t425_top --observation on`
and `off` measure simulation-interface fanout separately from production.
The [phase-eight baseline](investigations/cpu-observation-baseline.json) records
immutable source commit `1a9c167` and its verified source hashes. Generic synthesis
counts do not establish FPGA LUT counts or placed-and-routed clock frequency.

With Yosys 0.52 and identical generic synthesis options, the production wrapper
measurements at observation-cleanup snapshot `715af63` are shown below. The
source manifests identify the exact measured inputs. The later BootFromROM
mode-latching correction adds functional state and is outside this measurement
snapshot.

| Profile | Baseline cells | Observation disabled | Sequential bits before → after | Inferred memory bits |
| --- | ---: | ---: | ---: | ---: |
| Integer | 263,615 | 255,328 | 38,969 → 38,709 | 33,696 |
| T800 + FPU | 314,481 | 304,893 | 42,416 → 42,058 | 33,760 |

Memory geometries are unchanged. The [complete measurements and provenance](investigations/cpu-observation-results.json)
include source/tool hashes and the separate simulation-interface on/off results.
These reductions include hierarchy-retained observation state; simulation-top
counts are a separate comparison.


## Arbitrary coupled RAM geometry

`tests/test_memory_geometry.py` checks 15 RAM depths from zero through 8,193
words, including tiny and non-power-of-two arrays. Ordinary CPU writes prepare
the final word for coupled CPU, engine and instruction-fetch reads. Checks
retain control-reset preservation and non-aliasing with word zero.

A whole-top fixture configures 1,537 words and writes its final word through
real boot-link POKE transactions. PEEK checks low/high non-aliasing before a
count-loaded trampoline executes the final internal instructions and observes
the next external fetch. Reset-time combinational probes check the core's last
valid byte, exact external boundary and reserved low-page decode. Genuine
boot-link peeks check the engine's last internal byte and first external byte:
request addresses, routing selects and returned bytes must agree. Core decode
probes force addresses only; engine checks and execution use ordinary link and
memory transactions. Warm reset preserves the installed words.

Yosys elaboration probes accept zero and odd depths, reject negative and
overflowing sizes, and check that valid configurations contain no unresolved
parameter-error module. Focused xc7 mapping at 0, 1, 29, 257, 1,001, 1,537 and
4,097 words passed; their BRAM counts were respectively 0, 0, 1, 1, 1, 2 and 5.
The mapping check stops before ABC and does not establish device fit or timing.

## Compact FPGA write-selection measurements

The synthesizable benchmark `tb/ebaz_t425.v` contains one T425, a parallel
C012 host, subsystem reset/Analyse/Error controls, 4 KB RAM and no external
memory. Unused physical link ports are tied off. It is a resource benchmark,
not a board pinout or a complete LiteX system.

The [qualification record](investigations/lut-selection-qualification.json)
records source/report hashes and the two feature profiles. Fixed XC7Z010
XST Area level 2 measurements reduce the compact profile from 34,107 to
26,552 LUTs. It retains 5,337 registers and four RAMB18 blocks; its estimated
minimum period is 23.533 ns versus 21.277 ns. With `INCLUDE_T800_OPS=1` and
`ACCURATE_INSTRUCTION_TIMING=1`, the candidate uses 31,305 LUTs. The compact
profile sets those two parameters to zero. Both profiles disable the dedicated
T805 FPU and observation, and retain the existing algorithm defaults.

The matched Quartus 13 compact-profile map uses 26,034 LEs versus 28,512
for the baseline, retaining 32,768 block-memory bits. This is analysis and
synthesis on EP2C35F484C8, without a new fit or timing run. Quartus reports
six additional 10199 warnings for FP-only source-case arms pruned with the
FPU disabled; enabled-FPU synthesis profiles retain those arms.

These are synthesis estimates. Neither profile fits the XC7Z010's
17,600-LUT budget, and no routed timing or Vivado result is implied. Scoped
SAT/induction checks and corpus tests complement the required full regression;
they do not establish whole-core equivalence across all states and parameters.

To generate an XST project from a checkout, run Python 3 at its root:

```sh
python3 - <<'PY'
from pathlib import Path
import os
from scripts.rtl_sources import sources_for
root = Path.cwd()
work = root / 'obj/compact-xst'
work.mkdir(parents=True, exist_ok=True)
sources = list(dict.fromkeys([
    *sources_for('t425_top'), *sources_for('c012_parallel'),
    root / 'tb/ebaz_t425.v',
]))
(work / 'design.prj').write_text(''.join(
    'verilog work "' + os.path.relpath(path, work) + '"\n'
    for path in sources))
(work / 'design.xst').write_text('''run
-ifn design.prj
-ifmt mixed
-ofn ebaz_t425.ngc
-ofmt NGC
-p xc7z010-clg400-1
-top ebaz_t425
-opt_mode Area
-opt_level 2
-iobuf NO
-vlgincdir {../../rtl/t425}
-generics {CLOCK_HZ=50000000 INCLUDE_T800_OPS=0 ACCURATE_INSTRUCTION_TIMING=0}
''')
PY
```

From `obj/compact-xst` in an ISE 14.7 environment, run
`xst -ifn design.xst -ofn design.syr`. For the broader profile, set both
instruction/timing parameters to one. Use separate work directories for
baseline and candidate, and retain identical top, part, parameters and tool
settings. The `CLOCK_HZ` generic sets the timer divider; it is not a clock
timing constraint. Compare LUTs, registers, RAM primitives, diagnostics and
estimated periods before placement and routing.

### Pointer-selection follow-up

The [pointer qualification record](investigations/pointer-selection-qualification.json)
covers the additional workspace descriptor, MOVE pointer and scheduler queue
selectors. Against the preceding candidate, the compact result changes from
26,552 to 23,769 LUTs, with unchanged registers and RAM. Estimated minimum
period changes from 23.533 to 23.880 ns. With the broader instruction/timing
settings, the result is 28,443 LUTs, 5,716 registers and 23.486 ns. The benchmark
and reproduction commands above apply to both revisions. Quartus changes
from 26,034 to 26,081 mapped LEs (+47, about 0.18%), with unchanged registers
and block-memory bits. Keep this vendor trade-off explicit when selecting
the final implementation; the XST saving is not a cross-vendor area claim.

### Execution temporary selection

The [temporary-selection record](investigations/temporary-selection-qualification.json)
covers 186 sites across 13 whole-word execution/control/MOVE registers. Against
the pointer-selection parent, compact XST changes from 23,769 to 22,169 LUTs
and the broader instruction/timing setting from 28,443 to 25,481 LUTs.
Estimated periods are 23.811 ns and 23.580 ns, respectively. Register and RAM
counts are unchanged. Matched Quartus compact mapping changes from 26,081 to
25,784 LEs, retaining 5,403 registers and 32,768 block-memory bits. The same
benchmark and reproduction procedure apply; no routed fit is established.

### Combined optimisation qualification

The [integration record](investigations/optimisation-integration-qualification.json)
qualifies the combined RAM, pointer, temporary and FPU helper changes. All
1,013 regression tests pass without skips, along with 372 smoke checks and
19 generic synthesis profiles. T425A TVS1 stock and fast each pass all 54
cases. T805G passes all 481 integer/FP cases, including all 432 FP cases and
1,819,648 FP packets. Ordered TVS2 passes all 690 unmasked 512-byte snapshots
for each identity, with the FPU enabled for T805G.

Independent checks match actual output bytes to frozen references, validate
full consumption and ordered-session metadata, and check simulator binaries,
configuration and source hashes. The record identifies the staged integration
by frozen hashes: its capture revision predates the integration commit and
`source_dirty` is true. Historical component records retain their original
source and measurement scope. These results establish reference/simulation
acceptance, without a new combined FPGA resource or routed-timing result.

Use fresh output directories and the direct runners to reproduce this matrix:

```sh
TVS_CORPUS=/path/to/unpacked/tvs
TVS_OUTPUT=sim/build/optimisation-integration-tvs
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t425a \
  --device-id T425A --sample 0 --workers 3 --accurate-instruction-timing 1 \
  --output-dir "$TVS_OUTPUT/stock"
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t425a \
  --device-id T425A --sample 0 --workers 3 --accurate-instruction-timing 1 \
  --mul-algorithm dsp --div-algorithm four-bit --shift-algorithm barrel \
  --norm-algorithm parallel --bitcnt-algorithm parallel \
  --move2d-algorithm fast --crc-algorithm parallel --output-dir "$TVS_OUTPUT/fast"
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t805g \
  --device-id T805G --t805-fpu --sample 0 --workers 3 \
  --accurate-instruction-timing 0 --output-dir "$TVS_OUTPUT/t805g"
python3 scripts/run_tvs2.py --tvs-dir "$TVS_CORPUS" --reference t425c \
  --device-id T425C --workers 1 --output-dir "$TVS_OUTPUT/tvs2-t425c"
python3 scripts/run_tvs2.py --tvs-dir "$TVS_CORPUS" --reference t805g \
  --device-id T805G --t805-fpu --workers 1 --output-dir "$TVS_OUTPUT/tvs2-t805g"
```

These runs use the default 20-clock external microsecond tick. TVS2 retains
its persistent production ordering and default cycle/recovery limits. The
older release wrapper's provenance source inventory needs updating; the direct
runners and retained manifests provide this qualification's evidence.

## Frozen release qualification

Run both profiles from a fresh checkout with an external unpacked suite:

```sh
make release-check TVS_DIR=/path/to/unpacked/tvs \
  RELEASE_ARGS="--workers 3 --output-dir sim/build/release-final"
```

The output directory must be fresh. Both profiles use 1024 coupled RAM words,
accurate instruction timing and an external tick every 20 processor clocks.
Profiles run sequentially; up to three replay harnesses run concurrently, and
Verilator builds use two compiler jobs.

| Selector | Stock | Fast |
|---|---|---|
| Shift | Serial | Barrel |
| NORM | Serial | Parallel |
| BITCNT | Serial | Parallel |
| MOVE2D | T425 | Fast |
| CRC | Serial | Parallel |
| Multiply | Serial | Inferred DSP |
| Divide | Serial | Four-bit |

TVS enables the optional T800 integer group. ISPY uses the production network
wrappers with that group disabled; the report records this integration difference.
Acceptance requires all 54 distinct TVS cases and 3,179,360 input packets per
profile with full byte-exact comparison, plus exact ISPY maps for single, line,
ring, ring3 and all topologies and successful host and simulator exits.

Each profile produces TVS case matrices, topology results and raw ISPY output.
The aggregate JSON records the revision, parameter values, source and external
suite hashes, executable hashes, build time and replay time. Hash checks detect
source or suite changes during qualification. Partial TVS-only or ISPY-only runs
are labelled with their scope and do not establish full release qualification.

The manual **T425 release qualification** workflow obtains the archive through repository
secret `TVS_ARCHIVE_URL` and verifies repository variable `TVS_ARCHIVE_SHA256`.
Configure these through GitHub settings or the API; keep the download location
out of tracked files and command output. The suite stays in runner temporary
storage. The workflow publishes report matrices in the job summary and uploads
JSON, Markdown and logs, excluding external suite files and binary test outputs.
Full TVS is manual or a release checkpoint, never a routine PR gate. The
one-off qualification-branch push trigger used to start the pilot was removed
after launch; no periodic schedule is enabled.

After the pilot completes, measure job and step wall time with:

```sh
python3 scripts/report_actions_runtime.py --run-id RUN_ID
```

The reporter reads `GH_TOKEN` or `GITHUB_TOKEN` for API authentication. Aggregate
job wall minutes measure runner occupancy; they do not establish billed account
minutes. Use actual hosted measurements before choosing a regular CI schedule.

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

## Native external-memory checks

Run `make test-one T=tests.test_native_memory` to exercise real memory through
the public external ports. The functional model supplies ROM and byte-writable
RAM with variable completion delays. Checks cover ROM entry, external link
bootstrap and CPU accesses without substituting an internal backend. These
checks establish transaction behaviour, not electrical T425 bus timing.

`make test-one T=tests.test_native_store_order` checks word, byte and multi-state TALT workspace stores
while a slow external prefetch is pending. The following load must observe
the stored value, and the model checks exactly one effect per write. The
short word-store and longer byte-store programs expose different instruction
positions where the former sequencer lost a write pulse.

## Standalone memory controller and bridge

`tests/test_mem_t425bus.py` checks emitted pin timelines for default 24Tm,
fastest 6Tm and mixed durations with E. It covers all sixteen byte masks,
captured payload stability, address output enables, read release, early and
late writes, S0–S4, end-T5 data sampling, reset cancellation and held-high
request replay protection. Invalid timing constants fail elaboration. Zero S2–S4 coefficients are
supported and have their own waveform matrix below.

`tests/test_mem_t425_bridge.py` checks variable response latency, payload
ownership, request retirement, common reset and three synchronous 2× phase
offsets. Two unrelated simulated clock ratios exercise logical handshakes;
they do not qualify physical asynchronous timing. A separate fixture measures
nine processor clocks from capture to response consumption for the fastest
three-clock pin cycle.

`tests/test_t425_memory_integration.py` connects the public `MEMORY_NATIVE`
ports to the bridge and controller in a testbench. A pin ROM runs code entered
at byte `0x7ffffffe`, fetched from word `0x7ffffffc`, with both 6Tm and 24Tm
cycles. It checks instruction traces, read turnaround and T1 alignment with
processor rising edges. This demonstrates the normal-cycle composition;
it does not enable backend 0 or qualify configuration, refresh, DMA,
authentic post-reset sequencing or physical board timing.


### MemWait and EW verification

`make test-one T=tests.test_mem_t425_wait` checks independent pin timelines for
all three figure 5.9 cases, early/late writes with all sixteen byte masks, longer
T4/T5/T6 settings and waits exceeding the strobe counter's range. It verifies
fixed-duration S1, stretched S0 and delayed S2–S4, final T5 read capture, actual
E alignment, held-high request replay prevention and reset during an indefinite
wait. A high first presented at nominal T4 end must not replace the preceding
eligible sample; a low there must not cancel an already required W.

The public-native ROM composition also inserts long waits into external reads.
Correct entry/jump/LDC traces must still arrive through the unchanged core bus,
with no early response while the pin cycle is active. Separate no-wait cases
retain the existing six-Tm and 24-Tm pin-cycle checks. These tests do not qualify
electrical setup/hold or physical configuration-read elapsed-time qualification.

### Static presets and zero delayed strobes

`make test-one T="tests.test_mem_t425_presets tests.test_mem_t425_zero"` checks
independently specified pin waveforms. The preset matrix covers all 17 table 5.9
rows, with reads and all sixteen write masks. It checks state duration, address
and data output enables, write/read strobes, read sampling and held-request
replay prevention. Invalid direct source/preset choices must fail elaboration.

The zero-strobe matrix covers 64 configurations and 1088 transfers: each zero
lane independently, all three zero, early/late writes, T6 lengths 1–4, waits,
odd E and every byte mask. It checks the high first-T6 Tm separately from
remaining T6/E, plus idle/reset release. These are digital waveform tests;
periodic refresh has the separate tests below; authentic pin/ROM initialisation
remains a later gate.

### Periodic refresh verification

`make test-one T=tests.test_mem_t425_refresh` checks independently observed
pins with a synchronous reference schedule. It covers all four intervals,
both reference-tick phases, rising-boundary pending publication, a deadline
coinciding with refresh T1, disabled SRAM presets, the two R intervals,
address release after T2 and the Rf pulse through T6/E.

A normal read held across three reference deadlines must complete before
refresh; those deadlines coalesce. A normal write offered during refresh
completes afterwards, once. Long refresh waits exercise fixed S1 duration,
positive and zero delayed strobes, final T6/E phase and the absence of native
ready or read-data mutation. The row monitor checks 1025 completions, including
ten-bit rollover. Reset cancels an active refresh and restores the model seeds;
a later normal transfer must still complete.

Normal-cycle, preset, zero-strobe and bridge fixtures explicitly tie
`clockin_tick_i` low to retain their original scope. The new test supplies
reference events rather than treating a stopped tick input as a clock model.
Strict lint and synthesis cover refresh-enabled timing and refresh-disabled
preset 8. These tests establish the stated seed/cadence conventions and logical
pin waveform, not physical timing or undocumented silicon counter internals.
The periodic fixture keeps initialisation/configuration separate; the attached
configuration fixture below covers those ownership paths. External DMA has its
own ownership fixtures described below.

### Attached configuration and boot verification

The configuration fixture drives MemConfig causally from the multiplexed pins
and configuration ROM. It covers all 17 presets, invalid strap fallback, tied
HIGH/LOW and inverted D0 selection, all 36 ordered addresses, both 144 event
windows and preset precedence. Four independent table 5.10/figure 5.19 streams
check inversion, LSB-first packing, zero strobes and corrected early/late write
polarity. Three ClockIn schedules include a release-coincident event. Field
activation is atomic; a queued native read/write cannot receive scan completion.

Initialisation checks eight zero-gap physical refresh cycles, each with its
R prefix, address output enables and strobe timing. Disabled refresh uses the
same elapsed eight-cycle block with all pads/strobes inactive. Analyse tests
reuse valid fields without scans or initialisation, cancel pending work on raw
reset, retain a previous complete configuration during reconfiguration, and
report power-reset invalid retention without memory readiness.

The composed boot fixture reads an actual pad ROM at containing word
`0x7ffffffc`, commits the first instruction from byte `0x7ffffffe`, then executes
LDC42. An internal link image finishes count-load while memory readiness is
low; the CPU emits no early commit, then executes after readiness. Separate
startup-hold tests preserve workspace adoption and suppress both demand and
speculative fetch. These are functional pin and instruction checks, not board
setup/hold or complete authentic elapsed reset timing evidence.

Runtime timing and manual refresh loads are tested at idle ownership edges;
invalid field/count requests cannot mutate fields or fabricate completion.
Synthesis covers dynamic pin-source fields and the composed hardware wrapper,
plus static SRAM preset8. Existing native tests and the full trace/corpus suite
remain required. Board acceptance additionally needs clock constraints, reset
phase alignment, pad timing and a resolved post-configuration delay.

The focused boot drivers are `tests.test_t425_memory_boot` and
`tests.test_t425_memory_boot_boundary`. The boundary driver uses full PINS
configuration with a 30-word internal RAM and a 12-byte link image. Its first
eight bytes enter internal addresses0x80000070–0x80000077; the last four become
physical SRAM byte writes at0x80000078–0x8000007b. The boundary byte remains
owned and unacknowledged during configuration. After readiness, four writes
retire exactly once, count-load completes with Wptr0x8000007c, and CPU traces
verify boot-link C adoption and instruction execution across the boundary.
This provides a functional integration witness for queued external bootstrap
traffic and the separate memory/link/CPU release conditions.

### Analyse ROM startup slice accounting

`make test-one T=tests.test_analyse_startup_slice` runs a valid Analyse lifecycle
through the native ROM interface: execute code, move the workspace, halt at a
descheduling jump, then reset while Analyse remains high. It compares immediate
release with a hold containing 4096 external timer enables. Both cases preserve
the table 3.3 A/B snapshot, install the ROM workspace and start at the correct
ROM byte. Held startup must issue no fetch, trace or write and consume no
process slice, while global hi/lo clocks advance by 4096/64 in this model.

After release, the entry jump must reach its target with the same instruction
latency as immediate release, no extra saved-Iptr write and no GotoSNP trip.
Before the repair the held case wrote `0x7fffff00` to `0x8000006c` and took
19 cycles to the first LDC42, compared with 11 for immediate release. The test
keeps clock advancement and process slice consumption separate; it does not
infer silicon timer initialisation from those model counter values.

### External DMA verification

`tests.test_mem_t425_dma` checks standalone external pin ownership in
`tb/tb_mem_t425_dma.sv`. `tests.test_t425_memory_dma` checks attached startup
ownership in `tb/tb_memory_dma_boot.sv`. Run both focused suites with:

```sh
PYTHONPATH=tools python3 -m unittest tests.test_mem_t425_dma tests.test_t425_memory_dma -v
```

The fixtures distinguish request sampling from grant,
check idle +4Tm grant and LOW +2Tm removal/+3Tm resume, and require quiet
pads/strobes during ownership. Accepted cycles retain their payload, complete
once and cannot be mistaken for a DMA grant. Early notice is measured before
end of T6, including odd cycles with E; later notice follows the declared model.

Refresh pending before grant completes first. Refresh due while granted remains
driven without revocation, then runs after release before new normal work.
Attached startup performs configuration and the eight physical/quiet cycles
before held-reset grant; bootstrap waits for release. Runtime internal work
continues during grant. These are digital ownership checks; board acceptance
still needs request setup/hold, driver turnaround and safe reset behaviour.

Optional memory RTL selects this short suite alongside the existing
configuration, refresh, startup and boot witnesses. Explicit wait/zero/preset
fixture edits still select their complete modules. The full integration test
gate takes about 25–32 minutes locally; use the focused suite during development
and complete the required full gates before committing.

## Debugger exchange qualification

`tests/test_debug_break_rtl.py` and `tb/tb_debug_break.cpp` check breakpoint
round trips independently of the golden model. Distinct high/low banks,
stack sentinels and ordered expected writes establish the selected bank,
preserved priority and exact saved next-byte Iptr. The test covers every final
opcode and target byte offset, disabled J0 followed by explicit `break`, and
enabled J0 followed by a returning `break`, in native, accurate and virtual
modes. A native external-memory build with no internal user RAM checks zero-wait
and delayed ready responses, stable request payloads and exactly four bank
reads and four bank writes for each round trip. Separate internal backend
delays exercise routed native-mode reads and writes; accurate exchange reads
also wait for the internal response.

The test measures accurate exchange occupancy from the final accepted byte
to the next accepted target byte, including target refill. Prefixes are
reported separately. It also checks accepted-byte-to-commit execution clocks
for the J0 flag and timer controls against [Inmos (1989)](reference.md#inmos-debug),
section 4. Timer queue delivery and asynchronous debug events need their own
scheduler and lifecycle tests.

## Debug timers and halt lifecycle

`tests/test_debug_timers.py` uses real `TIN` waiters in both queues, with both
interrupts disabled before either queue is armed. It supplies 1024 external
ticks, checks high/low clocks of 1024/16, and wakes a controller through Event.
Enabling one queue must run its waiter while the other remains pending for a
further 512 ticks. Native and accurate modes are checked. Primary EQC operands
124/125 must leave timer interrupts disabled, even though accurate execution
shares a padding state with secondary timer controls. Removing the disable
instructions makes the independent overdue-queue scoreboard fail.

`tests/test_link_engine.py` checks Analyse admission during an issued output
read, stable delayed-ACK output, blocked subsequent reads, continued input and
reset cancellation. `tests/test_analyse_bootstrap.py` checks blocking input
as an Analyse point and input DMA completion after the CPU halts. Its
HaltOnError cases use an Event-woken high-priority controller to halt while a
low-priority transfer is pending. They require exactly three input writes/ACKs
or output read completions, ordered bytes, delayed-ACK stability and no later
CPU instruction record. Disabling autonomous halted transport makes the output
case fail waiting for byte two.

The bootstrap tests also check Error-setting ADC snapshots for single-byte and
prefixed instructions, plus independently calculated Analyse targets and
descriptors for J, LEND, STARTP and both ENDP count paths. ROM/link reset
retention is covered. The
[source interpretation](reference-errata.md#analyse-instruction-pointer-snapshots-after-control-flow)
qualifies branch/scheduler sampling and the prefixed Error pointer convention;
these cases establish repository policy without new silicon evidence.

`tests/test_analyse_golden.py` checks that repeated model steps after
architectural stop do not execute instructions or deliver pending timer/event
services, while independent transport can finish. Reset and `start` must clear
that stop state. All expected results above are specified independently of
RTL/model trace agreement.


## External TVS2 memory snapshots

Run the external TVS2 suite without copying its boot programs or silicon
outputs into the repository:

```sh
make tvs2 TVS_DIR=/path/to/unpacked/tvs
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs --list
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs --cases adc0 lddevid
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs \
  --reference t805g --device-id T805G --output-dir sim/build/tvs2-t805g
```

The default reference is T425C with `DEVICE_ID=2`. Reference selection does not
change the processor profile: the T805G command compares the existing integer
core with identity 16, without adding an FPU or establishing full T805 support.
All processor simulation and TVS runners accept a numeric `--device-id` or a
named identity such as `T425C` or `T805G`. Simulation and TVS1 retain their
zero default. Names and family ranges share the tracked RTL constants;
`tests/test_device_ids.py` checks stack effects, unsigned values, CLI propagation
and executable-cache isolation. Identity selection enables no extra instructions.
See [Device identity and diagnostic scope](design/device-identity.md) for
revision evidence and the limits of unmodified FTEST.
Both inventories contain 690 512-byte snapshots. Ordinary tests have zero and
FF prefills; the four HaltOnError recovery tests have only zero-prefill outputs.
The runner rejects missing, extra or incorrectly sized references and requires
complete program/recovery consumption, exactly 512 output bytes, successful
hardware completion and no unexpected output. Every byte is compared unmasked.
Generated files are checked against every inventoried program, reference and
recovery helper, including inputs reached through directory symlinks. The
simulator executable and its companion build manifest are also protected from
output aliases before files are created, removed or overwritten. Malformed
cache manifests trigger rebuilding.

The C++ harness keeps one processor instance for the ordered command-file
sequence. Each case fills all 128 low-page words through Link0 Poke, waits for
the final acknowledged RAM write to complete, resets the processor and loads
the unchanged boot stream. Ordinary loads use Reset; `testpranal0` uses Analyse,
matching the published loader's `-a` option. HaltOnError cases wait 0.2 simulated
seconds, then reset normally before loading the recovery helper. Peek and Poke
commands themselves do not reset the processor. START re-enters bootstrap and
admits those commands while retaining the live context for the next loader
reset. See the
[START lifecycle resolution](investigations/tvs2-qualification.md#start-lifecycle-resolution)
for the published `tboldr` 1.1.0.0 audit and historical-version limits.

The external command files refer to a nested `two/tbo/tbo` directory; the
available package uses `two/tbo`. The inventory resolves the available layout
and reports that discrepancy. The `boot_32.tbo` helper is excluded from test
counts. Execution uses one persistent session; `--workers` is accepted for
command compatibility and the report records one effective worker. Filtered
selection replays the ordered prefix through the last selected snapshot, so
START cases retain their genuine predecessor context. Preparation rows receive
complete dumps and validation but are excluded from selected comparison counts.
Per-case cycle limits and a finite session wall deadline bound all transactions.

Generated `results.json` and `results.md` record selected/full coverage, device
identity, source/executable/reference hashes and the first differing byte and
word. Partial case selection cannot establish full acceptance. Current measured
results and all remaining failures are recorded in the tracked
[TVS2 investigation](investigations/tvs2-qualification.md) and its tracked
[qualification metadata](investigations/tvs2-qualification.json).

Normal `make test` uses original fixtures in `tests/test_tvs2_runner.py`,
`tests/test_tvs2_transport.py`, `tests/test_tvs2_start.py`,
`tests/test_tvs2_move_golden.py` and `tests/test_tvs2_register_tails.py`.
These cover inventory and comparison failures, real poke/peek and low-page
preservation, finite deadlines, incomplete/non-returning boot programs,
identity propagation, START handoff, external-reset/START collision and observed
register tails. They do not
require the external suite. TVS2 has no FP tests; numerical FP validation
uses TVS1 T805G, supplemented by independent state and concurrency fixtures.

### Initial T805 FPU controls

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
[implementation plan](design/t805-fpu-plan.md) for remaining device-level work.

### T805 FPU stack and data movement

The tagged raw stack, single/double loads and stores, indexed loads, zero loads,
duplication/reversal and rounding/error controls passed all 140 applicable T805G
TVS1 cases: 180,480 input packets and 7,280,640 output bytes, compared byte for
byte without masks. This historical milestone covers that subset, including
all rounding variants; it does not include the subsequently integrated
numerical engines or overlap. The
[tracked qualification summary](investigations/t805-fpu-state-qualification.json)
records source, schema, external-file and configuration hashes and each result.
It was captured before the implementation commit, so `source_dirty` is true;
the source hashes identify the tested tree. No downloaded reference bytes are
included.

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

The [state contract](design/t805-fpu-state.md) distinguishes undefined silicon
state from model initialisation and operand policies. The 140-case evidence
establishes its recorded stack/control scope. Subsequent numerical and
concurrency checks have the separate scope below.


### T805 FPU numerical execution and overlap

The integrated instruction inventory includes all 34 FP secondary opcodes and
19 `fpentry` selectors in T805 tables 12.23–12.29. The exact numerical model,
standalone arithmetic/conversion/special-value engines, asynchronous CPU
handoff and auxiliary priority state are implemented. All 432 FP-related
TVS1 T805G cases pass in full: 1,819,648 input packets and 74,821,120 output
bytes, compared byte for byte without masks. This includes all supplied
rounding variants and the high-level INT64 conversion sequences. Every case
consumed its complete input and produced exactly the expected output length.
The [qualification summary](investigations/t805-fpu-qualification.json) records
source/configuration hashes, reviewed schemas, external program/input/reference
hashes and every result, without external reference bytes. Its source hashes
match the tested RTL; `source_dirty` records capture before the implementation
commit. The historical 140-case summary remains a separate earlier milestone.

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
subject to the [reference limits](design/t805-fpu-numerics.md#scheduling-interrupt-state-and-lifecycle-limits).

The tracked summary records the tested source and configuration hashes,
complete case inventory and every result. Numerical acceptance, CPU/FPU
progress, priority state restoration, instruction-cycle timing and physical
T805 compatibility remain separately stated claims. The
[numerical contract](design/t805-fpu-numerics.md) records the observed NaN,
floor-store and no-round conventions without turning them into general IEEE
requirements.

### FPU helper implementation qualification

The [helper qualification record](investigations/fpu-helper-qualification.json)
separates binary function proofs, numerical/cycle comparisons, four-state
simulation and vendor unit measurements. Existing `tests.test_fp_convert` and
`tests.test_fp_arith` check exact numerical results. The standalone arithmetic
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
reference-packet qualification records remain pinned to their original source;
a later [combined integration qualification](investigations/optimisation-integration-qualification.json)
adds fresh full packet replay for the integrated source.


### Same-edge timer deadline lookahead

Timer expiry uses a same-edge lookahead instead of placing a clock increment before the deadline subtraction. For `d = now - deadline`, computed modulo 2^32, the existing inclusive predicate is `!d[31]`. The helper evaluates `(~d[31]) ^ (increment & (&d[30:0]))`, where increment is the original one-bit in-flight tick. Both sign transitions, `0x7fffffff → 0x80000000` and `0xffffffff → 0`, are covered. TIN still queues literal deadline plus one; there is no extra `+1`, cached queue-head decision or interrupt pipeline. No architectural state or instruction cycle is added.

When an argument contains X/Z, simulation uses the original arithmetic and `deadline_reached` expression. Both `SYNTHESIS` and `synthesis translate_off/on` exclude that fallback from hardware. Scoped binary and four-state checks are recorded separately from whole-core regression and external packet replay in the [qualification record](investigations/timer-lookahead-qualification.json).

The tracked regressions cover rollover, preservation of the remaining queue-head deadline, high-priority timer/Event interruption and resumption, reset invalidation and exact instruction timing:

```sh
PYTHONPATH=tools python3 -m unittest -v \
    tests.test_timer_rollover tests.test_timer_delete_deadline \
    tests.test_timer_resume tests.test_instruction_timing
```

The physical benchmark uses tracked `tb/ebaz_t425.v`, explicitly overriding `INCLUDE_T800_OPS=0` and retaining `ACCURATE_INSTRUCTION_TIMING=1`, `CLOCK_HZ=50000000`, one parallel C012 host link, B008-style reset/Analyse/Error control, 1,024 RAM words, no external memory, FPU/observation disabled, test instructions enabled and all algorithm selectors zero. `SELF_TICK=0`, `SYNC_TICK=0` and `MEMORY_BACKEND=2`; the wrapper supplies ticks from its `CLOCK_HZ/1 MHz` divider. A fixed 20 ns internal clock and tool-assigned pins are used; there is no external I/O delay budget or board/PCIe qualification.

A single matched ISE 14.7 fit on XC6VLX365T-1FF1156 changes 24,835 → 24,617 LUTs, 5,573 → 5,587 flip-flops and routed minimum period 27.419 → 22.406 ns. A matched Quartus II 13.0sp1 seed-1 fit on 5CGXFC7C7F23C8 changes 13,680 → 13,568 ALMs and worst restricted Fmax across the two slow corners from 25.74 → 28.18 MHz. Memory remains one RAMB36 on Virtex-6 and 33,024 bits/eight M10Ks on Cyclone V. These improvements are measured within each device; LUT and ALM counts are not interchangeable. Both fail the 20 ns / 50 MHz requirement, and no seed variability has been measured. Physical register-count differences do not imply new architectural state.

The first partial full-gate attempt was aborted while compiler processes stalled consuming generated precompiled headers. It is excluded from acceptance. The retry disables PCH consumption only with `MAKEFLAGS='VK_PCH_I_FAST= VK_PCH_I_SLOW='`; generated source still includes its header text. Tool binaries, RTL, proofs, corpus, assertions, test deadlines, skips and coverage are unchanged. No filesystem/kernel root cause is established by this workaround. The fresh retry passed 372 smoke tests, 1,013 full-suite tests without skips, all 19 generic synthesis profiles and all five full TVS suites. TVS1 stock and accelerated T425A each cover 54 cases and 3,179,360 input packets; T805G covers 481 cases and 4,680,928 packets, including 432 numerical FP cases. Each ordered TVS2 T425C/T805G session covers 690 cases. The independent verifier confirmed source and executable identities, effective parameters, complete inventories and consumption, and unmasked byte-exact output. These checks qualify functional behaviour separately from the physical measurements.


### Foreground read completion

Architectural read consumers select data from the registered transfer address and fetch classification. A private asynchronous read-only port observes the existing 20-word core register bank. Scheduler fast restores select their explicit read address. The original CPU/engine ports, byte-write priority, initial zero contents and reset retention remain unchanged. StFetch keeps its original body-data expression, and raw request/prefetch data selection, capture and adoption are unchanged. No architectural register, state or memory cycle is added.

The ownership argument covers sequenced foreground capture and every audited data-consuming state, including indirect writeback selections and FP memory/restore consumers. The binary leaf proves data equality and the read-ownership guard for the fixed 4 KB internal-RAM window, supplemented by complete bank next-state checks and nonvacuous negative controls. Directed checks exercise X/Z data and addresses with known ownership controls. These are bounded checks; they do not prove whole-core induction, arbitrary unknown control equivalence or equality of inactive internal operand values. The [qualification record](investigations/completion-read-qualification.json) separates these results from fresh full-core regression and external packet replay.

The physical comparison uses the same 41 benchmark source files and matched settings as the merged timer baseline: tracked `tb/ebaz_t425.v`, accurate T425 with T800/FPU/observation off, test operations on, 1,024 RAM words, all algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2, one parallel C012 host and B008-style controls, no external memory, and CLOCK_HZ=50000000. The 20 ns internal-clock constraint uses tool-assigned 2.5 V pins without external I/O delay budgets. Bank draft PR #28 is excluded.

| Target | Timer baseline | Completion candidate |
| --- | --- | --- |
| XC6VLX365T-1FF1156, ISE 14.7 | 24,617 LUTs; 5,587 FF; 22.406 ns routed period | 24,827 LUTs; 5,598 FF; 19.972 ns |
| 5CGXFC7C7F23C8, Quartus 13.0sp1 | 13,568 ALMs; 5,598 registers; 28.18 MHz | 13,582 ALMs; 5,606 registers; 31.62 MHz |

Virtex-6 routed Fmax increases by 12.2% for 210 mapped LUTs and 11 FF; its report records zero setup/hold errors but only 28 ps margin against 20 ns. Cyclone V gains 12.2% in minimum restricted Fmax across the slow 85 °C and 0 °C corners (31.62 and 31.66 MHz) for 14 ALMs and eight registers, and still misses 50 MHz. Memory remains one RAMB36 or eight M10Ks/33,024 bits, with zero DSPs. These are single fits, with no seed-variability estimate, board/PCIe qualification or cross-vendor resource conversion. FPU-enabled physical performance is unmeasured; functional TVS acceptance does not establish that performance.

Fresh source-specific qualification passed 372 smoke tests, 1,013 full tests without skips, all 19 generic synthesis profiles and all five full TVS suites. TVS1 stock and accelerated T425A each cover 54 cases and 3,179,360 input packets; T805G covers 481 cases and 4,680,928 packets, including 432 numerical FP cases. Each ordered TVS2 T425C/T805G session covers 690 cases. The independent verifier confirmed all 518 functional inputs and 3,929 corpus files, actual executables, effective parameters, complete inventories and input consumption, and unmasked byte-exact outputs.

An initial container startup failed before any gate because its bootstrap referenced an obsolete work area. The corrected bootstrap passed an actual mounted-container environment check before the fresh successful run. No source, assertion, deadline, skip or coverage was changed; the startup failure contributes no acceptance. The compiler-only `MAKEFLAGS='VK_PCH_I_FAST= VK_PCH_I_SLOW='` workaround established during timer qualification remains in use.


### Owned link-bank completion view

Building on completion PR #29, the core selects its architectural link-page completion data through a private read-only engine port indexed by the registered transaction address. The original live read and request pins remain unchanged. The eight-word bank retains CPU/boot/DMA priority separately for each byte lane, its original MinInt initialisation, writes during reset, and pre-edge old-data behavior. StFetch, raw request/prefetch consumers and the inherited core-bank tap are unchanged. Held bank draft #28 is excluded.

Binary leaf checks cover owned completion equality and all 256 bank next-state bits; directed checks report 2,009 bank comparisons and 1,600 mux comparisons. The inherited consumer audit remains source-bound. The proof uses the fixed 4 KB window, and mux X/Z checks have known ownership controls. Neither whole-core induction nor arbitrary inactive-value equivalence is claimed. Fresh regression and complete TVS replay, including enabled-FPU functional profiles, passed independently as recorded in [link qualification](investigations/link-completion-qualification.json); enabled-FPU physical performance is unmeasured.

The baseline is exact **unmerged PR #29**, commit `f40dab41129e0d217aac0b981c8b72424640121e`, rather than main or the earlier timer-only core. The physical comparison keeps all 41 benchmark sources/settings matched apart from the three hardware changes. Tracked `tb/ebaz_t425.v` supplies the accurate T425/C012/B008 profile with 1,024 RAM words, no external memory, FPU/T800/observation off, test operations on, algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2 and CLOCK_HZ=50000000. Both flows use a 20 ns internal-clock constraint and tool-assigned 2.5 V pins without external I/O delay budgets.

| Target | PR #29 baseline | Link completion candidate |
| --- | --- | --- |
| XC6VLX365T-1FF1156, ISE 14.7 | 24,827 LUTs; 5,598 FF; 19.972 ns | 25,555 LUTs; 5,590 FF; 19.945 ns |
| 5CGXFC7C7F23C8, Quartus 13.0sp1 | 13,582 ALMs; 5,606 registers; 31.62 MHz | 13,946 ALMs; 5,665 registers; 39.49 MHz |

Virtex-6 adds 728 LUTs for only 0.14% routed Fmax gain. Its report has zero setup/hold errors with 55 ps margin against 20 ns; one fit does not establish robust closure. Cyclone V gains 24.9% in minimum restricted Fmax for 364 ALMs and 59 registers, but still misses 50 MHz. Its user RAM remains four M10Ks; the new read duplicates four tiny link banks, increasing link M10Ks from four to eight and total reported block-memory bits from 33,024 to 33,280. Architectural memory capacity is unchanged. Virtex-6 stays at one RAMB36; both use zero DSPs.

These 20 ns-constrained fits do not establish the fastest achievable clock under tighter constraints. These are single fits with no seed-variability estimate, board/PCIe qualification, LUT/ALM conversion or assumed combination gain with the separate M2D experiment. Review should weigh the Cyclone V clock improvement against memory use and the weak Virtex-6 trade-off. No implementation-policy change follows automatically from these measurements.

Fresh qualification passed 372 smoke tests, 1,013 full tests without skips and all 19 generic synthesis profiles. TVS1 stock and accelerated T425A each passed 54 cases and 3,179,360 input packets. T805G passed all 481 cases and 4,680,928 packets, including all 432 FP cases. Ordered TVS2 T425C and FPU-enabled T805G each passed all 690 snapshots. The independent verifier checked all 518 functional inputs and 3,929 corpus files, actual executable/configuration identities, full inventories and consumption, and unmasked byte-exact outputs. No earlier PR outcome contributes acceptance for this source. The established compiler-only PCH-consumption override remains in use.

The Quartus map reports add four instances of warning 276020: pass-through logic preserves read-during-write behaviour for the four new tiny link-memory replicas. The warning count rises from four to eight. The fitter RAM inventory independently identifies the same four additional 8 × 8 instances. Removing that logic or allowing unspecified read-during-write behaviour is outside this change.

ISE adds four Xst:387 warnings on the unchanged user-RAM `b_byte_we` nets, stating that a KEEP property may hinder timing optimisation. No explicit KEEP attribute was found in the tracked RTL or project/constraint files. The origin and a safe inference-preserving remedy remain unverified; this candidate changes no RAM write equations or constraints in response to the warning.


### Quartus tiny-link-bank mapping

On exact PR #30 (`3916b5a23aecf0fb9ad3d27ef500ba6f15bedf21`), Quartus mapped the eight-word link bank to eight tiny 8×8 M10Ks, in addition to four user-RAM M10Ks. An array-local `ramstyle="logic"` request plus `INFER_RAMS_FROM_RAW_LOGIC OFF` on the existing explicit engine instance removes the eight link RAM instances. Actual synthesis keeps global raw-RAM recognition On and preserves all four sibling user-RAM banks with identical parameters. The earlier array-only and per-bit-option attempts remained synthesis-only mapping negatives; no fit or acceptance result is transferred from them.

The two metadata-bearing files have complete source inverses and identical SIM/XST functional tokens. Quartus views differ only by the guarded assignments. Bound reused byte-state/completion proofs and fresh directed checks preserve the original initialisation, write priority, old-edge data and cycle behaviour. Each Quartus macro mode repeats 2,009 bank comparisons and 1,600 inherited mux comparisons. This is neither whole-core induction nor 7,218 distinct vectors; inherited fixed 4 KB and known-control mux X/Z limits remain explicit. Fresh full regression and TVS acceptance are recorded independently in [Quartus link-bank qualification](investigations/quartus-link-bank-qualification.json).

The matched physical profile is the accurate T425/C012/B008 benchmark: one host link, 1,024 RAM words, no external memory, FPU/T800/observation off, test operations on, all algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2 and CLOCK_HZ=50000000. Forty-one hardware source inputs are matched apart from the two metadata files. Quartus 13.0sp1 uses a 20 ns internal clock and tool-assigned 2.5 V pins, with no external-I/O delay budget.

| 5CGXFC7C7F23C8 metric | PR #30 | Logic-bank candidate |
| --- | ---: | ---: |
| Fitted ALMs | 13,946 | 14,043 |
| Registers | 5,665 | 5,560 |
| M10Ks | 12 | 4 |
| Block-memory bits | 33,280 | 32,768 |
| Worst reported restricted Fmax | 39.49 MHz | 40.62 MHz |
| Worst setup slack against 20 ns | −5.321 ns | −4.617 ns |

Eight M10Ks are freed at a cost of 97 fitted ALMs; the fit uses 105 fewer registers. User memory capacity remains unchanged. The candidate still misses 50 MHz and retains timing-requirements Critical Warning 332148. The new fit adds Critical Warning 169244 for the tool-assigned bank 5B single-ended/bidirectional output count alongside dedicated differential outputs. Existing incomplete/unassigned-pin diagnostics remain. Board pins, external timing and PCIe operation are unqualified. The disappearance of eight map warnings 276020 does not mean there are no new flow warnings.

The optional LUT-only ALM breakdown is excluded: audit found the collector's prefix regexp matched a combined LUT/register row. Headline fitted ALM/register totals were checked against the raw reports. No new Virtex-6 physical result is attributed to this Quartus-only policy, and enabled-FPU physical performance is unmeasured. No detailed Cyclone V setup-path breakdown was captured, so no logic-versus-routing cause is claimed. These are single fixed-settings fits, without seed-variability or cross-family guarantees.

Fresh source-specific qualification passed 372 smoke tests, 1,013 full regression tests with no skips and all 19 synthesis profiles. Stock and accelerated T425A TVS1 each passed 54 cases / 3,179,360 input packets; T805G passed 481 cases / 4,680,928 packets, including all 432 floating-point cases. Ordered T425C and FPU-enabled T805G TVS2 each passed 690 unmasked snapshots. The final verifier checked all 518 functional inputs, 3,929 corpus files, actual configurations and executables, complete consumption and byte-exact outputs. The established compiler-only PCH-consumption override remains recorded separately from RTL behaviour.

### Separate Virtex-6 constraint headroom study

A separate matched ISE 14.7 study reused the PR #29 and PR #30 synthesis netlists for XC6VLX365T-1FF1156 and tightened the internal period constraint to 18 ns. The functional benchmark parameter CLOCK_HZ remained 50000000. This study evaluates the antecedent link-completion change; it is not a physical measurement of the Quartus-only bank policy.

| Routed minimum period | PR #29 | PR #30 |
| --- | ---: | ---: |
| Earlier 20 ns-constrained fit | 19.972 ns | 19.945 ns |
| Separate 18 ns-constrained fit | 23.262 ns | 17.984 ns |

The 18 ns PR #30 report has zero setup/hold errors and only 16 ps margin; PR #29 misses with 5,737 reported setup errors. The baseline became worse under the tighter constraint, so these single fits do not establish a robust percentage speedup, the fastest achievable clock or a 55.6 MHz deployment claim. Tool-assigned pins, absent external-I/O budgets and board/PCIe qualification limits still apply. No gain is assumed to compose with another implementation change.

The study used fresh translate/MAP/PAR/TRCE stages from source-bound, previously qualified XST netlists. Device, seed and effort were matched; only the physical period constraint changed. At 18 ns, PR #29 used 24,821 LUTs and 5,598 FF; PR #30 used 25,525 LUTs and 5,590 FF. Both retained one RAMB36 and zero DSPs. Full hashes and stage outcomes are preserved in the separate antecedent-study section of the [qualification record](investigations/quartus-link-bank-qualification.json).

### Parked prefetch comparison probe

A separate experiment distributed prefetch-word comparisons ahead of the original priority address muxes, including the nested control-address selection. It preserved the original expression for unknown simulation selectors. Both hardware-view leaf proofs, priority and X/Z negative controls, 7,273 directed cases and 24 focused tests passed. It was measured independently against PR #29; it is excluded from the link-completion source and has not received full regression or TVS qualification.

Under the same 20 ns constraint, Virtex-6 changed from 24,827 to 24,999 LUTs and 19.972 to 19.954 ns; Cyclone V changed from 13,582 to 13,673 ALMs and 31.62 to 31.52 MHz. Memory and DSP use were unchanged. These single fits show no useful gain for this profile, so the RTL remains a parked experiment. They do not establish the maximum achievable frequency under a tighter constraint or a combined result with the link-bank tap.

The [parked-probe record](investigations/prefetch-hit-probe.json) identifies its source, physical measurements and limited checks; it is not release qualification.

### Parent placement characterisation and bounded clock search

The separate [parent characterisation record](investigations/core-window-parent-characterisation.json) describes three selected observations per platform on the qualified PR31-equivalent hardware. Reused observations are explicitly labelled; they are not fabricated fresh runs or a statistical population.

| Platform / constraint | Observed Fmax range | Median |
| --- | ---: | ---: |
| XC6VLX365T-1FF1156 / 18 ns | 55.568–55.608 MHz | 55.605 MHz |
| 5CGXFC7C7F23C8 / 20 ns | 37.59–40.62 MHz | 38.45 MHz |

All three Virtex-6 observations close 18 ns; the three Cyclone V observations miss 20 ns. The Cyclone V range divided by its median is 7.88%, describing these selected results rather than confidence bounds. The evidence record retains the original extraction failures and separate successful report-only repairs; original physical checkpoints are unchanged.

The allowed two parent tightening attempts, both at MAP cost table 3, close 17 ns and 16 ns with observed routed minimum periods 16.992 ns and 15.993 ns (58.851 and 62.527 MHz). The bounded budget is exhausted without a failing ceiling. This does not establish maximum attainable Fmax or robust 62.5 MHz deployment: margins are only 8/7 ps, functional CLOCK_HZ remains 50 MHz, and board/external-I/O timing is unqualified. The candidate comparison uses the selected 16 ns/cost-3 parent; parent tightening results remain separate.

### Fixed core-window decoder experiment

On exact PR31 `2c3d9f91a31ac7ddf24d2e5dc2f525a66fa5ec41`, the only functional source change is `is_core_adr`: a bit predicate replaces the fixed subtraction/comparison for every byte in `0x80000020..0x8000006f`. Unaligned addresses remain accepted. Any-address-X/Z simulation retains the exact original comparator. All five call sites, their guards, the link decoder and all other RTL source bytes are unchanged; no state, ownership, port or cycle changes.

Actual-source binary SAT covers all 32 address bits without prefix, alignment or transaction assumptions. The four modes are XST/Quartus macros with explicit SYNTHESIS and with `-nosynthesis` isolating pragma-only exclusion. Review closed the initial Yosys implicit-SYNTHESIS coverage gap; an independent replay checked the corrected views using pinned-image Yosys 0.52 and host Icarus 12.0. Each of three simulation modes repeats 4,959 distinct vectors: 2,005 binary and 2,954 X/Z, including all 80 accepted bytes and X/Z at every bit. Boundary mutants yield `0x80000020`/`0x80000070`; fallback-guard inversion fails 1,702 examples. These are leaf equivalence/source-inverse proofs and finite four-state tests, not whole-core induction. Fresh qualification passed 372 smoke tests, 1,013 regression tests with zero skips, 19 synthesis profiles and all five complete TVS profiles. The final verifier checked 518 functional inputs, 3,929 reference corpus files, actual executable/configuration identities, complete input consumption and unmasked byte-exact outputs. Results are recorded in [core-window qualification](investigations/core-window-decoder-qualification.json).

The current completed Cyclone V 5CGXFC7C7F23C8 result uses Quartus 13.0sp1 with the accurate T425/C012/B008 benchmark, 1,024 RAM words, no external memory, T800/FPU/observation off, algorithm selectors zero and functional CLOCK_HZ=50000000. It retains the same four user M10Ks and 20 ns internal-clock constraint. Tool-assigned pins have no external-I/O timing budget.

| Cyclone V metric | PR31 selected parent | Decoder candidate |
| --- | ---: | ---: |
| Fitted ALMs | 14,043 | 13,803 |
| Registers | 5,560 | 5,562 |
| M10Ks | 4 | 4 |
| Worst reported restricted Fmax | 40.62 MHz | 41.79 MHz |
| Worst setup slack against 20 ns | −4.617 ns | −3.931 ns |

The single candidate fit uses 240 fewer ALMs and two more registers. Its 2.88% modelled clock change is smaller than the three-parent-observation range/median of 7.88%; those denominators differ, and this is not a significance test. Candidate placement variability is unmeasured and 50 MHz remains unmet. The authoritative warning comparison includes both normal and Critical Warning messages and normalises only HDL source line numbers. It finds no added messages; parent-only 169244 disappears in this placement, but 169085 (28 pins without exact locations) and 332148 (timing requirements not met) remain. Overall warning sets are therefore not identical. No board, electrical, external-I/O or PCIe qualification follows.

The matched ISE 14.7 comparison uses XC6VLX365T-1FF1156 at the independently selected 16 ns/cost-3 settings. Both staged 41-source inventories differ only at the core; CLI/profile checks retain CLOCK_HZ=50000000, T800 off and accurate timing on. Candidate synthesis is fresh, and XST/project/UCF settings match the selected parent.

| Virtex-6 metric | PR31 selected parent | Decoder candidate |
| --- | ---: | ---: |
| MAP LUTs | 25,551 | 24,877 |
| Flip-flops | 5,590 | 5,570 |
| Slice register sites | 5,741 | 5,721 |
| Occupied slices | 8,896 | 7,431 |
| RAMB36 / DSPs | 1 / 0 | 1 / 0 |
| Routed minimum period | 15.993 ns | 15.971 ns |
| Reported Fmax | 62.527356 MHz | 62.613487 MHz |

The candidate saves 674 mapped LUTs (2.64%) and 20 flip-flops and 20 slice register sites. Both reports have zero constrained setup, hold and component-switching errors. The 0.138% clock point difference is not a robust speed gain; single-fit margin is only 29 ps against 16 ns. Neither occupied-slice packing nor internal timing establishes board closure. V6 warning class counts remain unchanged; four existing disabled-observation nodes exchange trimming categories, MAP/PAR retain Security 42/43/44, and neither primary TRCE report has a WARNING entry.

Actual path audits cover the V6 constrained top 20 and C5's 20 setup/20 hold paths at all four corners. The old named decoder family is absent only from those reported samples. V6 now reports timer/deadline control into shared write-address selection and M2D range/ownership into bank writes among its limiting paths. C5 retains scheduler completion/read selection and later arithmetic; its slow 85°C worst path has 37 levels, so simpler source decode does not mean every path became shorter. Source aliases do not prove instruction sensitisation or justify a false path. Independent final physical review finds no blocking evidence discrepancy. Enabled-FPU PPA and external-I/O/PCIe/board timing remain unqualified. Full functional qualification includes 54 stock and 54 fast T425 TVS1 cases, all 481 T805G cases including 432 FP cases, and both 690-snapshot ordered TVS2 sessions. The T425 TVS1 profiles use accurate timing; T805G TVS1 uses ACCURATE_INSTRUCTION_TIMING=0. These functional results do not establish FPU-enabled physical performance.

## Historical selector and FPU qualification

The following records preserve the original PR23, PR24 and PR25 qualification
and measurements. Their JSON files are imported byte-for-byte from commits
`868c621`, `bd66ca9` and `045e73d`, including original capture revisions,
dirty flags, source hashes and historical status labels. No capture field is
rewritten to identify the current integration. Earlier raw probe figures remain
labelled as superseded where applicable.

These source-specific results do not qualify the FPU-only combination with
the later PR29–32 core. Fresh FPU-only smoke/full/synthesis/TVS acceptance is
pending, and current enabled-FPU physical performance is unmeasured. PR23 and
PR28 remain held; the current core is unchanged from qualified PR32.
The [comparison policy](maintenance.md#fpga-comparison-policy) governs new
measurements; standalone and historical enabled-FPU estimates do not add to
the newer FPU-disabled V6/C5 results.

### Remaining write-selection area qualification — held

Original PR23 source and capture; the following outcomes are historical. The
implementation is not included in current main or the FPU-only proposal. The
current portable probe below is separate and has no full current selector TVS
acceptance.

The [qualification record](investigations/remaining-selection-qualification.json)
identifies the source, benchmark settings and matched vendor measurements for
12 further register write selectors and removal of unused serial SHL/SHR
combinational results. Independent source review checks all 54 write sites,
selector widths/defaults, old-value dependencies, task callers and serial-shift
control flow. Reversing the selector transformation and the two shift guards
reconstructs the baseline core exactly. This establishes the reviewed structural
changes; it is not an exhaustive whole-core equivalence proof.

ISE 14.7 XST on `tb/ebaz_t425.v`, using its default instruction and timing
settings, reports 25,479 → 23,488 LUTs on XC7Z010CLG400-1. Registers change
from 5,716 to 5,720, with one RAMB36 retained. An EDIF comparison attributes
the four additional flip-flops to previously merged `sched_resume_next_r`
bits; the selectors introduce no clocked storage. Estimated period changes
from 23.580 to 23.161 ns. The result still exceeds the device's 17,600 LUTs
by 5,888. These are synthesis estimates, with no routed timing or fit claim.

Matched Quartus 13.0.1 analysis/synthesis on EP2C35F484C8 reports
28,093 → 28,034 LEs, retaining 5,718 registers and 32,768 RAM bits. Both maps
complete with zero errors and the same 28 warnings after source-line numbers
are normalised. Four compilation processors are requested in both runs.

The record includes 372 smoke checks, 1,013 regression tests without skips,
19 generic synthesis profiles and passed hosted checks. Fresh external TVS
acceptance is pinned to clean revision
`4922f76567869df52d2632f91fb192ceb55648a2`, with 518 frozen functional inputs
and 3,929 corpus files. Its independent verifier checks exact source,
executable, configuration and inventory identities, full packet consumption,
unmasked byte equality and ordered TVS2 session metadata.

TVS1 stock and fast T425A each pass all 54 cases and 3,179,360 packets;
T805G passes 481 cases and 4,680,928 packets, including 432 FP cases and
1,819,648 packets. TVS2 T425C and T805G each pass all 690 ordered cases.
The earlier [main integration acceptance](investigations/optimisation-integration-qualification.json)
remains pinned to its own source; its packet results were not transferred.
This documentation-only follow-up preserves the replay's clean-source capture
and changes no functional inputs. Vivado comparison and physical fit remain
separate qualifications.

### FPU arithmetic datapath qualification

Original PR24 source and capture; the following outcomes are historical.

The [datapath qualification record](investigations/fpu-datapath-qualification.json)
separates Dispatch operand selection, rounding-decision proofs, finite numerical
and completion-cycle comparisons, and matched vendor measurements. The manual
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
qualification below; neither probe supplies acceptance for that source.

### Converter-parts qualification

Original PR25 source and capture; the following outcomes are historical.

The [converter qualification record](investigations/fpu-converter-qualification.json)
pins final converter source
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
because simulation-local names shadowed module registers. That attempt is
archived separately; the final source renames those locals and completes
every required gate.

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
The qualification record contains per-profile parameters, executable and
manifest hashes, paired measurement provenance and reproduction commands.

### Current portable selector probe — held, not adopted

The [curated record](investigations/current-selector-portability-probe.json)
compares a selector/FPU source proposal with qualified PR32. Both physical
profiles disable the FPU, so these results evaluate the default T425 hardware
and do not measure the enabled-FPU proposal. The current source inverse and
leaf checks passed, and eight focused retry tests passed. No full current
selector regression or TVS acceptance is claimed.

| Matched single fit | PR32 parent | Selector proposal |
| --- | ---: | ---: |
| Virtex-6 MAP LUTs | 24,877 | 25,464 |
| Virtex-6 flip-flops | 5,570 | 5,564 |
| Virtex-6 routed minimum period | 15.971 ns | 15.957 ns |
| Virtex-6 reported Fmax | 62.613 MHz | 62.668 MHz |
| Cyclone V fitted ALMs | 13,803 | 13,651 |
| Cyclone V registers | 5,562 | 5,562 |
| Cyclone V worst restricted Fmax | 41.79 MHz | 39.63 MHz |

Virtex-6 uses the same XC6VLX365T-1FF1156, 16 ns constraint and MAP cost 3.
It adds 587 LUTs for a 0.088% clock point difference; setup/hold/switching
errors remain zero with only 43 ps margin. Cyclone V uses the same
5CGXFC7C7F23C8, 20 ns constraint and seed 1. It saves 152 ALMs while reported
restricted Fmax falls 5.17%; setup worsens to −5.233 ns and still misses
50 MHz. Memory stays one RAMB36 on V6 and four M10Ks/32,768 bits on C5;
both use zero DSPs. These are single-fit trade-offs, not robust maximum clocks
or board closure. Warning changes are not curated in this negative record.
PR23 remains held and its original historical qualification JSON is unchanged.

### Current FPU-only integration acceptance

The exact PR24/25 numerical modules and thirteen optional manual fixtures
are integrated with the merged PR29–32 core. The core remains byte-identical
to qualified PR32; PR23's selectors and serial pruning are excluded.
The [current record](investigations/fpu-current-integration-qualification.json)
preserves fresh acceptance of this combination, separately from the original
historical records and held selector probe.

All 372 smoke tests, 1,013 full tests without skips and nineteen synthesis
profiles passed. TVS1 passed 54 stock and 54 fast T425A cases and all 481
T805G cases, including 432 floating-point schemas and 1,819,648 FP packets.
Ordered TVS2 passed all 690 complete snapshots for each of T425C and
FPU-enabled T805G. Final verification checked actual source/binary/configuration
identity, complete inventories and consumption, and raw byte-exact unmasked
outputs against 531 frozen functional inputs and 3,929 corpus files. The
71 proof inputs and ten runners are separately bound. Capture revision is
`629d9f4` with `source_dirty=true`; final merge ancestry does not change it.

Fresh leaf/caller SAT, directed X/Z checks and meaningful negative controls
passed for the exact numerical sources. These remain bounded combinational
proofs, not whole-core induction. Both actual T425 hardware hierarchy views
exclude the changed numerical modules, with the other 39 benchmark sources
unchanged. The original PR32 physical captures are therefore retained only
as FPU0 hardware-equivalent references: no fresh fit, identical vendor output
or post-route equivalence is claimed. Current enabled-FPU physical performance
on V6/C5 is unmeasured. Historical unit/Artix estimates retain their original
profiles and cannot be added to default T425 savings.

### ENDP eligibility screening — parked

This research probe demonstrates screening before full qualification. Baseline
main `4c35fc31` has core SHA-256 `53cdd4b2d743e5b2c5de2aa632ab2aa81aaaeac6f046d7fd0d24375dc0502fc9`.
The uncommitted ENDP-only core was
`445840f42ccf0d7f68e2d91c878e0d5d762c0b0294242790aab7c373141ae8f3`;
it contains neither held PR34 routing nor PR28 bank changes.

Only the `endp_decode_read` consumer replaces general scheduler eligibility
with an ENDP-specific predicate. It retains accurate-mode/secondary-opcode,
clean-status, PC/next-PC, engine/port, A/A+4 and own-front/sentinel/range checks.
General `sched_arm`, every other caller, address arithmetic, state updates and
RAM arbitration are unchanged. Unknown opcode simulation uses the exact old
composite expression outside hardware. A full-source inverse restored the
baseline bytes.

The source-bound binary check passed in explicit-SYNTHESIS and pragma-only
views. Independent A+4 and own-front-minus8 mutations produced four actual
captured-flag/fast-read consumer counterexamples. Finite simulation passed
1,555 vectors, including 530 X/Z cases and two forced fallback witnesses.
Typed shared cutpoints and an arbitrary common accepted-ENDP enable bound
these checks: they are not whole-CPU induction, exhaustive four-state coverage,
RAM-content/latency proof or complete capture-state induction.

Smoke passed 372 tests. The alias, Analyse/reset/stall and fetch-coherence
methods listed in the [screening policy](maintenance.md#screen-before-full-qualification)
passed on baseline and candidate: 36 alias rows, 32 safety scenarios and three
store-position programs. All alias rows were byte-identical, including
accepted-opcode→commit and →successor intervals. Baseline runtime was 53.543 s;
candidate runtime was 69.383 s. These figures measure the selected tests,
including their build behaviour, not the full regression.

One matched physical point per platform retained the existing parts/grades,
images and settings. The T425/C012/B008 profile uses accurate timing, 4 KB,
no external memory and T800/FPU/observation disabled. The PR32 physical parent
is retained as an FPU0 hardware-equivalent reference: current main differs only
in two numerical units proven absent in that hierarchy. No fresh baseline fit
or current enabled-FPU measurement is claimed.

| Metric | Retained parent | ENDP probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,252 |
| V6 occupied slices | 7,431 | 8,488 |
| V6 Fmax point | 62.613 MHz | 62.555 MHz |
| V6 margin at 16 ns | 29 ps | 14 ps |
| C5 fitted ALMs | 13,803 | 13,885 |
| C5 worst restricted Fmax | 41.79 MHz | 42.91 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −3.303 ns |

V6 uses 625 fewer LUTs but 14.22% more slices without a clock improvement.
C5 costs 82 ALMs (+0.59%) for a 2.68% single-fit clock point and still fails
50 MHz; its worst hold slack is +0.166 ns. RAM remains one RAMB36 on V6 and
four 1024×8 M10Ks/32,768 bits on C5, with zero DSPs and unchanged MIF bytes.
V6 reports no setup/hold/switching errors. Existing warning classes and C5
Critical Warnings remain; they are not a clean-warning or board-timing result.
The V6 control-set count remains 179, so an increase in that count does not
explain the poorer packing. The actual packing cause is unresolved.

Park the probe without production adoption or a code PR. Its results do not
justify the full qualification cost: no full 1,013-test regression, nineteen
profile synthesis campaign or five-suite TVS acceptance was run for this
source. The unchanged required landing gates remain available for a worthwhile
finalist. Single-fit points do not establish robustness, a frequency ceiling
or board I/O closure. Raw reports and hashes remain retained as experiment
evidence; the conclusions above do not depend on transferring acceptance from
another source.


### Store/prefetch comparison screening — parked

A second independent probe on main `4c35fc31` specialised the same-word
comparison used by fast-store prefetch for the default 1024-word internal RAM.
Candidate core SHA-256 was
`b2c16158f56438f8683c278ff480a104c3a75c069b5f79aaef6743fa7604460b`.
For a store already inside that window, the words are equal only when the
prefetch prefix is `0x80000`, its ten word-index bits match the store, and its
low address bits are zero. Prefetch eligibility uses the negation of that
equality: external and unaligned prefetch addresses remain different words.
Prefetch addresses remain arbitrary. Other geometries and unknown addresses retain the original
full-width comparison; original range, ownership and state guards are unchanged.

Source-bound checks passed in explicit-SYNTHESIS and pragma-only hardware
views. Two mutations of the upper-prefix/low-bit predicates produced four
counterexamples across the two hardware views at actual prefetch-issue
consumers. Finite full-arithmetic simulation
passed 1,405 checks, including 362 X/Z cases. A separate derived-address leaf
passed 131 checks, with 42 negative-control differences and two forced fallback
witnesses. Those leaf witnesses do not establish upstream four-state
reachability. Typed shared controls and a derived symbolic geometry bound the
proof; it is not whole-CPU induction or exhaustive four-state verification.

Smoke passed 372 tests. The three ENDP-screen methods plus
`tests.test_native_store_order.NativeStoreOrdering.test_word_store_waits_for_prefetch`
passed in 79.208 s, including the nondefault zero-internal-RAM fallback and
reset/store/prefetch ordering checks. The existing exact-source baseline
screen was revalidated; all 36 candidate alias rows were byte-identical.
No full regression, nineteen-profile synthesis or five-suite TVS acceptance
was run for this research source.

The parts, grades, constraints, retained FPU0 reference and profile are the
same as the preceding ENDP comparison. Each probe is independent:

| Metric | Retained parent | Prefetch probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,367 |
| V6 occupied slices | 7,431 | 7,871 |
| V6 Fmax point | 62.613 MHz | 62.523 MHz |
| V6 margin at 16 ns | 29 ps | 6 ps |
| C5 fitted ALMs | 13,803 | 13,829 |
| C5 worst restricted Fmax | 41.79 MHz | 40.63 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −4.612 ns |

Park the probe. V6's 510 fewer LUTs come with 5.92% more occupied slices and
no clock gain; C5 costs 26 more ALMs and loses 2.78% Fmax at this single fit
point. RAM remains one RAMB36 on V6 and four M10Ks/32,768 bits on C5, with
unchanged initialisation bytes and no DSPs. V6 reports zero timing errors;
C5 still misses 50 MHz and has +0.159 ns worst hold slack. These results
demonstrate why LUT counts alone and a single vendor are insufficient gates.
They do not establish a performance ceiling or board I/O timing closure.


### Scheduler B-register restore-source screening — parked

A third independent probe on main `4c35fc31`, core SHA-256
`5e3ba45addd8e4731ca790017ecf6f601f057262e0eb8090a0098d6ceaa450a7`,
changed only the saved-B restore selection and its final writeback case.
In `StSnpRstN`/save slot 3, procedural known-true `sched_bank_read` selected
new source 17, `completion_core_rdata`; other or unknown ownership retained
source 12, `body_rdata`. Every other source-12 consumer, address, request,
port owner and architectural cycle stayed unchanged.

Source-bound local next-BREG/address/ownership equivalence passed in both
hardware views. Two mutants tested in both views produced four next-BREG
counterexamples: forcing direct bank data on a routed restore and using the
external live response instead of the owned bank word. These are abstract
local-action witnesses, not whole-CPU reachable traces. The check does not
model unchanged other-state/task BREG writes or storage/response history.
Common data cutpoints do not imply distinct bank words at identical addresses.
Finite simulation passed 694 checks, including 436 X/Z vectors.

Smoke passed 372 tests. Three focused methods passed 58 scenarios in 76.887 s:
24 saved-MOVE checkpoints, 32 scheduler safety cases and two real event/link
MOVE2D resumes. The two new baseline methods passed in 59.172 s; the exact-source
safety baseline was revalidated and reused. All 24 baseline/candidate saved-MOVE
checkpoint outputs were byte-identical, including their cycle counts. Timing
modes and an external MOVE source do not establish routed scheduler-bank
restore coverage; that fallback remains within the local proof's stated scope.
Existing assertions, deadlines and skip rules were unchanged.

Using the same independent T425 profile and retained parent as above:

| Metric | Retained parent | Restore probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,628 |
| V6 occupied slices | 7,431 | 8,844 |
| V6 Fmax point | 62.613 MHz | 62.566 MHz |
| V6 margin at 16 ns | 29 ps | 17 ps |
| C5 fitted ALMs | 13,803 | 13,870 |
| C5 worst restricted Fmax | 41.79 MHz | 41.78 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −3.933 ns |

Park the source uncommitted. V6 saves 249 LUTs but occupies 19.02% more slices
without a clock improvement. C5 adds 67 ALMs with essentially unchanged speed
at displayed precision. V6 has zero reported timing errors; C5 still misses
50 MHz, with +0.139 ns worst hold slack. RAM/MIF contents, block counts and
zero-DSP use remain unchanged. Existing warning classes remain. V6 control
sets rise from 179 to 180, while sites lost to control restrictions fall from
486 to 466; those aggregates do not establish the packing cause. No full
regression, nineteen-profile synthesis or five-suite TVS qualification was run
for this rejected probe. The single physical points establish neither a
frequency ceiling nor board I/O closure.


### Early private scheduler-bank tap screening — parked

Core SHA-256 `273664c84af651de9b5669159aa755134eb211dd214f4cd162d1a49a6a5fa66d`
was an independent probe on main `0e22b91`. It changed only the private
`completion_bank_addr` selector: retain reset, busy, armed-write, restore-state
and full core-window checks while omitting command permission from the peek.
The real `sched_bank_read`, request, port ownership and body-enable equations
stayed unchanged. Unknown controls, state or addresses used the original
selector under both hardware-exclusion styles. No state or cycle was added.

Two hardware views passed compositional equivalence for the actual 20-word
bank and local memory-sequencer action, with guarded main/FP/Analyse data
obligations. Two mutants in both views produced four counterexamples at
actual captured-response/request outputs. The busy guard matters: a response
can be captured while the FSM is stalled. An independent source review supplied
the consumer-closure argument. Common FP decode, prefetch, save-data and backend
cutpoints and earlier common updates remain outside the extracted action;
this is not whole-CPU induction or an exhaustive four-state proof.

Finite simulation passed 209 checks, including 164 X/Z vectors. Assertions
covered blocked request→busy response→command release, a simultaneous engine
write and pre-edge read, fresh-bank consumption, captured-response forwarding
through a read/write gap, prefetch and pending-work reset/START cancellation.
All 16 engine byte enables passed an independent same-word priority oracle.

Smoke passed 372 tests. Four unchanged methods passed 53 scenarios in 83.782 s:
24 saved-MOVE checkpoints, 20 interrupted-timer/reset/Analyse cases, eight
delayed reset/perform commands and one FPU-enabled timer-preemption program.
All 24 saved-MOVE checkpoint outputs were byte-identical to the revalidated
baseline, including cycle counts. The command tests do not directly assert
the exact blocked-restore overlap; the compositional temporal check supplies
that bounded evidence.

The same T425 profile and retained FPU0 hardware-equivalent references used
for the preceding screens give these independent physical points:

| Metric | Retained parent | Private bank-tap probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,384 |
| V6 occupied slices | 7,431 | 8,458 |
| V6 Fmax point | 62.613 MHz | 62.520 MHz |
| V6 margin at 16 ns | 29 ps | 5 ps |
| C5 fitted ALMs | 13,803 | 13,797 |
| C5 worst restricted Fmax | 41.79 MHz | 39.36 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −5.404 ns |

Park the probe uncommitted. V6 saves 493 LUTs but occupies 13.82% more slices
without a clock gain. C5 saves six ALMs while losing 5.81% Fmax at this fit
point. RAM/MIF contents remain unchanged: one RAMB36 or four M10Ks/32,768 bits,
with zero DSPs. V6 reports zero timing errors; C5 still misses 50 MHz, with
+0.152 ns worst hold slack. Existing warning classes remain. No full
regression, nineteen-profile synthesis or five-suite TVS qualification was
run for this rejected source. The FPU-enabled test is a correctness witness;
these physical figures cover the FPU-disabled T425 profile.

### ISE physical register-duplication comparison — measured

MAP can duplicate registers during timing-driven placement; global
optimisation disables this separate option (Xilinx, 2013,
[UG628 v14.7, pp. 89 and 94–97](https://docs.amd.com/api/khub/documents/OxIb6JgZldFkcqM0jPOm9A/content)).
The option description does not state an omitted CLI duplication default. Use an
explicit off/on comparison to isolate the setting instead of assigning an
assumed off value to the historical implicit profile.

Both roles reuse the same accepted FPU0 NGC and 41 archived sources, with
fresh NGDBuild and unchanged V6 part, 16 ns constraint, MAP cost 3/high effort
and PAR high effort/two workers. Only `-register_duplication off` versus `on`
differs. No fresh XST, HDL change, retiming, global optimisation or inherited
NGD/NCD/PCF is involved. The archived numerical units differ from current main
only in the two units proven absent in this FPU0 hierarchy. C5 sources and
options stay unchanged; no new Altera or enabled-FPU result follows.

The explicit-off run reproduced the retained implicit profile's map and timing
figures. This is a fresh control point; it does not prove a universal default
for omitted options. Both four-stage runs and their containers exited zero.

| Metric | Explicit off | Explicit on |
| --- | ---: | ---: |
| Mapped LUTs | 24,877 | 25,116 |
| Occupied slices | 7,431 | 7,469 |
| Flip-flops | 5,570 | 5,583 |
| Slice register sites | 5,721 | 5,734 |
| Unique control sets | 179 | 183 |
| Routed minimum period | 15.971 ns | 15.929 ns |
| Fmax point | 62.613 MHz | 62.779 MHz |
| Margin at 16 ns | 29 ps | 71 ps |

The on-run PSR reports 13 registers and 239 LUTs added by replication, with
252 distinct fanout-optimisation detail rows. Global optimisation, retiming,
equivalent-register removal, logic optimisation and clock gating are off;
timing-driven placement and register duplication are on. The added register
names cover `ibyte[0]`/`ibyte[1]`; the LUT families include mux, shift/opcode,
bank-index, prefetch and request controls. These optimised names are report
identities, not proof of an executable instruction or exact source assignment.

The observed 42 ps period reduction is +0.264% Fmax, costing 0.96% more LUTs,
13 additional flip-flops and 0.51% more occupied slices. Retain the profile as
an optional experiment; this single point does not justify changing the
established settings. Both reports have zero setup/hold/switching errors,
one RAMB36 and zero DSPs. The option changed the netlist as intended, but a
small gain at a fixed timing-driven constraint does not establish placement
repeatability, tighter-clock closure or a performance ceiling. External I/O
remains unbudgeted.

No production source or tool default changed. The unchanged-source compiled
netlist comparison required no new full regression or TVS run; it establishes
an implementation-profile result, with no new enabled-FPU or Altera measurement.

### Final MAP LUT-combining screen and campaign stopping point

The final isolated physical screen adds only MAP `-lc auto` to the accepted
compiled design, retaining explicit register duplication off. The completed
explicit-off control above is reused; the candidate has fresh NGDBuild, MAP,
PAR and TRCE with the same NGC, archived sources, part, 16 ns, cost 3 and effort.
There is no fresh XST or RTL change. MAP documents `-lc off` as its default,
with `auto` balancing compression and performance (Xilinx, 2013,
[UG628 v14.7, pp. 90–91](https://docs.amd.com/api/khub/documents/OxIb6JgZldFkcqM0jPOm9A/content)).
The control already contains 3,316 dual-output LUTs.

| Metric | Control | MAP combining auto |
| --- | ---: | ---: |
| Mapped LUTs | 24,877 | 24,652 |
| Logic LUTs | 24,783 | 24,584 |
| LUTs using both O5 and O6 | 3,316 | 3,515 |
| Occupied slices | 7,431 | 7,438 |
| Flip-flops | 5,570 | 5,570 |
| Slice register sites | 5,721 | 5,820 |
| Unique control sets | 179 | 179 |
| Routed minimum period | 15.971 ns | 15.949 ns |
| Fmax point | 62.613 MHz | 62.700 MHz |
| Margin at 16 ns | 29 ps | 51 ps |

All four stages and the actual container exited zero, without an out-of-memory
termination. Both reports have zero setup, hold and switching errors, one
RAMB36 and zero DSPs; existing warning classes remain unchanged. The candidate
saves 225 mapped LUTs (0.90%) but uses seven more slices (+0.094%). The extra
99 register sites are AND/OR logic, not flip-flops. The 199 additional
dual-output LUTs correspond to the reported logic-LUT reduction; the remaining
26 saved LUTs are route-throughs. No PSR was produced, so these counts do not
identify individual transformed source expressions.

The 22 ps period improvement is +0.138% Fmax at this single fixed-constraint
point. Its worst reported path now runs from a core-bank flip-flop to an
A-register flip-flop, with seventeen logic levels. These optimised aliases do
not prove an executable instruction or exact source assignment. Retain the
established settings; the small result does not establish repeatability or
justify combining options. C5 sources and options remain unchanged; no new C5
or enabled-FPU measurement follows. The unchanged compiled-design experiment
requires no new full regression or TVS qualification.

After reviewing the completed final result, the requested independent Astra
review agrees with ending the incremental campaign. The four recent RTL
screens saved roughly 1–2.5% of V6 LUTs but occupied roughly 6–19% more slices,
with mixed or adverse C5 clock results. Physical register duplication changes
the critical path for only 42 ps at extra area. Together these results make
further nearby selector rewrites a poor expected return on qualification
effort. Keep rejected sources parked and established defaults. Repository
close-out subsequently closed PRs [#23](https://github.com/philpem/veriputer/pull/23),
[#28](https://github.com/philpem/veriputer/pull/28) and
[#34](https://github.com/philpem/veriputer/pull/34) without merging, retaining
their source-specific qualification records. No further optimisation is queued;
the next code-review, cleanup and documentation pass starts with a plan for
review before implementation.

This is a practical stopping point for the measured profile, rather than an
absolute frequency ceiling. Timing-driven fits target 16 ns; clustering near
that constraint does not show the tightest achievable period. The control's
worst path has 25 logic levels and 78.5% routing delay, and duplication moves
the worst path into a different cone. The reports do not identify a single
remaining local rewrite with a demonstrated substantial gain. No further
fit, constraint/seed sweep or RTL probe is scheduled.

Microcoding, added pipeline boundaries or a revised cycle schedule would be
separate architectural work with new compatibility obligations. Vivado and
board integration remain separate work; external I/O is still unbudgeted.
The retained C5 result still misses 50 MHz. These FPU-disabled measurements
establish no enabled-FPU physical result.
