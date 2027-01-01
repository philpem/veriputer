# Findings and decisions

This page summarises investigations that changed the design or its development
process. Detailed session logs and measurement inventories remain in Git
history. Results apply to the tested source and configuration; later changes
need their own qualification.

## October 2026 RTL review repair scope

Review findings are assessed against supported use and implementation cost.
DMA loading an inactive code buffer, followed by completion and transfer of
control, remains the normal loading pattern. Concurrent DMA modification of
the currently executing instruction word has no established silicon guarantee.
The proposed current-word snoop was not adopted: it would add address
comparisons and routing for this rare use, and extend the supported coherence
contract. CPU-store coherence and the existing speculative-word invalidation
remain intact. This disposition is recorded in
[issue 42](https://github.com/philpem/veriputer/issues/42).

Speculative external reads have a different integration cost: an unused read
can affect a peripheral or occupy the memory sequencer indefinitely. Speculation
is therefore confined to internal user RAM, while demand fetch still reaches
external code. Hardware EventReq synchronisation uses two sampling registers
and one startup qualifier in each production wrapper; the reusable core interface stays synchronous. Invalid
serial-divider geometry is rejected at elaboration without runtime circuitry.

External DMA still retires its owned pass before the CPU leaves the transport
pump. Its response latency is part of the service-time contract; independent
CPU dispatch would need a larger concurrency change. Acceptance-predicate and
retirement-metadata consolidation preserves the existing execution edges.

## Second core architecture review

The second review retains the existing FSM, public interfaces and cycle
boundaries. Control-event names expose acceptance, completion and late fetch
adoption; shared completion selection and simulation-only temporal checks
make ownership explicit. Named writeback sources retain all 338 previous
values in 27 domains. An exact inverse reconstruction verified the naming
substitution before subsequent control factoring.

Compile-time copy, transport and timer-walk policies now have separate internal
names, while the public virtual-time selection remains unchanged. Existing
real/virtual copy and scheduler regressions retain their original oracles.
No new pipeline, control store or independent DMA dispatch is introduced.

Investigation of issue 39 established that its original program carried live FP
values across a blocking output, outside the documented rescheduling contract.
The golden model's idle-owner save was corrected and a spill/reload witness
added; the RTL auxiliary-bank guards already implement the required distinction.
See the [reading correction](reference-errata.md#fp-context-after-a-blocking-output).

## Validating the instruction set

The strongest compatibility evidence comes from running transputer programs on
the RTL and comparing their results with captures from real transputer silicon.
The Python model provides a fast development oracle; independent silicon data
checks interpretations that the model and RTL might otherwise get wrong together.

### From reference descriptions to executable checks

Instruction semantics were derived from the primary manuals and the published
T414 high-level microcode transcription. The Python model made that reading
executable. Small assembly and compiler-generated programs then ran on both the
model and Verilator RTL, comparing each committed instruction's PC, opcode,
A/B/C registers, workspace pointer and recorded writes. Directed fixtures checked
properties that an instruction trace cannot fully describe: scheduler queues,
preemption, timer deadlines, interrupted transfers, reset and byte ownership.

### TVS: comparison with silicon

Michael Brüstle's external TVS suites supply boot programs and reference outputs
captured from transputers. The RTL executes those programs through its link
interface. The host runner compares the returned bytes with the reference files;
the reference answers are not supplied to the simulated processor.

TVS1 streams input packets through arithmetic and related instruction tests.
Integer responses generally include A/B/C and Error state. Reviewed FP packet
schemas additionally identify raw single/double stack values, FP error state,
conversion results and memory effects. Packet layouts follow the test programs'
receive/transmit operations. Comparing raw bytes catches bit-pattern differences
that a numerical tolerance could hide.

TVS2 runs an ordered sequence of programs and compares complete 512-byte memory
snapshots. Zero and FF prefills expose writes, retained state and discarded
register values. One persistent processor session preserves the predecessor
context needed by START and reset tests. The runner reproduces the published
loader's Reset/Analyse sequence rather than independently initialising each case.

The PR33 FPU-integration acceptance, recorded against a source snapshot based on
`629d9f4`, completed all five profiles below. The qualified tree was subsequently
integrated; these are historical results for those inputs, not a new replay
performed during this documentation change.

| Silicon reference and RTL profile | Complete comparisons |
| --- | --- |
| TVS1 T425A, stock algorithms | 54 cases; 3,179,360 input packets |
| TVS1 T425A, accelerated algorithms | 54 cases; 3,179,360 input packets |
| TVS1 T805G, FPU enabled | 481 cases, including 432 FP cases and 1,819,648 FP packets |
| TVS2 T425C integer profile | 690 snapshots, all 512 bytes per snapshot |
| TVS2 T805G identity with FPU enabled | 690 snapshots; TVS2 itself exercises integer/memory behaviour |

A case count is a count of suite programs or variants, not a count of distinct
opcodes. The T425 TVS1 profile enables the optional T800 instruction group used
by the reference programs. Reference identity and feature selection are recorded
separately; a T805G identity alone does not enable or validate an FPU.

### Checking the comparison itself

Passing requires complete input consumption, the expected output length and
byte-for-byte equality without masks. Missing output, unexpected extra output,
transport failure and incomplete execution fail acceptance. Sampled surveys and
filtered cases are labelled separately from complete suite runs. Source,
executable, configuration and corpus identities bind results to the actual run;
a cached executable must match its build inputs. The combined acceptance also
passed 1,013 regression tests without skips and nineteen synthesis profiles.

These checks found real implementation errors: TVS2 distinguished MOVE register
tails, store results, an XWORD compatibility policy and bootstrap/reset context.
The corrections gained focused regressions, so later changes need not rely only
on rerunning a large external suite. See [Source errata](reference-errata.md)
for the source readings and discriminating cases.

ISPY supplied complementary integration evidence: real diagnostic software
booted and discovered exact node/link maps across five network topologies.
That exercised links and scheduling through software-visible interfaces.

Together these are strong, independently grounded conformance tests for the
covered instruction and lifecycle behaviour. They are not an exhaustive formal
proof of every program, undefined input, asynchronous interaction or silicon
revision. Instruction timing, electrical interfaces and FPGA board operation
have separate acceptance requirements. Known gaps are tracked on GitHub.
The [verification guide](verification/silicon.md#external-tvs1-silicon-references)
provides replay commands, coverage rules and configuration details.

## December 2026 area and performance triage

Matched Virtex-6 and Cyclone V screens were used to decide four recommendations
from an area/performance review. MOVE2D state gating was rejected during source
analysis because scheduler restoration may resume a saved transfer even when
new T800 opcodes are disabled. Two enabled-FPU changes were then parked after
their Virtex-6 improvements came with lower Cyclone V Fmax: direct remainder
operands reduced the 85 °C point from 30.70 to 29.65 MHz, and recurrence width
pruning reduced it to 28.91 MHz. Area savings do not justify a clock regression
on a supported target.

Aligned internal-RAM MOVE is accelerated only when
`ACCURATE_INSTRUCTION_TIMING=0`. That profile bypasses six reference-timing
padding clocks and changes the basic count from `2*w+8` to `2*w+2`. Accurate
mode retains the T425 count, including interrupted and resumed copies. The
accepted change preserved or improved routed Fmax on both screened devices and
reduced Cyclone V ALM use. The complete configurations and results are in the
[December 2026 optimisation triage](verification/fpga-experiments.md#december-2026-optimisation-triage).

## Parallel BITREV

A serial bit-reversal prototype tested whether sharing work over several
cycles would reduce FPGA area. Isolated and integrated synthesis comparisons
found that the additional state and selection logic did not establish a useful
whole-core saving. The prototype was not adopted; production retains parallel
reversal. Reconsider it if a shared datapath or another target produces a
worthwhile integrated result, with matched timing and functional checks.

## Reset and silicon compatibility

TVS2 memory snapshots exposed differences in discarded register values,
scalar MOVE pointer tails, XWORD's undefined-input policy and bootstrap state.
Corrections were checked with focused fixtures and ordered silicon-reference
replays. Historical production runs matched all 690 512-byte snapshots for
each T425C and T805G integer reference profile, without masking bytes.
These comparisons do not establish complete T805 compatibility.

The START investigation found that the published host loader requests subsystem
Reset before an ordinary load, or Analyse with `-a`. Sequential retained
context and completion of the final Poke write are therefore part of the
replay contract. Reset captures live instruction/workspace context once on
release; START preserves caller context before installing bootstrap state.
The inspected loader was `tboldr` 1.1.0.0, built 26 September 2022. The exact
executable/backend used for the original silicon captures was unavailable,
so its identity remains qualified.

The adopted register policies, primary sources and discriminating tests are in
[Source errata](reference-errata.md#tvs2-register-and-bootstrap-observations).
Remaining TESTSTS J0 and START flag qualification is tracked in
[issue #40](https://github.com/philpem/veriputer/issues/40).

## Device identity

Source inspection, targeted LDDEVID snapshots, ISPY discovery and serial boot
checks supported independently configurable device identity. Identity changes
the reported value; it does not select a stepping, instruction set or FPU.
Recovered-ROM comparisons helped locate differences but could not establish
whole-device equivalence. Defaults were retained pending intended-loader and
capability-selection qualification. The
[device identity guide](design/device-identity.md) describes allocations,
compatibility limits and the recommended policy.

## Test harness

Profiling showed substantial repeated compilation and simulator startup costs.
Completed executable reuse, batching independently reset arithmetic cases,
immutable generated-source snapshots and bounded overlap of private ISPY pairs
were adopted after checks that preserved assertions and input identity.
Hosted quick/cold routing made cache misses explicit while retaining required
coverage. Restore success alone was insufficient: measurements checked actual
executable reuse.

Changing workloads, cache state and observer overhead prevented a single
controlled whole-project speedup claim. A combined compiler optimisation
experiment did not establish repeatable benefit, so existing flags stayed.
A separate native-checker cache was deferred because safe dependency identity
and complete-method benefit were not established. Current cache operation and
CI policy are described in [Verification](verification/running.md#reusing-regression-executables)
and [Maintenance](maintenance.md).

The ISPY discovery test's fixed 180-second whole-run deadline could expire under
CPU contention while the simulator was still advancing. Both the untouched
starting revision and modified FPU source completed the exact three-node ring
map in isolated runs, at about 171 and 170 seconds respectively; the starting
revision also timed out under concurrent load. The test now uses 180 seconds
without an advancing simulator-cycle heartbeat to detect a host stall. The
existing 200-million-cycle execution bound catches clocking RTL loops. Exact
discovery maps, concurrent topology coverage and simulated-time read deadlines
are retained. See [link verification](verification/links.md) for the heartbeat
and independent transport watchdog.

## Observation

CPU fixtures migrated from direct state preload to ROM or parallel-link boot,
with setup performed by instructions. Functional retirement was then separated
from trace observation so production hardware could disable instrumentation.
Paired execution and synthesis checks qualified that separation; the
[boot and observation architecture](architecture.md) describes its contract.

A historical low-priority OUT followed by Event activation with live FP state
exposed an unresolved fatal-error boundary. The recorded schedule, full assembly
reproducer and acceptance criteria now live in
[issue #39](https://github.com/philpem/veriputer/issues/39). It has not been
replayed against current main during this documentation cleanup.

## FPGA implementation

Matched synthesis and implementation checks led to portable internal-RAM
inference, selected datapath/response-selection changes and a fixed core-window
decoder. Optional FPU arithmetic and conversion helpers were integrated after
fresh combined regression, synthesis and complete external TVS acceptance.
Unit savings were kept separate from integrated measurements.

Other selector, prefetch and bank-tap experiments produced mixed area, packing
or clock results and were parked. PRs #23, #28 and #34 closed without merging.
Virtex-6 was the performance target; Cyclone V guarded portability. Fixed
constraints and individual fits do not establish maximum achievable frequency,
repeatability or board closure. The incremental campaign ended with production
settings retained; larger redesigns require separate evidence and scope.

### Native CALL target prefetch

An internal CALL can overlap its final frame write with a target read on
the second RAM port in native mode. Accepted decode checks that the
target is in internal RAM and distinct from the final store word. The
final write cycle selects the read address, and the existing memory
interlocks decide whether the read can issue. The alias case fetches the
target after the final write. The first trial checked the alias during
the final write and reduced routed clocks on both devices. Capturing
eligibility at decode shortened that path. The address mux feeding the
shared read-data path now selects its input before the request strobe.
Both Cyclone V seeds and the Virtex-6 fit improved
with both changes. See the
[matched implementation and workload results](verification/fpga-experiments.md#native-call-target-prefetch).

### Native T425 store successor adoption

A native direct `STL` uses its local word address for the successor
prefetch alias check when the hardware FPU is disabled. The shared
prefetch invalidation check still covers every store source. Accurate
T425 and native T805 route more slowly when they also use the local
comparison. Keeping their shared check reproduces the original fitted
paths. The
[matched fits](verification/fpga-experiments.md#native-t425-store-successor-adoption)
record the native T425 clock gain and Virtex-6 packing trade-off.

### FPU converter packing and range checks

Simplify the existing converter stages without changing their cycle budget.
The packer works out the exponent carry alongside fraction rounding, and
integer range errors use the encoded input magnitude and rounding boundary.
Memory-fed integer loads enter through a dedicated converter input, so the
IEEE unpack and bypass paths do not also depend on RAM readback.
The [matched implementation results](verification/fpu.md#converter-packing-and-range-check-timing)
show higher Fmax and lower LUT and ALM use on both FPGA targets in native
mode. Keep the established remainder and recurrence implementations.

### T805 divider, converter and pack timing

The restoring divider derives both the quotient digit and the candidate
remainder from one subtraction. The arithmetic packer evaluates whether
the right shift discards a set bit in parallel with the shift. The
dedicated integer-load input also lets floating-point preparation select
its visible or hidden extended source independently of the integer-load
decode. The existing dispatch, iteration, pack and completion edges
preserve the measured cycle and result contract. The
[matched accurate T805 fits](verification/fpga-experiments.md#t805-divider-converter-and-pack-timing)
record the clock and resource effects on both FPGA families.

### T805 recurrence storage widths

The width retry applies to the combined T805 divider, converter and pack
source. It bounds the storage for quotient generation and square root
while preserving the existing iteration and completion schedule. The
accurate-mode comparison with `75839ec` matched 8,226 trace events from
192 programs and all 202 timing records across DSP and logic tile builds.
The [architecture](architecture/fpu.md#division-and-square-root-storage)
describes the width bounds and four-state simulation behaviour.

The [matched final fits](verification/fpga-experiments.md#t805-recurrence-storage-widths)
show lower logic use and higher clock frequencies at every measured
Cyclone V corner against main. Both Virtex-6 profiles meet 20 ns. The
native profile uses fewer occupied slices and the accurate profile
uses 98 more. The width change also recovers a native Cyclone V clock
loss in the intermediate divider, converter and pack trial.

### T805 remainder completion and leading-bit selection

Remainder operations that need a fallback divide spend the saved setup
clock at quotient completion. That edge isolates integral rounding from
the main packing datapath. Separate completion states cover packed
results and the signed-zero Pack exit. The arithmetic and converter
encode four-bit groups in parallel and preserve their respective
four-state searches in simulation.

Trial the three changes together. Each standalone fit shortens its
targeted path and lowers accurate T805 Cyclone V Fmax in seed 1. The
[combined fits](verification/fpga-experiments.md#t805-remainder-completion-and-leading-bit-selection)
improve the clock in both modes. They also record the Virtex-6 packing cost.

### FPU multiplier resource choice

The FPU timing investigation retains one multiplier resource switch:
`FPU_USE_DSP=1` infers registered multipliers and is the default;
`FPU_USE_DSP=0` uses explicit logic tiles with the same sequencing and latency.
This keeps the implementation portable across Xilinx and Altera devices while
allowing integration without DSP resources. Tile width, accumulation order and
converter staging remain internal implementation details.

The experimental three-way selector and its bit-serial multiplier were removed.
The serial implementation exceeded the measured multiplication cycle budgets;
its removal does not establish that it caused the original clock bottleneck.
That bottleneck ran through conversion and result selection. The uncommitted
experimental selector has no compatibility alias. See the
[FPU verification record](verification/fpu.md) for source-specific timing,
resource measurements and remaining qualification limits.

## Accurate-timing prefetch routing

Keep the decision to inhibit speculative fetch with the timing decode,
separate from the calculation of an instruction's cycle budget. This removes
the `prod` arithmetic dependency and gives subsequent fetch work a direct
routing input. The decision preserves cycle and retirement behaviour. The
[matched implementation results](verification/fpga-experiments.md#accurate-timing-prefetch-routing)
show a seed-dependent Cyclone V T425 clock effect and higher accurate T805
clocks on both FPGA targets. The T805 Virtex-6 fit uses more slices.

## Scheduler restore and MOVE2D row eligibility

The scheduler accesses fixed slots in the core register bank. A dedicated
restore grant uses reset, memory sequencer occupancy and the two restore
states. The instruction step gate still controls state advancement. The
earlier shared restore grant allowed link-command completion to feed the bank
address and instruction fetch selector on a Cyclone V critical path. The
dedicated grant removes that dependency because restore cannot enter with
an armed write or outstanding link command. Save retains its existing ownership
rules. MOVE2D records word eligibility when the row cursor is installed and
reconstructs it from the saved cursor after preemption. Both changes retain
the existing transfer states and reference timing.

Focused comparisons against `75839ec` matched 1,728 scheduler matrix records
across native and accurate modes, including commit and successor cycles.
Twenty interrupted timer cases, 24 saved MOVE cases and 36 saved MOVE2D
cases also matched their baseline checkpoints. The saved MOVE2D cases
execute with T800 opcode decode disabled. Separate tests exercise MOVE2D
timing and writes across both global timing and algorithm settings, link
command stalls, and timer, Event and link wakes.

Quartus II 13.0sp1 fits on 5CGXFC7C7F23C8 show a higher native T425 clock
with the combined change at source tree
`5628e083535037c85f57e3927897ffc292deb42a`. The matched profile uses 4 KiB
of internal RAM, external ticks, test operations enabled, stock arithmetic
selectors, and T800 opcode decode, the FPU and observation disabled. At
the slow 85 °C and 0 °C corners, seed 1 improved from 44.95/45.30 MHz to
47.20/47.74 MHz with 43 additional adaptive logic modules (ALMs). Seed 2
improved from 43.29/44.21 MHz to 45.29/46.34 MHz with 66 additional ALMs.
Both candidate fits miss the 20 ns setup constraint. These measurements
cover the native configuration and its internal clock.

## Release qualification

An earlier complete T425/ISPY qualification at `d8e3870` also passed locally
and in a [hosted pilot](https://github.com/philpem/veriputer/actions/runs/38403317655).
The hosted run checked that the replay process worked outside the development
machine. Its runtime supported keeping full external replay as an explicit
release gate. Later source changes require their own acceptance.
