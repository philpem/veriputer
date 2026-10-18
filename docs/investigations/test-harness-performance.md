# Test harness performance

The October 2026 harness changes reduce repeated compilation, simulator
launches and duplicate FP vectors while retaining the architectural checks.
The [measurement record](test-harness-performance.json) contains the sampled
timings, tool versions, case counts and retrieved Actions job timestamps.
Its baseline revision is `757f81e68275fac168293d785682fb5a17008cc8`.

For the chronological checkpoints and focused gains, see the
[improvement progression](test-harness-progression.md).

## Local measurements

Docker measurements used Verilator 5.032, Python 3.13.5, two compiler jobs and
one simulator at a time. The batching comparison ran the same complete argument
lists through the same executable, first as individual processes and then as
batches. Each case still constructs a fresh DUT and performs reset and image
loading; the scoreboard assertions are unchanged.

| Workload | Cases | Standalone processes | Batch processes | Standalone time | Batch time |
|---|---:|---:|---:|---:|---:|
| Divide core | 2,856 | 2,856 | 12 | 7.898 s | 1.487 s |
| Multiply core | 1,228 | 1,228 | 18 | 3.401 s | 0.650 s |

These are execution-only samples. Six fresh model builds took 80.167 seconds
for divide and 77.840 seconds for multiply; caching that setup addresses a
larger cost than batching alone.

The final full gate recorded 32 real cache builds totalling 381.117 seconds
for the 13 migrated arithmetic/FP classes. Mocked cache-unit-test events are
excluded. Two subsequent warm passes, each containing all 25 tests in those
classes, made 36 cache requests and performed zero builds. Class setup took
6.282 and 6.334 seconds; test bodies took 35.944 and 35.354 seconds. A guard
rejected compiler requests during these passes. They used one Docker CPU while
the full regression ran concurrently, so these timings describe this workload
and allocation. The build total and warm setup timings measure different scopes;
they are not a controlled whole-suite speedup ratio.

The 36 fixture requests share 32 executables. Instruction timing shares with
serial NORM in each timing mode; serial DIV shares with serial longshift in
each timing mode. A separate small real RTL fixture also passed after a cold
build and a warm hit, with its generated build directory discarded.

Stable complete-tuple deduplication in `tests/test_fp_arith.py` reduced 79,192
requests to 65,160. The complete input tuple sets and their first-occurrence
order are preserved, including operand extension tags. Generation consumes
the same random sequence before deduplication. The testbench still checks
busy input mutation and transaction handshakes. Warm execution fell from
2.078 to 1.701 seconds in the sampled runs. Fresh build/setup varied from
2.964 to 2.538 seconds; that variation is not evidence of a deduplication
benefit. Unary ignored-operand combinations and the arithmetic timing-mode
matrices remain covered.

These samples do not establish an equivalent reduction in whole-suite time.
See [Reusing regression executables](../verification.md#reusing-regression-executables)
for cache ownership, provenance checks and cleanup.

## Hosted baseline

The audit retrieved official Actions metadata, job steps, selected-suite logs
and the timeout annotation. The following are pre-change runs with different
selected workloads; they are not a before/after comparison.

| Run | Revision | Result | Selected suites / trace programs | Quick job wall time | Check step |
|---|---|---|---|---:|---:|
| [38736665955](https://github.com/philpem/veriputer/actions/runs/38736665955) | `757f81e` | Passed | 9 / 53 | 183 s | 146 s |
| [38729422856](https://github.com/philpem/veriputer/actions/runs/38729422856) | `5e69257` | Timed out | 45 / 53 | 496 s | 473 s |
| [38625659078](https://github.com/philpem/veriputer/actions/runs/38625659078) | `4950ead` | Passed | 19 / 53 | 398 s | 372 s |

The cancelled run's check annotation states that the job exceeded its
eight-minute execution limit. Its final selection artifact was absent because
the runner writes that artifact after executing the selected tests. The later
successful run had a narrower workload and does not establish that the timed
out workload now fits the limit.

The hosted images used Ubuntu 24.04.5, Verilator package `5.020-1` and Yosys
package `0.33-5build2`. Tool installation took 15–21 seconds in the two newest
runs. No build-cache action was configured. Captured setup output does not
provide a complete compilation/execution split, so the whole check step must
not be counted as compilation.

The record also retains older failed regressions and the separate qualification
pilot. For example, run `38538383586` occupied 1,737 seconds of workflow span
and 2,534 aggregate job seconds; its regression failed. The pilot
`38403317655` occupied 3,097 seconds, including 3,064 seconds of qualification.
Workflow span and summed job occupancy describe different quantities, and
neither is asserted to equal billed minutes.

## Whole-suite warm profile

An unchanged-tree profile at `dfe88ad` passed all 768 tests without skips in
994.608 seconds (16 minutes 35 seconds), with the supported persistent caches
warm. The earlier full gate took 1,375.322 seconds (22 minutes 55 seconds)
with the new 32-executable fixture cache cold. Both timings exclude preceding
lint. The observed difference is 380.714 seconds, about six minutes 21 seconds.
This is one sample pair: the earlier run had concurrent synthesis and a later
focused benchmark; the warm run had profiling overhead and no other validation
containers. It does not isolate a precise causal speedup ratio.

The [warm-profile record](test-harness-warm-profile.json) preserves the workload,
timing method, result, build inventory and ranked costs. Class setup and teardown
were timed separately from test wall time. Subprocess timing identifies known
fresh temporary builds; incremental build checks are excluded from the table.
Direct `Popen` execution remains included in test wall time rather than being
misreported as compilation.

The 13 migrated classes made 36 cache requests, all hits, using 32 executables.
Another 34 temporary SystemVerilog configurations across 20 modules still
rebuilt, consuming 515.709 seconds in their build commands, about 52% of this
run. Their source assertions remain necessary; the compilation is reusable.

| Largest temporary builders in that run | Configurations | Build time |
|---|---:|---:|
| `tests/test_mem_t425_wait.py` | 1 | 104.883 s |
| `tests/test_mem_t425_zero.py` | 1 | 52.808 s |
| `tests/test_mem_t425_dma.py` | 1 | 44.506 s |
| `tests/test_mem_t425_bridge.py` | 8 | 43.682 s |
| `tests/test_native_store_order.py` | 3 | 35.499 s |
| `tests/test_rom_entry_bytes.py` | 1 | 33.053 s |

The memory-wait simulator itself ran in 0.017 seconds. This split motivated
the static-fixture migration described below. At this revision the helper
conservatively hashed all repository RTL and testbench sources. The next phase
introduced a checked explicit dependency scope for standalone fixtures to retain
compatible builds after unrelated edits.

Long-shift, NORM and BITCNT tests made 8,242 simulator launches, consuming
24.251 seconds in those processes in this run. Their core cases already used
the instruction-timing harness with batch support, making them a smaller
measured batching target than the temporary builds.

ISPY single, line and multi-link discovery test bodies totalled 162.916 seconds.
They exercise integration behavior and are not redundant compilation. Preserve
their assertions; profile transport/execution separately if they become the
dominant cost after build reuse.

Current-word coherence, engine-wake and FP-activation fixtures generate source
files under changing temporary paths. They need stable logical input identities
and content hashes before cache migration; stripping paths alone could hide
different inputs or include resolution. Keep that change separate from the
static-builder migration.

## Static fixture reuse and remaining batches

The next implementation migrates all 34 static configurations in the 20-module
inventory to the executable cache. Their build flags, source lists, parameter
profiles, timeouts, runtime arguments and semantic assertions are preserved.
Negative lint/synthesis checks still execute. Simulators use private working
directories and retain runtime images through execution.

The helper's default scope still conservatively hashes repository source trees.
The new explicit scope supports audited HDL-only `--binary` fixtures. It hashes
listed sources and the recursive literal include closure, including existing
lookup candidates that could shadow an include. Before publishing, it checks
Verilator's dependency file against those inputs and the fingerprinted tool
binary/runtime. Unknown consumed files reject publication. Unsupported options,
macro includes, symlink lookup paths and injected native inputs fail closed;
source changes during compilation still reject publication. Fourteen new unit
tests cover this scope, and helper changes select a real refresh-fixture
execution in quick CI.

Long-shift, NORM and BITCNT now run their 8,240 core records in 14 batches,
with the two standalone long-shift unit launches retained: 8,242 processes
become 16. An ordered HEAD-versus-working-tree capture matched every executable,
non-image argument and image SHA256. Every case retains its original reset,
flag, halt, alignment and latency checks. Images have distinct names and remain
available until their batch completes.

A same-executable comparison ran all 8,240 core cases both standalone and
batched. Standalone process wall time totalled 23.027 seconds; the 14 batches
totalled 3.770 seconds. Both paths passed every scoreboard. This focused
comparison excludes build setup and image generation; it does not describe
whole-suite runtime.

The full cold-entry gate passed 782 tests without skips in 1,459.682 seconds
(24 minutes 20 seconds), excluding preceding lint. All 66 entries for the new
helper version were cold: 34 static builds totalled 555.583 seconds in cache
build logging, and 32 repository-scope builds totalled 405.069 seconds. Legacy
model directories were retained. Synthesis ran concurrently during the earlier
portion, so this cold run is not a controlled comparison with earlier timings.
The separate smoke gate passed 260 tests and synthesis passed all 18 profiles.

The unchanged warm run passed all 782 tests without skips in 457.964 seconds
(7 minutes 38 seconds). The previous warm profile took 994.608 seconds
(16 minutes 35 seconds): an observed reduction of 536.644 seconds, about 54%.
Both profiles ran serially without concurrent validation. This is one local
sample pair; the new run adds 14 cache unit tests and cache-request timing
wrappers. It does not establish hosted CI runtime.

All 70 real cache requests hit 66 existing executables: 36 repository-scope
requests used 32 entries, and 34 explicit-scope requests used 34 entries.
Complete lookup time totalled 6.374 and 4.991 seconds respectively. None of the
34 static configurations invoked Verilator compilation. MemWait's entire
warm test, including lookup and simulation, took 0.150 seconds.

The [phase measurement record](test-harness-static-cache-profile.json) retains
source hashes, cold/warm results, per-module lookup costs, the same-executable
batch comparison and remaining setup/test costs. Raw diagnostic logs remain
under ignored `sim/build/`.

The largest remaining execution cost is ISPY topology discovery: 160.623 seconds
across single, line and multi-link test bodies. Preserve this integration
coverage. The remaining static C++ build candidates identified in that profile use
tracked harnesses with the existing conservative cache scope:

| Fixture | Warm-run class setup | Build inputs |
|---|---:|---|
| `tests/test_start_buffer.py` | 18.609 s | `tb/tb_start_buffer.cpp` plus core RTL |
| `tests/test_core_link_commands.py` | 12.187 s | `tb/core_link_commands_dut.v`, `tb/tb_core_link_commands.cpp` plus core RTL |
| `tests/test_postnormsn_edges.py` (`TestPostnormsnStall`) | 12.103 s | `tb/postnormsn_stall_dut.v`, `tb/tb_postnormsn_stall.cpp` plus core RTL |

Generated-source setup also remains: current-word coherence took 19.301 seconds,
FP activation 12.399 seconds and engine-wake 10.333 seconds. Those fixtures
need stable logical source identities with content/include/override validation;
keep their migration separate from the static C++ fixtures.

## Static C++ fixture reuse

The three C++ fixtures identified above now use the existing conservative
executable cache. Their build flags, source lists, runtime arguments and
assertions are unchanged. A HEAD-versus-working-tree capture matched every
build argument after output-directory normalisation, ordered simulator
arguments, image contents and semantic assertion. The fixtures retain all
44 simulator cases: one START, 40 core-link and three POSTNORMSN cases.

A focused five-method pair passed cold and warm. The cold run took 52.535
seconds and built three executables; the immediate warm run took 0.628
seconds and hit all three entries. Synthesis ran concurrently during both
samples. These focused times exclude lint and do not describe whole-suite
or hosted runtime. The [C++ measurement record](test-harness-cpp-cache-profile.json)
preserves source hashes, per-class setup times and helper build/hit diagnostics.

Hosted comparison support now runs sequential cold/restored diagnostic jobs
against one head and explicit base. The restored job requires the exact cold
archive; selection identities and executable fingerprints remain independent
checks. The [verification guide](../verification.md#measuring-hosted-cache-reuse)
describes dispatch and evidence. Local gates passed 260 smoke tests, 788
regression tests without skips, all 18 synthesis profiles, strict MkDocs and
actionlint. The full regression took 503.180 seconds with concurrent synthesis;
this is a gate timing, not a controlled comparison with the earlier warm profile.
The first hosted dispatch exposed the runtime-path parsing defect described
below. The corrected paired measurement establishes restored performance for
this selection; broad cold checks exceed the production eight-minute budget.

## Current whole-suite warm profile

At `8c4056c`, unchanged unittest discovery passes all 791 tests without skips in
441.340 seconds (7 minutes 21 seconds), excluding preceding lint. No other
local validation containers ran during the measurement. The
[current warm record](test-harness-current-warm-profile.json) preserves source
hashes, tool identity, cache inventory and ranked fixture/execution costs.

All 73 real cache requests hit 69 existing executables: 39 repository-scope
requests across 35 entries, and 34 explicit requests across 34 entries. Helper
diagnostics agree with the profile; temporary cache-unit-test builds are
excluded. The three migrated C++ fixture setups total 0.729 seconds, compared
with 42.899 seconds in the earlier warm profile. The whole suite is 16.624
seconds below the previous 457.964-second sample, with nine additional harness
unit tests. These observed samples do not isolate a causal speedup ratio.

ISPY's three topology bodies total 167.722 seconds and remain required
integration coverage. Other Verilator build requests total 144.182 seconds;
that includes incremental checks and is not compiler-only time. Direct native
compiler requests total 28.654 seconds. Current-word, FP-activation and
engine-wake class setup takes 19.525, 13.517 and 10.617 seconds respectively;
these totals include work beyond compilation.

At that revision, the residual audit identified another 20 static C++
configurations for the existing conservative scope. Their files were unchanged
by that phase; the subsequent migration below covers them.
The following are fresh build-call times from the earlier 457.964-second local
warm profile, not measured savings from an implemented migration:

| Remaining group | Configurations | Observed build time |
|---|---:|---:|
| MUL, DIV, BITCNT, NORM, SHL/SHR and CRC unit fixtures | 14 | 38.521 s |
| Retained-input ACK, boot handover, boot-wire handover and memory reset | 4 | 23.633 s |
| Link engine and link port | 2 | 10.127 s |

The audit prioritised these migrations before generated-source identity
handling. They require preserving each RTL parameter/C++ macro pair, DIV build/run
timeouts and memory-reset `--x-initial unique`. Retained-input ACK and boot
handover use different C++ drivers despite sharing HDL; their executable
identities must remain distinct. The C++ measurement record retains the
per-file/request evidence.

The standalone FP conversion test also generates its C++ driver, so it needs
separate source handling. Debug-break, control-record and branch-timing class
setup includes native relinking against shared generated archives; its total
setup time should not be counted as fresh RTL compilation.

## Hosted runtime fingerprint correction

The first paired diagnostic attempt,
[run 38826676621](https://github.com/philpem/veriputer/actions/runs/38826676621)
at `0786aa3`, failed its cold job after 1,848 seconds. Its selected-check step
took 1,821 seconds for 38 suites and 53 trace programs against base `757f81e`.
All 34 explicit HDL builds compiled but failed dependency validation for
`/usr/share/verilator/include/verilated_std.sv`. The archive save and restored
job were skipped, so this attempt supplies no successful cold/restored ratio.

Ubuntu's Verilator 5.020 prints a compiled-in `VERILATOR_ROOT` followed by an
empty environment assignment. The helper's whitespace expression crossed
that empty line and captured `Supported` from the following heading, producing
`Supported/include` and an empty runtime fingerprint. The corrected parser
keeps assignments within individual lines, ignores empty values and validates
that the runtime directory contains `verilated.h`. It continues hashing runtime
files and rejecting dependencies whose contents changed during compilation.
Regression tests cover the observed output, explicit environment overrides,
missing runtime directories and runtime-file mutation.

The failed attempt published 35 repository-scope executables, with four further
within-job hits. All 34 rejected explicit builds remained unpublished. These
counts exclude 21 events from temporary cache unit-test roots. The
[failed-run record](test-harness-hosted-failure.json) preserves the selection,
timings, cache counts and API/artifact identifiers.

## Identical hosted cold and restored checks

[Run 38838874946](https://github.com/philpem/veriputer/actions/runs/38838874946)
passes both diagnostics at `8c4056c`, against base `757f81e`. Both select the
same 38 suites and 53 trace programs and pass 121 unittest tests. Selection
digest, all 69 executable manifests, build environments and toolchains match.
The [hosted record](test-harness-hosted-profile.json) retains identities, cache
inventory, archive evidence and official job/step timestamps.

| Measured scope | Cold | Restored |
|---|---:|---:|
| Job wall time | 1,776 s (29m36s) | 149 s (2m29s) |
| Smoke, lint and selected-check step | 1,748 s | 123 s |
| Selected runner | 1,737.807 s | 113.566 s |
| Real cache builds / hits | 69 / 4 | 0 / 73 |
| Full cache-request time | 1,641.612 s | 12.780 s |

Both jobs use Ubuntu image `20261012.334.1`, Python 3.11.17 and Verilator 5.020.
The exact 9,956,390-byte archive contains the 69 requested executables. Saving
took two seconds at API timestamp resolution; restoration completed within
one second. The API reports a zero-second restore step because its timestamps
have one-second resolution. Temporary cache unit-test roots are excluded from
reuse counts; helper stdout agrees with the request profile.

The restored run still makes one legacy trace-model build outside this cache,
taking 27.565 seconds. Its log identifies `obj/t425_top` and `tb/tb_t425.cpp`;
it is not a cache miss. Subprocess/request durations overlap, and child-driver
internals are outside the profiler's interception.

The restored diagnostic fits eight minutes for this workload. The cold
diagnostic exceeds that budget; neither result is a production quick-job pass
or a guarantee for other selections. At that revision, production quick remained limited to eight
minutes. A cache hit still executes the selected tests.

## Cold CI continuation and broader executable reuse

Routine CI now handles a managed cache miss through an explicit cold
continuation. The eight-minute fast tier records deferred coverage; a separate
45-minute tier verifies and reruns the same saved selection. The final required
`quick` check accepts only completed coverage. Semantic failures and incomplete
runs cannot select a passing retry. See [Routine PR checks](../verification.md#routine-pr-checks)
for routing, failure handling and manual reproduction.

All built-in `scripts/run_sim.py` models now use the executable cache, retaining
their named paths through atomic relative symlinks. The 27.565-second legacy
trace-model builder identified above is included. Build-command and named-path
capture matches the prior implementation across 410 profiles; filesystem tests
check replacement, an already-open old image, relocation and failure retention.

The remaining 20 static C++ configurations in 12 files also use conservative
reuse. Old/new command capture retains all 34 simulator launches across 26 test
methods, ordered flags and source lists, parameter/macro pairs and explicit
timeouts. Runtime assertions remain, with private run directories.

An isolated two-pass measurement of these 26 tests passes cold and warm:
76.407 seconds with 20 builds, then 4.783 seconds with 20 hits and no builds.
No other local validation containers ran. The instrumentation performs an extra
fingerprint before each timed helper request, so whole-pass times include that
observational overhead. Timed helper requests total 74.541 seconds cold and
2.908 seconds warm. These are focused fixture results, not whole-suite or
hosted speedup ratios. The [phase record](test-harness-cold-routing-profile.json)
retains exact source hashes, normalised build arguments, case-preservation
evidence and measurement limitations.

The real three-trace routing witness records an empty-cache deferral, successful
cold execution and successful warm execution. The final local regression passes
all 802 tests in 370.545 seconds (6m11s), excluding preceding lint, with
`T425_CACHE_ONLY=1` and no concurrent local validation. This policy forbids
repository-scoped managed compilation; temporary fake-root unit builds and
direct generated/native builders remain allowed. The preceding 441.340-second
warm sample had 11 fewer harness tests, so this is not an isolated causal
speedup comparison. The log records 148 real hits across 113 keys and zero managed builds;
fake-root unit events are excluded by matching complete repository cache
manifests. All 269 smoke tests and 18 synthesis profiles pass. The routine hosted checks below validate the new workflow; the earlier
identical hosted measurements describe the preceding implementation.

A subsequent review found that tests invoking `run_sim.py` as a child lost the
typed cache miss before the runner could defer. The CLI now carries only a
validated cache miss through reserved stderr JSON and exit 75; the cache-only
runner restores that type for the exact script and interpreter. Ordinary
errors remain failures. A real child stub witness retains trace and memory
assertions: 0.369s deferral, 18.383s cold, 1.367s warm. The correction passes
88 focused tests, 269 smoke tests, all 805 full tests and 18 synthesis profiles.
The full regression takes 388.400s with concurrent synthesis; this is a
correctness gate rather than an isolated timing comparison. The phase record
separates its source hashes and witness from the preceding measurements.

## Routine hosted quick routing

The new routine workflow passes at `631ad5b`, using explicit base `757f81e`.
[Cold run 38874049423](https://github.com/philpem/veriputer/actions/runs/38874049423)
defers its empty-cache fast attempt with `passed: false`, completes the saved
selection in the cold tier, and passes the final required `quick` check.
[Restored run 38877428824](https://github.com/philpem/veriputer/actions/runs/38877428824)
uses the identical revision, base, 58 suites, 53 trace programs and workload
digest. Both completed selections pass 237 tests without skips.

| Measured scope | Cold continuation | Restored fast tier |
|---|---:|---:|
| Completed selected runner | 1,501.238 s | 80.176 s |
| Job completing coverage | 1,557 s (25m57s) | 118 s (1m58s) |
| First fast-job start through final required-check completion | 1,609 s | 129 s |
| Visible non-unit cache build / hit markers | 90 / 4 | 0 / 96 |

The fast deferral takes 0.306 seconds in the runner; its job takes 41 seconds
including setup. The restored run skips `quick-cold` and restores the exact
11,350,873-byte archive saved by the cold run. Cache counts exclude
source-attested fake unit keys. They are visible log markers, not a complete
executable inventory: parent tests capture child diagnostics, and the warm
corpus preflight adds parent-side requests. No full-manifest equivalence is
claimed. Completed cache-only coverage verifies managed hits under the current
helper policy; direct generated/native builders remain outside that policy.

The subsequent child-routing correction passes separately at `720fde0` in
[run 38877551692](https://github.com/philpem/veriputer/actions/runs/38877551692).
It retains the selection digest and adds three harness tests: all 240 tests
pass in 70.810 seconds, with a 120-second fast job, skipped cold tier and
successful required check. This is a separate revision, not a same-revision
cold measurement. The [routine CI record](test-harness-cold-ci-profile.json)
retains exact selections, results, official job/step timestamps, archive key
and visible cache evidence. These are manual dispatches at an explicit base;
they do not establish an eight-minute guarantee for every PR workload.

## ISPY runtime and scheduling probe

The unchanged three methods in
`tests/test_ispy_topologies.py::TestIspyTopologies` pass all five topology cases
in 161.396 seconds. Setup takes 1.712 seconds, including five cached models
and the native client build. Test bodies take 46.958 seconds for line,
97.254 seconds for the already-concurrent cyclic group, and 15.468 seconds for
single. Simulator waits after client completion total about four milliseconds;
setup and teardown do not explain the remaining runtime.

A separate local probe runs those same three test instances concurrently,
with one class setup and teardown and private sockets/results/cleanup. All
original assertions and topology maps pass in 109.297 seconds, an observed
52.100-second reduction in this pair. Peak simulator/client pairs rise from
three to five. Contention extends the ring3 simulator lifetime from 97.246 to
107.452 seconds, while overlapping the formerly serial line and single cases.
Production scheduling was unchanged at this checkpoint; the retained-trace follow-up below supersedes that decision.

The probe has three fewer records in `all/rtl0.jsonl` (5,554 to 5,551); other
fourteen trace files have matching counts and bytes. Raw traces were not
retained or compared, so content equivalence and the cause of that difference
remain unresolved. Host command arrival can change processing/termination
cycles in `tb/tb_ispy_net.cpp`; that observation does not explain the exact
three records. The [ISPY runtime record](test-harness-ispy-runtime-profile.json)
retains source hashes, process timelines, maps, trace volumes, methodology and
limits. The normal sample briefly overlapped a strict documentation build;
neither sample had concurrent hardware validation. No trace-I/O bottleneck or
hosted scheduling gain is established.

## Retained traces and bounded ISPY overlap

Four alternating samples at `91108cd` retained all fifteen raw traces before
cleanup. Each ran the original three methods and all five topology cases;
all twenty cases passed their existing assertions, including full maps,
line-peer boot and process exits.
The normal samples took 164.045 and 165.467 seconds; overlapping the three
methods took 103.324 and 110.390 seconds under the same ten-CPU Docker limit.
These are local measurements, including trace retention overhead.

All six pairwise comparisons retain every JSON field and type. Of ninety
file comparisons, sixty-eight are byte-identical. Every shared record keeps
its PC, instruction function/operand and workspace pointer. Other differences
occur on node zero, including between two normal runs:

- Early timer reads differ by one tick and propagate through registers,
  division scratch state and workspace writes. The observed division result
  remains twenty.
- Timed ALT setup records different timer values. Channel-input completion
  writes can be attached to different commits because the trace collects
  scheduler writes between instruction commits.
- One ring run omits a genuine run-queue-link write to `0x80000078` that occurs
  in the other three runs. The engine-wake enqueue path in
  `rtl/t425/core/t425_core.v` explains the address and descriptor. Queue
  occupancy is inferred from that source path; the trace does not expose
  scheduler state and cannot prove the exact branch taken.
- One concurrent single-node run records twenty-nine additional terminal
  instructions. Its common instruction sequence still matches the others.

All four fully connected node-zero traces have 5,551 records, including both
normal runs. A separate diagnostic wraps the native client's final socket
close with either zero or 5,000 microseconds of delay, using the same binary
and unchanged simulator/read deadlines. Both focused cases pass. The delayed
close adds forty-five genuine terminal commits; its first three appended
records occupy 310 bytes, matching the earlier count/size difference.
`CloseLink` closes the socket without sending `Q`, and the simulator continues
clocking until it observes EOF. This establishes a termination-window
mechanism. The historical pair's raw traces were lost, so its exact three
records remain unrecoverable. Earlier timer values also differ in the
controlled diagnostic; its complete traces are not a common-prefix proof.

The [retained-trace investigation record](test-harness-ispy-trace-investigation.json)
publishes source hashes, all sample maps/counts/hashes, six pairwise edit
summaries, complete changed records, terminal tails and source pointers.
No differing register or memory write was filtered from the comparison.
These asynchronous host-driven runs establish the existing integration
contract, not cross-run equality of complete traces or a new golden-model
trace equivalence claim.

The fixture now overlaps its five independent simulator/client pairs when
module loading selects all three discovery methods exactly once. A fixed
coordinator runs process work in threads; normal unittest methods, results
and class fixtures remain serial. Each pair owns its socket, traces and
cleanup stack. Workers finish before case cleanup, and class cleanup releases
resources belonging to cases left unrun by failfast. Native clients are killed
and reaped on failure. Seventeen pure-Python lifecycle tests cover selection,
skips, failures and cleanup. Direct class/method selections retain their
existing scope and scheduling. Clock settings, read deadlines, full maps,
boot assertions and subprocess arguments are preserved.

An isolated production module-loader sample takes 111.850 seconds, including
trace retention and one 1.869-second class setup. All three public methods and
five topology cases pass, with five cache hits and ten successful process
exits. This is 52.195–53.617 seconds (31.8–32.4%) below the two unchanged
samples. The source record identifies the changed fixture separately from
the unchanged simulator/cache sources. This single production sample does
not establish hosted performance or a stable timing distribution.

## Generated-HDL fixture reuse

The engine-wake, current-word coherence and FP activation fixtures now reuse
completed generated-source executables. `GeneratedSources.capture` freezes
relative HDL paths and contents; the cache compiles a private copy with the
same layout and validates consumed inputs before publication. Tracked include
paths, source order, core overrides, fast/slow variants, FPU wrapper contents
and runtime assertions are preserved. Compilation remains unbounded through
explicit `timeout=None` calls.

Isolated local samples use the same ten-CPU Docker limit and unchanged sources
within each pass:

| Sample | Seconds | Tests / simulator launches | Build outcome |
|--------|--------:|----------------------------|---------------|
| Unchanged fixtures | 44.777 | 7 / 64 source-audited launches | Four uncached builds; ordinary FPU model already cached |
| Migrated, empty isolated cache | 60.152 | 7 / 64 observed launches | Five builds, including ordinary FPU model |
| Migrated, warm | 2.079 | 7 / 64 observed launches | Five hits |
| Same override bytes at another path | 2.070 | 7 / 64 observed launches | Same five keys and executable hashes |

The warm sample is 42.698 seconds below the unchanged fixture sample, about
21.5 times faster for this group. The cold conditions differ: the migrated
empty cache also compiles the ordinary FPU model that the unchanged sample
already reused. These figures do not establish a cold-time improvement or
hosted performance. Setup and cache lookup timings are nested in suite time.

Changing core bytes at the same override path creates three new keys/builds;
all five affected tests and sixty-two simulator launches pass. Both override
checks place an invalid header beside the selected core; that sibling directory
never enters include lookup. The changed-byte check ran alongside full gates,
so its runtime is validation only.

Twelve pure-Python cases cover snapshot identity, mutation, unsafe paths,
include shadows, missing/undeclared compiler dependencies and failure cleanup.
A separate tiny mixed-source compiler witness checks relocation reuse without
compilation and changed observable output after edits to generated HDL,
generated/tracked includes and a native header. Quick selection for helper
changes includes this witness and the three migrated fixtures.

The [generated-source profile](test-harness-generated-cache-profile.json)
retains source/toolchain identities, model keys and executable hashes,
validated dependencies, per-fixture timings and native launch outcomes.
The initial observer missed a preserved FPU executable alias; its attempt is
excluded and the corrected cold/warm samples are used above. No shared runtime
directories or general parallel test workers were introduced.

## Full warm checkpoint after generated-source migration

An isolated normal discovery run passes all 835 tests in 279.918 seconds
(4 minutes 40 seconds), excluding the preceding lint step in `make test`.
All 152 observed production cache requests reuse 117 existing executables.
`T425_CACHE_ONLY=1` forbids managed misses; subprocess child cache requests
are outside this observer, and legacy direct compiler calls remain possible.
Source hashes are unchanged throughout the run. No other validation container
runs alongside this sample.

The first ISPY topology method takes 104.563 seconds because its cleanup barrier
waits for all five overlapping process pairs. The corpus test takes 16.157
seconds. The new small compiler witness takes 14.330 seconds, including five
intentional fresh compiler requests totalling 13.113 seconds; those builds
validate provenance and are separate from production-cache reuse.

Remaining compiler-request wall time identifies concrete follow-ups:

| Context | Requests | Seconds |
|---------|---------:|--------:|
| Shared control-record, branch and debug setup/linking | 35 | 23.353 |
| ISPY routing stub and native harness | 3 | 7.833 |
| MOVE-word model generation and native linking | 4 | 3.774 |
| Link-throughput model | 1 | 3.460 |
| Generated FP-conversion harness | 1 | 2.673 |
| ISPY pacing harness | 1 | 2.589 |

A request can reuse incremental objects; these are elapsed command timings,
not counts of fresh translations. Fixture, cache and subprocess scopes overlap
and must not be added to suite time. The
[full warm record](test-harness-warm-generated-profile.json) retains source
identities, cache requests and compiler groups for review. The full code gate
also passes 835 tests after fresh managed-cache builds in 1,765.592 seconds,
partly alongside synthesis; that validation run is not an isolated performance
comparison. Smoke passes 298 tests and all eighteen synthesis profiles pass.

## Shared control, branch and debugger executable bundles

At baseline `e68d61e`, the three fixture classes retain fifteen tests and
1,186 simulator launches. Their migrated setups reuse sixteen final
executables in three mode bundles, plus a separate native debugger model.
The public test bodies and runtime helpers have identical ASTs before and
after migration. Model flags, source ordering, native driver inputs, archive
and runtime-object link ordering are preserved.

Isolated ten-CPU Docker measurements used the same source bytes within each
pass, with two compiler jobs and serial simulator execution:

| Sample | Seconds | Tests / simulator launches | Compiler requests |
|--------|--------:|----------------------------|------------------:|
| Original fixtures, existing objects | 27.471 | 15 / 1,186 | 35 |
| Migrated, empty isolated cache | 73.589 | 15 / 1,186 | 17 |
| Migrated, warm with builds disabled | 7.467 | 15 / 1,186 | 0 |

Warm execution is 20.004 seconds below this baseline, about 3.7 times faster
for the measured group. The baseline reused existing objects; the migrated
cold sample builds everything in a separate empty cache. This comparison
does not establish a cold-time improvement or equivalent whole-suite savings.
Cold compiler requests comprise three bundle-model builds, thirteen native
links and the separate native debugger build. Warm requests reuse the same
three bundle keys, sixteen executable hashes and native-model key/hash.

Every class still requests the shared family. Selecting one class or method
on a cold cache therefore builds executable roles used by the other classes.
Compared with the original direct class setup, this adds seven native links
for control records, four for branch timing and three for debugger exchange.
Selected runtime coverage remains unchanged. Separate warm selections verify
control (5 tests / 197 launches), branch (7 / 467), debug (3 / 522) and one
control method (1 / 96), with compilation forbidden. These validation checks
use private runtime artifact paths while gates run; their timings are not
performance samples. Normal fixture images and traces still share a directory
and require serial execution.

Twelve pure unit tests cover provenance, complete-family validation, cache-only
misses, locking and failure cleanup. A separate tiny real model witness passes
in 13.670 seconds, including two intentional fresh builds, and checks all six
mode-1 driver outputs, warm reuse, corruption rejection and native-header
invalidation. That additional correctness workload is separate from the
production-cache timing above.

The [control bundle evidence](test-harness-control-cache-profile.json) retains
source/toolchain identities, recipes, keys, executable hashes and process
counts. The baseline observer initially counted five Verilator environment
queries as compiler requests; the recipe audit identifies thirty-five actual
build/link requests. The cold observer initially counted one `uname` toolchain
query as a simulator launch; it is reclassified as identity work. These
bookkeeping corrections do not change test results or elapsed times.

Required gates pass: smoke runs 310 tests, the full regression runs 849 tests
in 357.279 seconds, and all eighteen synthesis profiles pass. The full run
includes fresh default-cache bundle/native-debug builds, lint beforehand and
concurrent synthesis; its unittest timing excludes lint and is validation only.
Strict documentation and diff checks pass.

Bundles live under `obj/test-cache/control-bundles/`, within the existing CI
archive. The original ordinary single-executable inventory globs and cache-request
observer omitted these nested families. The diagnostic refresh below adds
explicit bundle events, inventory and manifest upload. No hosted cold/restored
result is claimed for this phase-7 measurement.

## Routing reuse and hosted diagnostic refresh

The boundary routing witness retains its generated HDL and moves the original
2,358-byte native checker unchanged into a tracked header with three topology
drivers. The existing generated-HDL snapshot interface now caches its three
completed executables. Production interface extraction, the loader-width
assertion and the full network-discovery class remain unchanged.

| Sample | Seconds | Tests / simulator launches | Compiler requests |
|--------|--------:|----------------------------|------------------:|
| Original routing witness | 8.317 | 1 / 3 | 3 |
| Migrated, empty isolated cache | 8.969 | 1 / 3 | 3 |
| Migrated, warm with builds forbidden | 0.509 | 1 / 3 | 0 |

Every pass checks ring, ring3 and all, both directions, four data patterns and
four acknowledgement phases: 256 data/valid/ACK checks. Cold and warm reuse
the same keys and executable hashes. Warm execution saves 7.808 seconds in
this isolated ten-CPU Docker sample; the two fresh-build timings do not show a
cold improvement. The [routing evidence](test-harness-routing-cache-profile.json)
retains source, checker/stub preservation, recipe, toolchain and executable
identities. Both shared cache helpers remain unchanged.

Hosted diagnostics now emit separate control-bundle request events with keys,
roles, validated hashes and outcomes, inventory nested bundle manifests and
upload them alongside ordinary manifests. Unit checks preserve ordinary event
schemas and verify failure propagation and hook restoration. The diagnostic
ceiling increases to 45 minutes for the expanded cold workload; routine fast
CI stays at eight minutes. Local gates pass 310 smoke tests, all 852 regression tests (314.919 seconds
alongside synthesis), all eighteen synthesis profiles, actionlint and strict
documentation checks. The full time excludes preceding lint and is validation
only. The refreshed same-head diagnostic comparison below passes both jobs,
with a cache-namespace limitation that still requires routine CI validation.
The earlier [hosted comparison](#identical-hosted-cold-and-restored-checks)
measured a narrower workload; it cannot establish a before/after ratio for
these additional improvements.

## Full warm checkpoint after routing reuse

Isolated normal discovery at `37c492f` passes all 852 tests without skips in
269.519 seconds (4 minutes 29.5 seconds), excluding preceding lint. All 156
observed ordinary-cache requests reuse 121 existing model executables; nine
bundle requests reuse three families containing sixteen executables. Together
these account for 137 completed executable entries. `T425_CACHE_ONLY=1`
forbids production managed misses. Source hashes stay unchanged; no other
local validation container runs alongside this sample.

The [warm routing checkpoint](test-harness-warm-routing-profile.json) records
source/toolchain identities, keys, executable hashes, scopes and timings.
Child Python cache calls and direct `Popen` work remain outside the managed
request observer. Direct legacy compilers can still run. Two small provenance
witnesses intentionally make seventeen fresh compiler/link requests totalling
26.667 seconds; they validate correctness and are separate from production
cache reuse.

The first ISPY topology method takes 105.472 seconds, including the barrier for
all five overlapping pairs. Corpus execution takes 16.588 seconds. Remaining
production compiler-request timings, which can include incremental checks,
identify the following next candidates:

| Context | Requests | Seconds |
|---------|---------:|--------:|
| MOVE-word generated model and native links | 4 | 3.843 |
| Link-throughput model | 1 | 3.620 |
| FP-conversion generated native harness | 1 | 2.722 |
| ISPY pacing generated native harness | 1 | 2.698 |

The earlier 835-test warm checkpoint took 279.918 seconds. This run adds
seventeen tests, including the real bundle witness, and retains the existing
matrices. These are different workload checkpoints and single samples;
the 10.399-second observed difference is not a precise causal speedup.

## Refreshed hosted comparison and cache namespace

[GitHub run 38911464815](https://github.com/philpem/veriputer/actions/runs/38911464815)
passes both diagnostic jobs at head `37c492f`, using comparison base
`757f81e68275fac168293d785682fb5a17008cc8`. Both select the same seventy suites,
305 tests and 53 trace programs. The
[interim hosted evidence](test-harness-hosted-interim-profile.json) retains the
selection digest, job and step timings, requested manifests and profiler
observations.

| Diagnostic sample | Job seconds | Tool-install seconds | Smoke/lint/check step seconds | Selected-test seconds |
|-------------------|------------:|---------------------:|------------------------------:|----------------------:|
| Cold | 1,665 | 18 | 1,634 | 1,625.256 |
| Restored | 511 | 388 | 110 | 100.967 |

The restored job exceeds eight minutes overall because tool installation takes
388 seconds; its smoke/lint/check step takes 110 seconds. The install log
attributes 372 seconds to downloading 29.9 MB of package archives at 80.5 kB/s.
The index download reports about one second and installation finishes about
6.5 seconds after the package-download summary. The underlying cause of the
slow transfer is unverified.

These diagnostic jobs use the separate 45-minute ceiling. Their completion
does not establish an eight-minute routine-job guarantee, and this expanded
workload does not support a speedup ratio against the older hosted samples.

All 103 observed production ordinary-cache requests and nine control-bundle
requests hit in the restored sample, with zero managed build requests. They
cover 99 ordinary keys and three bundles. All 105 uploaded manifests match as
dictionaries and raw bytes: 102 ordinary
entries and three bundles, covering 118 executable SHA values. This includes
three child-driver entries outside the parent observer. Requested
input/toolchain identities also match the recorded cache events. Executable
binaries were not uploaded for independent rehashing.
Seventeen intentional provenance-witness compiler/link requests still run;
child-driver cache calls and direct `Popen` work remain outside the request
observer.

A subsequent normal quick run,
[38916353820](https://github.com/philpem/veriputer/actions/runs/38916353820),
exposes a cache-namespace difference. At the same head, base and selection, its
fast attempt defers a typed cache miss after 0.341 seconds. The diagnostic
workflow had passed `QUICK_ARGS` as a Make command-line assignment. GNU Make
propagates that assignment through `MAKEFLAGS`, which is part of the executable
fingerprint. Routine quick checks run with blank `MAKEFLAGS`, so the successful
diagnostic restoration does not demonstrate that its archive seeds routine
production checks.

The workflow correction supplies `QUICK_ARGS` in the environment before
`make quick-check`, preserving the selected arguments without adding a Make
command-line override to `MAKEFLAGS`. At this interim checkpoint the correction
passes its new regression test and all local gates: 310 smoke tests, 853 full
tests without skips (303.420 seconds), eighteen synthesis profiles, actionlint
and strict documentation checks. An initial concurrent run hit the existing
180-second ISPY watchdog; the complete sequential retry passes without
changing that limit. An interrupted synthesis attempt is superseded by the
successful detached full run. The normal
run's cold job passes in 36 minutes 24 seconds, completing the same 305 tests
and 53 programs; the required `quick` gate passes and a 27,174,254-byte archive
is saved under the normal namespace.

The [normal warm follow-up](https://github.com/philpem/veriputer/actions/runs/38923511180)
at corrected head `b1669e6` restores that normal archive and passes the required
`quick` gate. Its warm job takes 134 seconds (2 minutes 14 seconds), including
22 seconds installing tools, two seconds restoring the archive, ten seconds
for smoke/lint and 89.793 seconds of selected checks. All 306 tests and 53
trace programs pass without skips, deferral or cache misses; the cold tier is
skipped. The same seventy suites now include the new GNU Make regression.
Phase 8 is complete. Diagnostic-to-production archive transfer remains
unverified until a corrected paired comparison is run; the successful normal
follow-up proves routine reuse of the normal cold archive.

## Remaining standalone fixture reuse

The throughput, FP-conversion and pacing fixtures now reuse final executables
through the unchanged cache helper. FP conversion and pacing extract their
exact evaluated native drivers into tracked fixtures outside `tb/`; throughput
keeps its existing native driver and a private executable alias.

| Fixture | Original seconds | Empty-cache seconds | Warm seconds | Tests / simulator runs |
|---------|-----------------:|--------------------:|-------------:|------------------------|
| Throughput | 3.869 | 3.858 | 0.197 | 8 / 8 |
| FP conversion | 3.019 | 3.072 | 0.352 | 8 / 8 |
| Pacing adapter | 2.707 | 3.013 | 0.258 | 1 / 1 |

The separately timed fixture samples sum to 9.595, 9.943 and 0.807 seconds;
each condition retains seventeen tests and simulator runs. Warm samples
forbid managed builds and make zero compiler requests. All three keys and
executable hashes match between cold and warm. These isolated Docker samples
do not establish whole-suite or hosted gains.

The [fixture evidence](test-harness-phase9-fixtures-profile.json) retains
source, recipe, toolchain, manifests and runtime comparisons. The eight
throughput modes and their byte/clock checks remain unchanged. FP conversion
retains all 39,842 vector rows and identical per-test input/output hashes.
Pacing retains delays 0/14/28/56, reset and backpressure checks; its separate
host-transport method remains byte- and AST-identical. The pacing observer
adds a fingerprint lookup and records assertion/status checks without native
output hashes. These limits are retained in the evidence.

## Reusing hosted package downloads

The shared setup action caches completed APT archives independently of
executable models. It preserves the existing Verilator/Yosys package closure
and recommendations, refreshes authenticated indexes and checks each restored
archive against its indexed package/version/architecture and SHA256. Invalid
archives are removed before normal installation. The cache key records runner
image, architecture, implementation and a weekly refresh generation. A cache
miss or a changed candidate version can still require package downloads.

The [package-cache evidence](test-harness-package-cache-profile.json) retains
the local probes and implementation hashes. A real Ubuntu 24.04 download-only
probe accepts a same-size corrupted archive;
the added metadata verifier rejects it, retains valid bytes and rejects a
misleading version filename. The full warm rehearsal on a fresh local Ubuntu
container retains all 173 archive hashes and installed package/tool identities
and reports `Need to get 0 B/68.5 MB of archives`. This minimal local image has
a larger package closure than the hosted runner; its timings do not establish
hosted performance. Batched metadata lookup takes 0.758 seconds for those 173
archives, replacing a preliminary per-package lookup that took 119.748 seconds.

The setup-only diagnostic,
[GitHub run 38932437847](https://github.com/philpem/veriputer/actions/runs/38932437847),
passes both fresh hosted jobs at `6f1ebdb`. Its separate run/attempt namespace
requires the cold job's exact archive key. Source and runner image metadata,
installed package versions, actual tool identities and all 32 archive hashes
match. The restored job removes no archives and reports
`Need to get 0 B/29.9 MB of archives`.

| Hosted setup sample | Index refresh seconds | Archive verification seconds | Installation seconds | Setup total seconds |
|---------------------|----------------------:|-----------------------------:|---------------------:|--------------------:|
| Cold | 5.195 | 0.000 | 10.858 | 16.508 |
| Restored | 6.562 | 0.055 | 7.654 | 14.456 |

Both jobs still fetch 12.4 MB of authenticated index data. These setup timings
exclude whole-suite execution and do not establish a stable saving or a
comparison against the earlier 388-second installation. The
[package-cache evidence](test-harness-package-cache-profile.json) embeds the
raw setup reports, jobs, relevant log lines and identity assertions. The
[verification guide](../verification.md#reusing-hosted-hdl-packages) describes
the dispatch and cache limitations.

The initial normal quick run,
[38932438882](https://github.com/philpem/veriputer/actions/runs/38932438882),
defers a typed miss for the newly cached FP-conversion executable after
40.844 seconds. Its cold tier passes all 338 tests in seventy-four suites and
53 trace programs in 153.991 seconds, without skips, and passes required
`quick`. Its artifacts omit `hdl-tools.json`: the upload lists include only
`results.*` and `selection.json`. A two-line workflow correction adds the
setup report to both normal artifacts. The correction passes all local gates
and the final normal warm run below.

The implementation commit passes 323 smoke tests, all 868 full tests without
skips (270.021 seconds), eighteen synthesis profiles, actionlint and strict
documentation checks. Implementation/hardware hashes stay unchanged during
their respective gates. The artifact-upload correction separately passes 323 smoke tests, all 868
full tests without skips (261.404 seconds), eighteen synthesis profiles
(918.026 seconds), actionlint and strict documentation checks. Routine quick checks retain the
eight-minute ceiling.

The [final normal warm run](https://github.com/philpem/veriputer/actions/runs/38935837255)
at `a4bb7cf` completes the identical 338-test, seventy-four-suite and 53-program
selection in 131.447 seconds, without skips, misses or deferral. Required
`quick` passes and the cold tier is skipped. The warm job takes 173 seconds
overall. Its uploaded `hdl-tools.json` confirms the normal weekly exact archive
hit, all 32 hashes unchanged, and matching tool/package identities against the
setup diagnostic. Provisioning takes 14.107 seconds and downloads zero package
archive bytes; indexes still fetch 12.4 MB. This sample establishes normal
package and executable reuse, not a timing distribution or a speedup against
older phases with different workloads. Phase 9 is complete.

## MOVE-word executable bundle

`scripts/move_build_cache.py` now builds the real- and virtual-timer MOVE
models privately, then links the real-model wake and reset probes before
publishing four final executables. The fixture retains its named runtime
aliases and shared artifact directory. Generated model headers, archives and
runtime objects remain private. The shared cache helpers and production
RTL/testbench bytes are unchanged.

| Sample | Seconds | Methods / simulator launches | Compiler/link requests |
|--------|--------:|-----------------------------:|-----------------------:|
| Original, existing incremental objects | 5.125 | 4 / 67 | 4 |
| Migrated, empty isolated cache | 53.406 | 4 / 67 | 4 |
| Migrated, warm with builds forbidden | 1.531 | 4 / 67 | 0 |

Warm execution saves 3.594 seconds for this measured fixture. The original
sample reuses existing objects, while the migrated cold sample builds both
models from scratch; these conditions do not establish a cold improvement.
Each condition has one isolated local sample, with no whole-suite or hosted
speedup claim.

The [MOVE evidence](test-harness-move-cache-profile.json) retains the exact
17,626-byte generated native source fingerprint, model/link recipes,
source/toolchain identities and manifests. All 67 runtime argument sequences,
return codes, input-binary hashes and stdout/stderr hashes match, as do 211
runtime file hashes. Coverage retains 56 trace/timing launches, seven wake
launches and four reset phases. The four executable hashes and bundle key
match between cold and warm. All four test methods and the runtime helper
remain byte- and AST-identical.

The first relative-cache attempt compiled successfully but produced invalid
relative targets for the runtime aliases. It failed after 52.950 seconds with
twelve test/subtest errors and contributes no passing coverage. Resolving the
cache directory before returning executable paths fixes the defect. The
subsequent complete cold/warm samples pass; a separate lookup verifies four
absolute existing paths from a relative cache request without compiling.
Twelve MOVE unit tests and 38 quick-check tests pass together. Actual profiler
verification records one MOVE bundle hit, all four executable hashes and 67
simulator requests, with zero compiler requests or ordinary-cache events.
That profiler verification runs alongside synthesis and is excluded from the
isolated performance samples. Local gates pass 335 smoke tests, all 884 full
tests without skips (344.584 seconds), eighteen synthesis profiles (895.288
seconds), workflow lint and strict documentation checks. Source/hardware hashes
remain unchanged during their respective gates.

The hosted [initial quick run](https://github.com/philpem/veriputer/actions/runs/38940446652)
at `239397d` defers the new MOVE key after 7.101 seconds, then its cold job
passes 77 tests across six suites and three trace programs in 59.879 seconds.
The [warm follow-up](https://github.com/philpem/veriputer/actions/runs/38940838132)
at the same head and phase base `0608c26` completes the identical saved
selection in 7.738 seconds. Required `quick` passes and the cold tier is
skipped; the warm job takes 56 seconds overall. The typed miss, cold build and
warm hit identify the same MOVE key. Normal artifacts retain results,
selection and package setup reports; remote executable hashes are checked by
the helper but are not independently rehashed from those artifacts.

All three uploaded setup reports confirm the same weekly archive key, tools,
installed packages and 32 unchanged package archives, with zero archive bytes
downloaded. Final provisioning takes 20.752 seconds; indexes still fetch
12.4 MB. This one phase-specific pair uses a smaller selection than phase 9's
338 tests and 53 programs, so it does not establish a whole-branch speedup or
a runtime distribution. Phase 10 is complete.

## Standalone native cache assessment (deferred)

Seven sequential runs of
`TestSimulatorReadProtocol.test_cycle_deadlines_and_buffer_ownership` retain
the unchanged compiler recipe and every native deadline/buffer assertion,
including three 10 ms sleeps. Whole-method times range from 0.494 to 0.560
seconds, with a 0.513-second median. These are isolated local Docker samples.

| Operation | Median seconds | Samples |
|-----------|---------------:|--------:|
| Complete unchanged method | 0.513 | 7 |
| Compilation | 0.480 | 7 |
| Executable run | 0.033 | 7 |
| Fresh compiler dependency discovery | 0.037 | 7 |
| Hashing the 185 discovered files | 0.006 | 7 |
| Hashing selected compiler/link inputs | 0.042 | 7 |

The dependency list contains 2,421,008 bytes across the source, own header and
system headers. Selected tool hashing covers 47,419,795 bytes. A separate
seventeen-query sweep takes 0.018 seconds. These component measurements leave
potential headroom, but do not measure a complete cache lookup. Compiler
subprogram dependencies, specs, search configuration and linker-script inputs
remain outside that candidate fingerprint.

The [assessment evidence](test-harness-native-cache-assessment.json) retains
all samples, identities, commands and discriminators. Adding a `thread` header
to an isolated copy's search directory leaves both repository input hashes,
compiler bytes and every previous dependency hash unchanged. Fresh discovery
selects the new header, and compilation produces a different binary while all
original assertions still pass. Replacing that header with an error makes the
fresh dependency probe fail. A cache that rehashes only its previous list could
hide that changed resolution or failure.

An actual linker trace identifies further inputs, including `libc.so.6` and
`libgcc_s.so.1`, absent from the direct-query set. The evidence compares
canonical paths so aliases of already-hashed files are not counted as new
omissions. Its dependency parser is specific to the observed path corpus; it
does not establish a general native-cache interface.

Phase 11 defers a standalone native cache. The complete safe-cache cost remains
unmeasured, and a new framework for one roughly half-second compile has lower
priority than refreshing larger runtime hotspots. Reconsider it when a bounded
immutable toolchain identity is available, or a larger native workload
justifies the ownership and validation work. No tracked test, build or runtime
behaviour changes in this phase. These samples establish neither hosted gains
nor a long-run timing distribution.

## Refreshed runtime attribution

A focused run at `e549ad2` passes seven tests without skips across the topology,
ISPY2, corpus and backend-selection fixtures. The
[runtime attribution evidence](test-harness-runtime-attribution.json) separates
process observations and nested child phases while retaining the original
runtime arguments and assertions.

| Focused fixture | Tests | Seconds |
|-----------------|------:|--------:|
| ISPY topologies, including boundary routing | 4 | 107.242 |
| ISPY2 discovery | 1 | 10.797 |
| Golden trace corpus | 1 | 15.473 |
| Yosys backend-selection elaboration | 1 | 9.257 |

The longest topology worker is ring3 at 104.261 seconds. Its simulator's last
sample records 97.11 user CPU seconds and 6.88 system CPU seconds. These are
lower bounds from sampled process accounting, consistent with substantial
simulator execution rather than attributing the full interval to host waiting.
The first public topology method still includes shared-worker completion;
method, worker, client and simulator intervals overlap and must not be added.

The 53 corpus children record 9.611 seconds inside model build/lookup, including
106 `verilator -V` calls taking 4.560 seconds. They record no compilation
requests. Other observed intervals include 1.108 seconds in assembly,
1.994 seconds in golden-model execution, 0.286 seconds in native simulators,
0.031 seconds in trace projection and 0.008 seconds in trace comparison.
These nested timings do not form an independent partition of corpus wall time.
The backend-selection test retains two successful elaborations and two expected
rejections; its measured cost is Yosys work, not repeated Verilator builds.

This is one local focused run, rather than a complete regression or hosted
performance sample. Process CPU is sampled every 250 ms and can miss final
intervals. Corpus children use an observation bootstrap, adding overhead;
post-exit artifact hashing is also separate from the original method intervals.
Preserve that distinction when comparing earlier uninstrumented samples.

A matched isolated ring3 experiment compares the existing recipe with
`-CFLAGS '-O3 -std=c++17'` and `-MAKEFLAGS OPT_FAST=-O3`. Actual compilation
commands confirm effective `-O3` for generated model code, runtime, harness
and precompiled headers. Source, parameters, environment and toolchain match;
only compiler arguments differ. The candidate's cold build takes 22.328 seconds.

| Run order | Existing flags (s) | Combined `-O3` (s) |
|-----------|-------------------:|------------------:|
| Existing, then candidate | 98.638 | 105.138 |
| Candidate, then existing | 96.067 | 95.778 |
| Two-sample median | 97.353 | 100.458 |

All four valid runs pass the original three-node map, boot/trace-presence and
server/client status assertions. They use distinct immutable executables and
the existing runtime arguments, clock, deadlines and trace policy. The original
five-worker topology module is measured separately above; these isolated cases
do not establish whole-suite performance. Host-event timing changes cycle and
trace identities, so matching maps do not establish instruction-trace equality.

The candidate provides no repeatable saving, so production flags remain
unchanged. Two samples per executable are not a timing distribution. An initial
runtime attempt is excluded because inherited class setup replaced candidate
selection; its compiled artifact and compilation log remain valid build-cost
and flag evidence. The corrected probes disable that setup and use immutable
paths directly. Their recorded build intervals are warm lookups, separately
qualified from the earlier cold compilation.

## Corpus lookup attribution and in-process assembly

The [phase-13 evidence](test-harness-assembler-profile.json) follows the
remaining corpus lookup cost. The original 53-case corpus passes in 16.574
seconds with nested timing observers. Inclusive lookup takes 10.060 seconds;
toolchain checks account for 7.142 seconds, including 106 `verilator -V` calls
at 4.732 seconds. Digest calls total 1.937 seconds, including file reads.
Path traversal and resolution are smaller observed components. Nested calls
overlap, and observer overhead prevents treating these as a partition of the
previous profile. Both input descriptions around the cache lock remain intact.

Phase 13 takes the smaller assembler change. `tpasm.assemble_file` contains
the existing CLI's file operation, and both CLI and corpus call it. The corpus
avoids 53 assembler interpreter launches while retaining all 53 `run_sim`,
golden-model and RTL runs. API and CLI tests cover binary/listing bytes,
optional listings, stable ordering of labels at equal addresses, output
messages and malformed/missing input failures.

| Matched order | Original corpus (s) | In-process assembly (s) |
|---------------|--------------------:|------------------------:|
| Original, then API | 16.337 | 15.065 |
| API, then original | 16.234 | 15.583 |
| Two-sample median | 16.286 | 15.324 |

Median assembly time alone falls from 1.162 to 0.020 seconds. All four passes
retain identical simulator arguments, 53 assembly messages and 265 captured
binary/listing/trace/memory-file hashes. These samples run alongside the
required synthesis gate, with the same ten-CPU limit for each corpus run;
they are not isolated whole-suite or hosted performance measurements. The
assembler component falls consistently, while total corpus time also includes
unmodified lookup, startup, golden execution and comparison work.

Local gates pass 338 smoke tests and all 887 regression tests without skips
(325.960 seconds for regression, excluding lint). All eighteen synthesis
profiles pass in 850.278 seconds. Synthesis finishes before the normal smoke/
regression gate; source hashes remain unchanged during both. Strict MkDocs and
diff checks pass. The current full gate is a correctness checkpoint, separately
qualified from the focused before/after samples.

Shared cache-helper bytes remain unchanged, preserving existing executable
keys. Removing repeated identity queries or memoising toolchain state would
need an explicit immutable boundary and mutation coverage; the measured
remaining cost alone does not justify weakening input validation.

## Final hosted validation and matched timing closure

The [final validation record](test-harness-final-validation.json) closes the
phase-13 hosted check and reconciles the historical test inventory. Normal
quick [38963848719](https://github.com/philpem/veriputer/actions/runs/38963848719)
passes at `ed76cc1`, with immutable phase base `7269518`: 17 selected tests,
two modules and 53 explicit trace programs in 35.177 seconds, with an 82-second
job. Required quick passes; no misses, skips or deferral occur, and cold is
skipped. All 32 package archives restore and verify; archive downloads are zero
bytes, setup takes 14.093 seconds and indexes still fetch 12.4 MB.

The complete historical 852-test inventory remains in order. Current code
passes that matched scope in 273.584 seconds and all 887 tests in 250.986
seconds, sequentially with the same observer, ten-CPU Docker limit and
cache-only policy. The original suite objects and five-worker ISPY coordinator
are retained. All production managed requests use entries present at run start;
intentional cache-invalidation/compiler witnesses remain in the test workload.
Source hashes match before and after each run.

The 35 added test intervals total 1.054 seconds. The first topology method's
shared-worker wait varies from 125.054 to 102.247 seconds before any added test
runs. Historical matched timing was 269.519 seconds; its topology wait was
105.472 seconds. Current reductions in MOVE/throughput/FP-conversion setup,
pacing and corpus work offset much of the longer matched topology wait.
Detailed per-test and separate fixture deltas are retained in the record and
summarised in the [progression report](test-harness-progression.md#final-hosted-validation-and-timing-reconciliation).

The unprofiled 325.960-second gate cannot be retrospectively decomposed because
it retained no per-test timings. These profiles do not reproduce that duration;
they do not establish a distribution or the historical run's exact cause.
Direct Popen work remains represented in fixture/test wall time, and nested
subprocess/cache intervals are not independent wall-time components.

Review found no blocking issue. Explicit relative cache-directory values in
`verilator_cache.build_model` and `control_build_cache.build_mode` were retained as a
non-blocking API follow-up: warm paths could fail when launched from another
working directory. A pure hash-validating reproducer confirms the edge and
passing absolute defaults. The follow-up required resolving or rejecting relative
paths, adding cold/warm tests across distinct working directories and running all
code gates. Current production callers use absolute defaults. Finalization
changed documentation/evidence only; no runtime or cache-helper changes occurred.
The subsequent [review repair](#review-fixes-and-hosted-action-runtimes) addresses
this edge with separate code gates.

## Next steps and concurrency

Package-archive reuse has passed its hosted setup pair and normal warm quick
validation. Retain the existing package closure and eight-minute routine limit.
The earlier 18-to-388-second installation samples do not establish a setup-time
distribution. A smaller closure remains a separate investigation, beginning
with simulated package plans before changing recommendations.

The [MOVE evidence](test-harness-move-cache-profile.json) also refreshes
the earlier remaining-build inventory against current source hashes: twelve unchanged
direct Verilator sites remain across eleven test files, plus the separate
TVS1/TVS2 builders. It lists every callable and source fingerprint. These are
static sites, not measured fresh compilations or demonstrated savings.

The native protocol cache remains deferred. Refreshed attribution identifies
simulator execution and repeated corpus identity queries as larger measured
costs. The combined compiler-flag probe provides no repeatable saving. The
assembler improvement above avoids changing cache ownership. Further lookup
optimisation needs measured benefit with complete cache validity and
invalidation checks. The two queries per hit guard inputs
before and after locking; retain that mutation check. Attribute the remaining
lookup work before designing an immutable toolchain boundary. Keep the full
corpus and both successful and rejected backend outcomes. The remaining warm
Verilator requests mostly take 0.05–0.06 seconds; additional hashing could cost more. Static site counts
establish no benefit.

ISPY native clients additionally need third-party header provenance and an
explicit policy for the temporary socket embedded in ISPY2's `DEFAULTLINK`.
The FP-observation harness generates native headers from the production driver.
TVS builders retain their own source/parameter/executable manifests; TVS2
already verifies and reuses its executable. Preserve those ownership and
reference-validation contracts before changing build reuse.

Preserve the distinction between isolated performance samples and gates run
alongside synthesis. The first public method now waits for all workers before
cleanup, so its reported duration includes the other topology runs; individual
method durations do not describe per-topology costs.

The pre-bundle [build-site audit](test-harness-remaining-build-audit.json) identifies
nineteen remaining direct Verilator sites across eighteen test files, plus
two TVS runner builders and separate native links. Fifteen test build sites
use tracked inputs; four generate native C++ or mixed HDL/C++ and need a
broader interface than the present HDL-only snapshot. Several paths already
reuse incremental objects, mtimes or manifests. These static site/configuration
counts do not establish compiler work or runtime savings. `T425_CACHE_ONLY`
controls managed calls; direct compiler subprocesses can still run.

Generated-source reuse is implemented for the three named fixtures above.
The shared control-record/branch/debug migration above addresses the first
ranked group. The routing witness now reuses generated-HDL snapshots and
tracked native drivers. The three smaller fixtures now reuse completed
executables, and the MOVE-word bundle is complete. The native protocol cache
is deferred after the assessment above; investigate the measured runtime and
identity-query costs next.

Do not trim numerical matrices from equal arithmetic latency alone: timing
mode also changes surrounding core paths. Introduce general parallel test
workers only after isolating all remaining build directories and run outputs;
the shared helper's locks do not make unrelated legacy fixtures safe to run
concurrently.

## Review fixes and hosted action runtimes

CI #26 ([run 38966424330](https://github.com/philpem/veriputer/actions/runs/38966424330))
completed the whole-branch selection at reviewed head `4297195`: 374 tests,
78 selection entries and 53 trace programs passed in 1487.768 seconds, without
errors, failures or skips. The warm job deferred a validated cache miss; cold
validation and the required `quick` gate completed successfully. The run used
PR merge revision `114ea552449cca5bb08f55f923b1bab986041ba2` against base
`757f81e68275fac168293d785682fb5a17008cc8`. This is a correctness checkpoint,
not a matched timing comparison with narrower phase-specific runs.

The subsequent review repair covers three bounded edge cases. Explicit relative
cache directories now resolve against the caller's working directory in the
general and control APIs. Damaged general-cache entries that are files or
symlinks can be replaced under the lock without following outside targets;
cache-only requests still report a miss without deletion. Arithmetic batch
writers and both native readers share a quoting/framing contract that preserves
literal control characters, quotes, backslashes and Unicode in image paths.
The existing standalone/batch compatibility checks retain their matrices and
fresh-DUT semantics and exercise unusual paths and malformed later records.

CI #26 also reported deprecated action runtimes. Immutable pins now select
Node.js 24 releases of checkout, setup-python, cache, upload-artifact and
download-artifact. The action metadata at each pinned commit supports every
supplied input; cache keys, artifact paths and names, job permissions and
warm/cold routing remain unchanged. The release/runtime sources are GitHub
(n.d., [checkout](https://github.com/actions/checkout/releases/tag/v7.0.1),
[setup-python](https://github.com/actions/setup-python/releases/tag/v7.0.0),
[cache](https://github.com/actions/cache/releases/tag/v6.1.0),
[upload-artifact](https://github.com/actions/upload-artifact/releases/tag/v7.0.2)
and [download-artifact](https://github.com/actions/download-artifact/releases/tag/v8.0.2)).
These updates require a fresh hosted run; CI #26 validates the previous pins.
The [review-fix evidence](test-harness-review-fixes.json) retains the real
relative-cache witness and its producer source, action pins and validation scope.

The repair passes 341 smoke tests, all 891 regression tests without skips and
all eighteen synthesis profiles. The cold-rebuild regression takes 1731.335 s
(1740.980 s including lint); synthesis takes 812.180 s. Inputs remain unchanged
during each gate. A real Verilator model builds cold and reuses warm from an
explicit relative cache, then launches from a third working directory. These
are correctness gates after fingerprint changes, not matched speedup samples.

### Avoiding the upstream artifact extractor warning

Implementation `ce783a5` passes [CI #27](https://github.com/philpem/veriputer/actions/runs/38995228286):
378 selected tests, 78 selection entries and 53 trace programs, with no failures,
errors or skips. Warm/cold selection identity matches, and required quick passes.
The Node20, punycode and `url.parse()` warnings are absent. One DEP0005 warning
remains while download-artifact v8.0.2 extracts the saved selection ZIP.

The follow-up uses the pinned action's supported raw-download input and Python
ZIP extraction for the JSON/report artifacts. Upstream transport and digest
checks remain active. Both the cold continuation and package-cache comparison
require one raw file, extract into their original destinations and remove the
raw archive/directory after success, preserving published report contents.
Missing, extra or corrupt archives fail before validation. Existing saved
selection and package/tool identity checks run after extraction.

The real CI #27 ZIP extracts to the same four files byte for byte, including
when its raw filename has no extension. Eight checks exercise the exact two
workflow snippets with valid, missing, extra and corrupt inputs; successful
extraction removes the private raw directory. This change avoids the deprecated
extractor call without suppressing warnings or changing executable cache keys.

The extractor follow-up passes all eighteen synthesis profiles, 341 smoke tests
and all 891 regression tests without skips. The repeated regression takes
263.000 s (272.513 s including lint) with the existing executable cache. Source
hashes remain unchanged during validation. This warm correctness gate is not
a matched speedup comparison with the earlier cold-rebuild gate.

Implementation `3a4027d` passes [normal CI #29](https://github.com/philpem/veriputer/actions/runs/39020178953):
all 378 selected tests and 53 trace programs warm in 159.957 s, no errors,
failures, skips or cache misses, cold skipped and required quick passed.
[Toolchain CI #28](https://github.com/philpem/veriputer/actions/runs/39020176149)
passes both jobs, including actual raw artifact download and Python extraction.
All 32 archive hashes, installed packages, tool binaries and toolchain identities
match; the exact archive cache hits. The restored artifact retains only
`cold/cold.json` and `restored.json`. Both full run logs have zero warning or
deprecation matches. The review repairs and CI warning cleanup are complete.
