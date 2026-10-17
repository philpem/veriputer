# Test harness improvement progression

The largest measured gains come from reusing completed executables, batching
independently reset cases and overlapping private ISPY process pairs. Coverage
has grown while those costs have fallen. The tables below distinguish complete
local regression checkpoints, focused experiments and hosted selections; their
different workloads do not support a single controlled overall speedup ratio.

The [full investigation](test-harness-performance.md) records implementation
details, failures and qualification limits. Linked JSON records retain source,
toolchain and measurement provenance. Times below are seconds, rounded to
three decimal places unless the Actions API provides whole seconds only.

## Complete local warm checkpoints

These checkpoints run normal unittest discovery and exclude preceding lint.
They pass without skips. The local Docker environment uses Verilator 5.032,
Python 3.13, GCC 14 and a ten-CPU limit; individual records retain exact versions.
No other validation containers run alongside these samples. Early discovery
runs fixtures serially; later checkpoints include five overlapping ISPY pairs.
Compiler witnesses intentionally build small test models in later suites.

| Checkpoint | Tests | Seconds | Cache and workload qualification | Evidence |
|------------|------:|--------:|----------------------------------|----------|
| Arithmetic/FP reuse, `dfe88ad` | 768 | 994.608 | 32 migrated executables warm; 34 static configurations still rebuild | [Warm baseline](test-harness-warm-profile.json) |
| Static HDL reuse and remaining arithmetic batches | 782 | 457.964 | 66 managed executables warm; adds 14 cache tests | [Static cache](test-harness-static-cache-profile.json) |
| Three static C++ fixtures, `8c4056c` | 791 | 441.340 | 73 requests hit 69 executables; adds nine tests | [C++ checkpoint](test-harness-current-warm-profile.json) |
| Broader static reuse and cold routing | 802 | 370.545 | Managed builds forbidden; direct generated/native builders still allowed | [Routing gate record](test-harness-cold-routing-profile.json) |
| ISPY overlap and generated-HDL reuse | 835 | 279.918 | 152 observed managed requests hit 117 keys; includes intentional compiler witness | [Generated checkpoint](test-harness-warm-generated-profile.json) |
| Control bundles and routing reuse, `37c492f` | 852 | 269.519 | 121 ordinary keys plus three bundles; two witnesses make 17 intentional compiler/link requests | [Routing checkpoint](test-harness-warm-routing-profile.json) |

The first row already includes arithmetic/FP reuse; no comparable complete
pre-initiative warm run is recorded. An earlier full gate took 1,375.322
seconds with mixed cold/warm builds, so it is excluded from this warm series.

The changes between checkpoints include additional tests, instrumentation and
scheduling. For example, 457.964 to 441.340 is an observed 16.624-second
difference, whereas the isolated C++ fixture pair below measures a different
scope. The rows must not be used to assign each entire difference to one change.

Later correctness gates use expanded suites and do not isolate each change's
performance effect. Record their results separately from the warm-profile
checkpoints above:

| Later correctness gate | Tests | Regression seconds | Conditions | Evidence |
|------------------------|------:|-------------------:|------------|----------|
| Package/fixture phase 9 | 868 | 261.404 | Complete gate; see phase-specific conditions | [Phase 9](test-harness-performance.md#reusing-hosted-package-downloads) |
| MOVE phase 10 | 884 | 344.584 | Complete gate; includes newer cache-validation tests | [MOVE record](test-harness-move-cache-profile.json) |
| Corpus assembly phase 13 | 887 | 325.960 | Normal discovery after synthesis completed; ordinary model cache warm, no concurrent validation workload | [Assembler record](test-harness-assembler-profile.json) |

The phase-13 gate also passes 338 smoke tests and all eighteen synthesis
profiles. Its full regression time is higher than the earlier 852-test warm
checkpoint. Expanded coverage and different validation workloads prevent
assigning that difference to one change; the matched assembler comparison
below establishes this step's narrower gain.

## Focused measurements through the implementation phases

Each row compares its own stated workload. Baseline, cold and warm describe
the conditions of that row only. A warm cache still executes all selected
runtime assertions.

| Phase/change | Preserved workload | Measured progression | Qualification and evidence |
|--------------|--------------------|----------------------|----------------------------|
| 1: DIV/MUL process batching | 2,856 divide and 1,228 multiply cases | DIV 7.898 → 1.487; MUL 3.401 → 0.650 | Same executable and argument lists; execution only. Processes become 12 and 18 respectively. [Initial record](test-harness-performance.json) |
| 1: FP input deduplication | Same complete input-tuple set and first-occurrence order | 79,192 → 65,160 requests; execution 2.078 → 1.701 | Removes duplicate repository-test vectors; handshake and ignored-input checks remain. [Initial record](test-harness-performance.json) |
| 2: Long-shift/NORM/BITCNT batching | 8,240 independently reset core cases | 23.027 → 3.770 | 8,240 core processes become 14 batches; two separate unit launches remain. Excludes builds and image generation. [Static record](test-harness-static-cache-profile.json) |
| 3: Static C++ fixture reuse | Five methods, 44 simulator cases, three executables | Cold 52.535 → warm 0.628 | Synthesis ran alongside both samples. [C++ record](test-harness-cpp-cache-profile.json) |
| 4: Further static C++ reuse | 26 methods, 34 launches, 20 configurations | Cold 76.407 → warm 4.783 | Isolated pair; 20 builds become 20 hits. Extra observer fingerprinting is included. [Routing record](test-harness-cold-routing-profile.json) |
| 5: ISPY overlap | Three methods, all five topology cases | Original 164.045 / 165.467; overlap probes 103.324 / 110.390; production loader 111.850 | Ten-CPU limit; peak private pairs rise from three to five. [Retained comparison](test-harness-ispy-trace-investigation.json) |
| 6: Generated-HDL reuse | Seven tests, 64 simulator launches | Original 44.777; cold 60.152; warm 2.079 | Original already reused ordinary FPU model; cold builds all five models. No cold improvement claimed. [Generated record](test-harness-generated-cache-profile.json) |
| 7: Control/branch/debug bundles | 15 tests, 1,186 launches | Existing objects 27.471; cold 73.589; warm 7.467 | Three bundles contain 16 executables; separate debugger model remains. Original and cold conditions differ. [Control record](test-harness-control-cache-profile.json) |
| 8: Boundary routing reuse | One method, three launches, 256 data/valid/ACK checks | Original 8.317; cold 8.969; warm 0.509 | Preserves ring/ring3/all, both directions, patterns and acknowledgement phases. [Routing witness](test-harness-routing-cache-profile.json) |
| 9: Throughput/FP-conversion/pacing reuse | 17 tests and 17 simulator launches | Summed original fixtures 9.595; cold 9.943; warm 0.807 | Sum of separately timed fixtures; FP conversion retains 39,842 vector rows. [Fixture record](test-harness-phase9-fixtures-profile.json) |
| 10: MOVE executable bundle | Four methods, 67 simulator launches | Existing objects 5.125; cold 53.406; warm 1.531 | Four final executables; preserves 56 trace/timing, seven wake and four reset launches. [MOVE record](test-harness-move-cache-profile.json) |
| 13: In-process corpus assembly | All 53 programs; unchanged simulator arguments and 265 artifacts | Assembly median 1.162 → 0.020; corpus median 16.286 → 15.324 | Two samples each in reversed order during synthesis; corpus variation remains. [Assembler record](test-harness-assembler-profile.json) |

Executable reuse validates inputs and executable hashes. Source changes,
generated include lookup and core overrides remain invalidation inputs. Cold
measurements can include more actual compilation than an original incremental
baseline, so the focused rows establish warm benefits without promising faster
cold builds.

ISPY overlap preserves topology maps, boot checks, read deadlines, trace
presence and successful process exits. Retained full-field comparisons identify
timer, scheduler-write and socket-closure variation, including variation
between original runs. These integration results do not establish cross-run
instruction-trace equality. The historical three-record difference cannot be
reconstructed because its original raw traces were lost.

## Hosted execution and CI routing

Hosted measurements use Ubuntu 24.04 runners with Verilator 5.020. Selected
tests and tools differ from the local full-regression checkpoints. Each pair
below retains its own selection identity; different rows cannot establish a
before/after speedup ratio. Selected-runner time excludes provisioning and
other job steps. Job wall time includes those costs and is not billed minutes.

| Phase/sample | Matching selection | Cold selected runner | Warm selected runner | Job completing coverage, cold / warm | Evidence |
|--------------|--------------------|---------------------:|---------------------:|-------------------------------------:|----------|
| 3: Paired diagnostic, `8c4056c` | 38 suites, 121 tests, 53 trace programs | 1,737.807 | 113.566 | 1,776 / 149 | [Run 38838874946 record](test-harness-hosted-profile.json) |
| 4: Routine cold continuation, `631ad5b` | 58 suites, 237 tests, 53 programs | 1,501.238 | 80.176 | 1,557 / 118 | [Runs 38874049423 / 38877428824](test-harness-cold-ci-profile.json) |
| 8: Expanded paired diagnostic, `37c492f` | 70 suites, 305 tests, 53 programs | 1,625.256 | 100.967 | 1,665 / 511 | [Run 38911464815 record](test-harness-hosted-interim-profile.json) |
| 9: Routine package/fixture reuse | 74 suites, 338 tests, 53 programs; same selection at `6f1ebdb` / upload-fix `a4bb7cf` | 153.991 | 131.447 | Warm job 173; cold timing above covers selected runner only | [Package phase and run links](test-harness-performance.md#reusing-hosted-package-downloads) |
| 10: Phase-specific MOVE selection, `239397d` | Six suites, 77 tests, three programs | 59.879 | 7.738 | Warm job 56; cold timing above covers selected runner only | [Runs 38940446652 / 38940838132](test-harness-move-cache-profile.json) |

Phase 4 adds explicit deferral: a managed miss leaves coverage incomplete,
then the 45-minute cold tier runs the saved selection. The required `quick`
check passes only after completed coverage; semantic failures do not become
cold retries. The fast tier keeps its eight-minute ceiling. Diagnostic jobs
have a separate 45-minute ceiling and do not prove production compliance.

The phase-8 restored job spends 388 seconds installing tools, including a
logged 372-second package download. Its selected runner still takes 100.967
seconds. That diagnostic also exposes `QUICK_ARGS` leaking through GNU Make's
`MAKEFLAGS`, producing a different executable-cache namespace from routine
CI. The invocation is corrected; a subsequent normal cold archive is reused
by the 306-test normal warm follow-up in 89.793 selected-runner seconds and
134 job seconds. The original diagnostic does not prove that its archive
seeds routine CI. See the [namespace account](test-harness-performance.md#refreshed-hosted-comparison-and-cache-namespace).

## Hosted package archives

Phase 9 caches completed APT downloads separately from executables. Every job
still refreshes authenticated indexes, validates restored package/version/
architecture hashes and runs normal installation with recommendations.
Missing, obsolete or corrupted packages may require downloads.

| Setup-only pair at `6f1ebdb` | Index refresh | Archive verification | Installation | Total setup |
|----------------------------|--------------:|---------------------:|-------------:|------------:|
| Cold | 5.195 | 0.000 | 10.858 | 16.508 |
| Restored | 6.562 | 0.055 | 7.654 | 14.456 |

[Run 38932437847](test-harness-package-cache-profile.json) verifies matching
tools, installed packages and all 32 archive hashes. Restored installation
downloads zero package-archive bytes; indexes still fetch 12.4 MB. The earlier
388-second installation was an observed slow transfer, not the cold half of
this pair. These samples establish reuse, not a repeatable 388-to-14-second
saving. A real local corruption probe showed why APT alone was insufficient:
it accepted a same-size corrupted archive, which the added verifier rejects.

## Assessed changes that remain unimplemented

Phase 11 measures the standalone native protocol method at a seven-sample
median of 0.513 seconds, including 0.480 seconds compiling and 0.033 seconds
executing. Dependency discovery and partial toolchain hashing leave some
headroom, but a complete safe lookup remains unmeasured. A newly shadowing
header changes dependency resolution while all previously hashed inputs stay
unchanged. The standalone cache is deferred until its bounded identity and
maintenance cost are justified. [Native-cache assessment](test-harness-native-cache-assessment.json).

Phase 12 refreshes attribution with seven passing tests in 142.792 seconds.
The topology suite takes 107.242 seconds, ISPY2 10.797, the full 53-program
corpus 15.473 and four backend elaborations 9.257. Corpus model lookups total
9.611 seconds, including 106 `verilator -V` calls taking 4.560 seconds;
native corpus simulation totals 0.286 seconds. Nested intervals overlap and
observer/bootstrap overhead limits comparisons with earlier samples.

An isolated ring3 compiler experiment retains all original integration
assertions. Existing flags take 98.638 and 96.067 seconds; combined `-O3`
flags take 105.138 and 95.778 seconds in reversed run orders. All four pass,
but no repeatable saving appears, so production flags remain unchanged.
Two samples per executable are not a timing distribution. Phase 12 identifies
repeated corpus identity-query work as a remaining cost. Phase 13 profiles it
further and retains both identity checks around the cache lock; cross-call
memoisation and shared-helper changes remain deferred. The smaller assembler
change above removes interpreter launches without rotating model keys or
changing golden/RTL execution. [Attribution and compiler evidence](test-harness-runtime-attribution.json).


## Final hosted validation and timing reconciliation

Normal hosted quick at `ed76cc1` passes
[run 38963848719](https://github.com/philpem/veriputer/actions/runs/38963848719):
17 selected tests across the two changed modules and all 53 explicit trace
programs, in 35.177 seconds. The job takes 82 seconds, the required quick gate
passes and cold continuation is skipped. There are no test skips, misses or
deferral. The selection preserves both the corpus module and the explicit
program group. This narrower selection does not establish a speedup against
earlier broader hosted runs.

Package setup restores and verifies all 32 archives, downloads zero archive
bytes and takes 14.093 seconds. Authenticated indexes still fetch 12.4 MB.
The [final validation evidence](test-harness-final-validation.json) retains
selection identity, job status, setup metadata and artifact hashes.

All historical 852 test IDs remain in the same relative discovery order.
The added 35 are twelve MOVE-cache, seven quick-selection, thirteen setup and
three assembler tests. Sequential profiles at the same current revision use
the historical observer boundary, identical Docker limits and existing
managed executables. Filtering the first scope preserves the original cases,
suite wrappers and shared five-worker ISPY coordinator.

| Sample | Test scope | Seconds |
|--------|------------|--------:|
| Historical warm profile, `37c492f` | Original 852 | 269.519 |
| Current code, matched scope, `ed76cc1` | Same 852 IDs/order | 273.584 |
| Current code, complete scope, `ed76cc1` | All 887 | 250.986 |

The 35 added tests' serial intervals total 1.054 seconds in the complete run.
The first topology method, which includes shared-worker completion, takes
125.054 seconds in the matched run and 102.247 seconds in the complete run.
Both execute that method before any added case. This variation is in existing
work, and the method duration is not an isolated line-topology measurement.

Against the historical matched scope, the topology wait rises by 19.582
seconds. MOVE, throughput and FP-conversion setup fall by 3.519, 3.463 and
2.576 seconds; pacing and corpus test intervals fall by 2.549 and 1.287 seconds.
These named observations explain why the net matched wall difference is much
smaller, but nested fixture, cache and subprocess timings must remain separate.

The earlier unprofiled 887-test gate remains recorded at 325.960 seconds. It has
no per-test timestamps, so its 56.441-second difference from the historical
profile cannot be assigned retrospectively to a subsystem. The new profiles
do not reproduce that duration, and the measured added cohort does not support
attributing it to test growth. One sequential pair is not a timing distribution;
current implementations are used in both scopes, rather than replaying old
source. No production optimisation was added during this finalization.

Independent review found no blocking issue. At review preparation, a pure reproducer confirmed
that explicit relative cache directories in the general/control APIs can return
paths that fail from a private runtime directory. Production default paths are
absolute and passed the same probe. This API edge was retained as a separate
gated follow-up during review preparation; the subsequent repair is linked below.


CI #26 subsequently passed the whole-branch PR selection: 374 tests across
78 selection entries and 53 trace programs, with completed cold continuation
and required quick. The review fixes and Node.js action-runtime update are
[recorded separately](test-harness-performance.md#review-fixes-and-hosted-action-runtimes);
they do not establish a new performance comparison.

The review repairs pass local gates with 341 smoke tests, all 891 regression
tests without skips and eighteen synthesis profiles. Final hosted quick
[CI #29](https://github.com/philpem/veriputer/actions/runs/39020178953) passes
378 tests warm in 159.957 s; the separate package-cache diagnostic also passes.
Both full logs have no warning/deprecation matches. These are correctness and
CI-runtime checkpoints, not a new matched speedup comparison.
