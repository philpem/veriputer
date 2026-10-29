# Reset, debug and observation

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

Control fixtures use ROM or link boot with executed software setup. Scheduler
image construction lives in `tb/scheduler_image.h` and model-specific entry
checks in `tb/scheduler_boot.h`; `tests/test_scheduler_boot_image.py` compares
the C++ and Python bootstrap bytes at transfer boundaries.

The fixtures preserve literal queue, alias, saved-context, write-order and
accepted-decode assertions. Timer oracles derive expectations from offered
external pulses, including bootstrap time. Tests that withhold ticks until a
waiter is armed state that stimulus policy explicitly. Debugger cases use
software stores and RUNP; delayed responses use native memory handshakes.

Warm Analyse/count-load cases expose retained state before software clears it.
Explicit module fault stimuli still cover otherwise inaccessible reset and
stall collisions after real setup. These are not architectural-state preload.
The [maintenance contracts](../maintenance/harnesses.md#maintaining-booted-control-fixtures)
explain the invariants to preserve when changing a fixture. The historical
migration sequence and intermediate test counts remain in Git history.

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
A separate [baseline Event/OUT boundary issue](https://github.com/philpem/veriputer/issues/39)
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
The phase-eight baseline used source commit `1a9c167`. Generic synthesis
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

Memory geometries are unchanged. Separate simulation-interface on/off measurements
were also made; the [observation decision](../decisions.md#observation) records the scope.
These reductions include hierarchy-retained observation state; simulation-top
counts are a separate comparison.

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
for the J0 flag and timer controls against [Inmos (1989)](../reference.md#inmos-debug),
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
[source interpretation](../reference-errata.md#analyse-instruction-pointer-snapshots-after-control-flow)
qualifies branch/scheduler sampling and the prefixed Error pointer convention;
these cases establish repository policy without new silicon evidence.

`tests/test_analyse_golden.py` checks that repeated model steps after
architectural stop do not execute instructions or deliver pending timer/event
services, while independent transport can finish. Reset and `start` must clear
that stop state. All expected results above are specified independently of
RTL/model trace agreement.
