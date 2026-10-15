# Test harness performance

The October 2026 harness changes reduce repeated compilation, simulator
launches and duplicate FP vectors while retaining the architectural checks.
The [measurement record](test-harness-performance.json) contains the sampled
timings, tool versions, case counts and retrieved Actions job timestamps.
Its baseline revision is `757f81e68275fac168293d785682fb5a17008cc8`.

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

## Remaining measurements

After the branch first runs in Actions, compare the same selected workload
with an empty cache and a restored cache. Record the revision, runner image,
toolchain, selected suites, setup/build/execution split, cache restore/save
time and job conclusion. Retain the eight-minute limit as an unverified bound
for broad cold workloads until that comparison passes. A cache hit never skips
selected test execution.

Do not trim numerical matrices from equal arithmetic latency alone: timing
mode also changes surrounding core paths. Introduce parallel test workers
only after isolating all remaining build directories and run outputs; the
shared helper's locks do not make unrelated legacy fixtures concurrency-safe.
