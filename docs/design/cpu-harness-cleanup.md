# CPU harness cleanup

## Scope and architectural rules

This work replaces CPU test setup through direct RAM and reserved-register
preload ports with the processor's boot paths. CPU harnesses will load a
simulation ROM on the normal external-memory interface and use ROM boot, or
send a bootstrap through a real parallel link into internal fast RAM.
Bootstrap software establishes workspace, process records, timer queues and
initial test data through ordinary instructions.

Fast parallel links are production interfaces for cores on the same FPGA.
Serial transport remains appropriate for external physical-link tests.
Instruction-timing tests execute from internal RAM so that ROM access latency
does not change the property under test. Independent memory, link and arithmetic
unit tests may drive their module interfaces directly.

The instruction trace remains the RTL/golden-model comparison contract.
Removing hardware preload and isolating trace observation are separate changes.

## PR sequence and status

Each row is one PR. A migration must preserve existing assertions before its
replacement permits removal of an interface. PR1–PR6 are complete; loader removal is next.
Later rows describe planned work.

| PR | Status | Work and completion criteria |
| --- | --- | --- |
| 1 | Done | Add reusable simulation ROM on the native external-memory interface, image construction and startup software using genuine ROM boot. Check execution, software initialisation and read-only ROM behaviour. Record preload consumers and their migration destinations. |
| 2 | Done | Add shared parallel-link boot helpers and a second-stage loader for larger images. Check transfer boundaries, backpressure, boot-channel identity and execution from internal RAM without direct injection. |
| 3 | Done | Migrate instruction and arithmetic CPU tests. Establish and verify a test-entry state, retain startup traces and preserve golden comparison of the test body. Keep internal-memory timing tests in RAM. |
| 4 | Done | Migrate scheduler, timer, event, debug and Analyse CPU tests. Preserve cycle-level assertions, timer phase and reset-retained state. |
| 5 | Done | Migrate FP CPU integration tests. Preserve asynchronous completion ownership, overlap, preemption, exception, reset and observation checks. Retain standalone FPU unit tests. |
| 6 | Done | Migrate network and ISPY setup through each node's real boot route. Preserve discovery, boot-channel identity, reset/reconnect behaviour and software memory mirrors. |
| 7 | Pending | Remove obsolete preload ports, loader-priority muxes and test-entry overrides after their CPU consumers migrate. Retain legitimate internal boot-engine connections and production integration controls. |
| 8 | Pending | Separate functional retirement/descheduling events from trace outputs. Preserve Analyse, scheduler, timer and FP timing while removing functional reads of observation outputs. |
| 9 | Pending | Isolate observation-only state and port plumbing in simulation support. Use authoritative retirement events, retain the trace contract and verify execution with instrumentation enabled and disabled. Measure production synthesis results. |

Harness consolidation, retirement of the pre-core demonstration DUT and changes
to the legacy zero-read external-memory backend remain follow-up candidates.
Each needs a coverage or behaviour inventory before removal.

## PR3 migration scope

The implementation routes these 17 `tests/asm/` programs through real
parallel-link boot: `calls`, `prefixes`, `read_after_write`, `sec_alu`,
`sec_checks`, `sec_div`, `sec_haltonerror`, `sec_lddevid`, `sec_ldmemstartval`,
`sec_long`, `sec_misc`, `sec_misc2`, `sec_move`, `sec_ptrstore`, `sec_t425_extra`,
`sec_t800_alu` and `smoke_direct` (all with the `.asm` extension).
`tests/test_sim_t425.py` owns the explicit selection; source bytes, MemStart
addresses and complete startup traces are preserved.

The eight arithmetic integration suites are `tests/test_bitcnt_core.py`,
`tests/test_norm_core.py`, `tests/test_div_core_algorithms.py`,
`tests/test_mul_core.py`, `tests/test_crc_core.py`,
`tests/test_instruction_timing.py`, `tests/test_shift_core.py` and
`tests/test_longshift_algorithms.py` (29 CPU configurations). Their existing
scoreboards remain authoritative for arithmetic, timing and cancellation
assertions. Shared transport replaces direct loading. All generated payloads
have matching `.boot` sidecars, including batched and restart images. Every
reset epoch retains payload, stream, source/profile identity and a flushed
startup/body trace under `sim/build/cpu-boot-traces/run-XXXXXX/epoch-N/` relative
to the working directory (normally the repository root). The
`CPU_BOOT_ARTIFACT_DIR` override selects another base. Qualification passes: 356 smoke tests, 938 full regression tests (8 optional
toolchain skips), all 19 synthesis profiles and strict documentation checks.

Sixteen ordinary edge classes also opt into link boot through
`tests/core_edge_utils.py`: arithmetic edges (`test_div_edges`, `test_mul_edges`,
`test_fmul_edges`, `test_shr_edges`, `test_lsum_edges`, `test_longshift`,
`test_lmul_tail`, `test_xword`, `test_division_tail_edges`), T425 compatibility
operations (`test_cflerr`, `test_ldinf`, `test_unpacksn`, `test_roundsn`,
`test_postnormsn_edges`), `test_fetch_coherence` and the RTL class in
`test_tvs2_register_tails` (all Python modules under `tests/`). The helper
verifies the complete bootstrap before returning a body-indexed view; the
full artifact remains available.

Ordinary CALL/RET/LEND and branch/prefetch cases in `tests/test_control_records.py`
and `tests/test_branch_timing.py` use real link boot. Their timer, Analyse,
reset and engine-diversion subcases retained the legacy route at PR3
qualification and received their separate review in PR4. The general
`tb/tb_t425.cpp` driver accepts `--link-stream` on parallel Link0 so cached
control bundles retain their existing model and probes without RAM preload.
Throughput, current-word coherence and unsigned device-identity CPU tests also
boot through links. Timing comparisons use payload retirement windows while
keeping complete startup traces.

The ordinary MOVE word-path matrix in `tests/test_move_words.py` also uses
link boot: 28 cases across real and virtual timer profiles. Full boot/body
trace equality, accepted-decode MOVE latency, physical word-write counts and
word-path eligibility/suppression assertions remain. Its wake, timer-preemption
and reset probes were deferred to PR4 and now have their own software-boot
migration; shared bundle construction does not migrate distinct drivers implicitly.

At PR3 qualification, reset, pin, scheduler, timer and channel cases remained
on their earlier routes. PR4 reviews those control cases individually below.
Startup changes boot-channel state, leaves temporary RAM contents and advances
elapsed timer time. The instruction-level atomic stream oracle does not model
arbitrary host-delay timing.

## PR4 control-harness migration

The six scheduler C++ drivers now obtain their program, process records, ABC,
workspace, flags and queues through executed setup. `tb/scheduler_image.h`
constructs the image and stream; `tb/scheduler_boot.h` checks the model-specific
accepted-decode boundary. Its C++ bootstrap bytes are checked against the Python
builder by `tests/test_scheduler_boot_image.py`. Software enters high priority
through RUNP and installs reserved-bank workspaces through RUNP/GAJW. Synthetic
NotProcess helper cases retain their explicit labels. Queue/alias/context and
accepted-decode timing assertions remain in the original scoreboards.

Event preparation parks a real high-priority IN process before the low-priority
setup continues. External EventReq then arrives at the existing preemption
checkpoint. Reset during a save now returns to link bootstrap state `StStart`
(110); the cancellation, write-enable and ownership assertions remain. Safety
fixtures retain explicitly labelled internal reset-collision and stall faults
where ordinary instructions cannot create the selected micro-operation overlap.

Debugger tests initialise the bank and evaluation stack through software.
Real native-memory responses replace artificial BRAM pending-state manipulation;
internal instruction occupancy, exact bank transfer counts and stable-request
checks remain. Timer and slice tests retain the offered external tick calendar
through bootstrap, deriving bounds from public jumps and context-save writes.
Timer outputs are observations checked against that independent calendar.

Initial Analyse preparation uses Link3 and software stores for stale timer
heads. The subsequent raw warm count-load preserves the snapshot, retained heads
and pending DMA under test. Cold Analyse uses straight-line count-load setup
with Analyse asserted through reset. Its raw body is relocated only with
explicit `--relocatable-payload` acknowledgement. TESTPRANAL golden semantics
are unchanged; this qualified case does not settle the live-pin interpretation.
START coverage sends a second real stream after START retirement and checks
retained RAM plus complete warm startup and final halt.

The explicit corpus selections include the five scheduler programs, nine timer
programs and nine control assembly cases, in addition to PR3's 17 ordinary
programs. The control set includes timeslice, debug, Analyse, START, ErrorIn,
Event and test-register cases. `sec_testreg` boots on Link3 so its Link0 register
assertions remain independent of bootstrap traffic. `sec_debug` preserves its
entry at `0x80000080`. `sched_ldpri` now terminates explicitly because code beyond
a booted payload can retain loader bytes. The explicit extension selection also
boots `sec_t800_move2d`. The channel corpus and `four_link_concurrent` remain
outside these selections.

The ROM-entry lifecycle uses shared immutable simulation ROM. Migration of the
initial setup in `tb/tb_timer_resume.sv` and `tb/tb_scheduler_resume.sv` uses
`tb/cpu_setup_rom.vh` to emit ordinary setup instructions into simulation ROM.
These fixtures withhold the offered external tick until the third unsuccessful
low-walk comparison while the CPU clock runs normally, then use the genuinely
armed high deadline or EventReq for preemption. They retain interrupted-operation
checkpoints and reset/Analyse assertions without assigning timer phase or alarm
state directly.
MOVE wake/preemption/reset probes also boot through the shared parallel
transport. Software establishes the copy source and reserved bank before starting
the measured processes. Their existing partial-copy boundaries, saved cursors,
high-before-low ordering and reset word-strobe assertions remain. The wake driver
counts the external tick calendar through bootstrap and samples incoming-link
ACK before the accepting edge. The dedicated MOVE2D word probe boots from
immutable ROM; RUNP establishes high priority and a software MOVE restores the
complete 4 KiB fixture, preserving its literal guard-byte comparisons. Reset
repeats that boot, retaining each epoch’s full trace. Event pin cases retain
body-relative pulse offsets of 100 and 400 clocks and compare complete startup
traces. Control-record/branch diversion probes passed their focused checks.
Virtual-timer CALL/RET/LEND/CJ probes use ROM boot and an independent global
retirement-count oracle; their original baseline plus a 50-LDC software prefix
checks the zero-to-one rollover without seeding a clock. Transport fairness
uses software setup but retains explicitly labelled port/service-due arbitration
fault stimuli at in-flight checkpoints.
PR4 passes the complete smoke, regression, synthesis and documentation gates.
FP, network/ISPY, loader removal, functional-retirement
separation and observation isolation remain PR5–PR9 respectively.

## PR5 FP harness migration completed

Shared FP CPU suites now enter through real parallel boot while retaining their
existing numerical, predicate, sequence and preemption assertions. The general
driver supports FP capture, explicit boot-lane selection and genuine repeated
bootstrap without changing version 1 FP ownership or completion-drain semantics.
The four dedicated SV fixtures also use real link startup, canonical full CPU
traces, DMA mirrors and indexed FP events. Their original timing, native-memory,
exception and lifecycle assertions remain.

Activation uses Link3 for bootstrap and Link0 for its runtime peer. START
cancellation preserves its RAM flag and operands through the second stream;
known retained FP values are checked independently until software initialises
the stack, then exact golden comparison resumes. No production RTL or golden
instruction semantics change. Phase qualification passes 365 smoke tests, 964
regression tests (eight optional skips), all 19 synthesis profiles and strict
documentation checks. FP observation stubs and standalone FPU units remain unit coverage.

## Migration groups

### Instruction, arithmetic and memory-move CPU tests

The shared CPU driver (`tb/tb_t425.cpp`) supports real parallel Link0 boot
with `--link-stream`. Selected ordinary tests use this route with the CPU
loader disabled. Sensitive fixtures retain `--mem-load` and `--mem-base`
until their explicit migration. The edge helper makes this choice per class;
FP, scheduler and pin-driven users are not switched implicitly. ROM remains
suitable where fetch timing is immaterial.

Dedicated instruction, arithmetic, control-record and move drivers are included
in the source inventory below. The MOVE cache builder (`scripts/move_build_cache.py`)
also generates an instrumented copy of the shared driver.

### Scheduler, timer, event, debug and Analyse tests

Use software setup for workspace, process records and reserved-register state.
Use RAM execution when assertions depend on instruction timing. Startup itself
retires instructions, so migrations must account for virtual timer phase and
cycle-driven requests. Reset and Analyse tests must observe the state they
intend to retain rather than reinitialising it as an incidental harness action.

The Analyse fixture (`tb/analyse_bootstrap_dut.v`) now ties direct loading off
and bootstraps its initial preparation on Link3. Review the reset-lifecycle
fixture (`tb/boot_reset_lifecycle_dut.v`) separately: exposing a loader port
does not prove that its driver actively preloads through it.

### Floating-point CPU tests

The FP memory (`tb/tb_fpu_memory.sv`), overlap (`tb/tb_fp_overlap.sv`),
lifecycle (`tb/tb_fp_lifecycle.sv`) and interrupt (`tb/tb_fp_interrupt.sv`)
fixtures now load programs and data through real parallel links in PR5. Python
FP integration suites use the general CPU driver with its existing asynchronous
observer queue. Their complete phase qualification passes. Standalone FPU unit coverage remains independent of CPU boot.

### Boot and external diagnostic tests

The parallel boot driver (`tb/tb_boot.cpp`),
serial boot driver (`tb/tb_boot_serial.cpp`),
C012 boot driver (`tb/tb_c012_parallel_boot.cpp`) and
TVS1 driver (`tb/tb_tvs1.cpp`) already transfer program bytes through links,
and now leave timer-head preparation to the program. Real reset edges remain
when the old private writes are removed. Their distinct boot/adaptor assertions
and original byte streams remain. The
TVS2 driver (`tb/tb_tvs2.cpp`) disables the direct loader; its protocol-level
loader must not be mistaken for an active RAM preload consumer.

### Multi-core and ISPY tests

PR6 migrates the two-core driver (`tb/tb_soc2.cpp`) to host Link0 bootstrap.
Its second-core link-boot mode retains the raw count-load across the existing
parallel connection. Software prepares architectural state; the harness does
not initialise downstream timer heads.

The single-node (`tb/tb_ispy.cpp`),
two-node (`tb/tb_ispy2.cpp`) and
network (`tb/tb_ispy_net.cpp`) ISPY drivers now retain timer heads and RAM
through actual host reset. They send the original diagnostic streams through
their genuine boot routes. Pending logical trace writes are cancelled on reset;
mirrors retain memory and account for every enabled byte lane. The existing DMA
request observation does not prove acceptance immediately before cancellation;
PR9 must address that observation boundary. PR6 passes all required gates, all five ISPY maps and both full TVS1 replays.

A boot-protocol poke can select the boot link. Do not initialise downstream
nodes by sending synthetic traffic on an unrelated link. Preserve software
memory mirrors across CPU writes, DMA writes and reserved-register writes;
register accesses do not necessarily appear on the RAM DMA write channel.
Snapshot and mirror expectations must follow the software-established state.

PR6 also migrates the remaining eight soft-channel corpus programs with
software-initialised buffers outside the link loader. Three hard-channel cases
use a genuinely booted peer on the SoC connection; quiet-peer DISC/RESETCH cases
retain a peer that sends nothing.

`tb/four_link_pair.v` uses two shared ROM-boot wrappers and connects all four
parallel lanes directly. The original four senders and four receivers remain.
Receivers post first, then senders in lane order; the peer first collects lane
three, proving all eight local requests are posted before the first completion.
Readback-complete software tokens order subsequent echoes. This gives the
atomic co-simulation a defined scheduling order without removing asynchronous
write records. Tests check full traces, all 16 readback words and exact lane
bytes including the tokens. No runtime link is borrowed for bootstrap.

### Memory fixtures and focused core fixtures

The memory geometry (`tb/tb_memory_geometry.sv`),
memory reset (`tb/memory_reset_dut.v`) and boot/DMA memory fixtures exercise
module interfaces directly. Such stimulus remains valid for unit tests. Replace
assertions whose sole purpose is proving the deleted loader, while preserving
geometry boundaries, reset cancellation and arbitration checks.

The top-level geometry test (`tb/tb_memory_geometry_top.sv`) specifically
checks public loader reachability. Replace this with a booted CPU or link-DMA
boundary test. PR4 migrates the ROM-entry test (`tb/tb_rom_entry.sv`) to shared
simulation ROM and software setup.
The native-memory and native-store-order fixtures already use genuine ROM
and link boot with preload disabled. Their constant `boot_iptr_i` connection
is not evidence of injected entry. Preserve their existing boot and memory
ordering coverage. The ROM-entry fixture retains reset/START/Analyse lifecycle
assertions while preparing its writable state through instructions.

The postnormsn stall (`tb/postnormsn_stall_dut.v`) and
link-command (`tb/core_link_commands_dut.v`) fixtures directly supply core
instruction memory and tie register loading off. Review their focused interface
assertions individually before changing their setup.

## Generated fixtures and build dependencies

* FP activation tests (`tests/test_fp_activation_rtl.py`) generate a wrapper
  from the production top-level port declarations, special-case the loader index
  width and reuse the shared CPU driver. Update the generator with the interface.
* ISPY topology tests (`tests/test_ispy_topologies.py`) generate a boundary
  stub which repurposes loader data as crossbar stimulus. This is a routing unit
  test rather than CPU preload. Give the stub an explicit stimulus interface
  when loader ports disappear.
* Control bundle construction (`scripts/control_build_cache.py`),
  MOVE bundle construction (`scripts/move_build_cache.py`),
  simulator selection (`scripts/run_sim.py`) and
  source manifests (`scripts/rtl_sources.py`) must include new support files
  and regenerate cached variants.
* FPGA checks (`scripts/check_fpga.py`) and
  geometry tests (`tests/test_memory_geometry.py`) inspect loader tie-offs
  or loader-specific coverage. Update their intended assertions explicitly.
* Ignored `obj/`, `obj_dir*/` and `sim/build/` trees, temporary wrappers and cached
  generated drivers are outputs. Regenerate them; do not migrate or commit them.

## Source inventory

This inventory records loader-enable references found during the initial audit.
It includes disabled tie-offs and observation stubs as well as active writes.
It is a migration checklist, not a claim that every listed source injects CPU
state. Shared-driver Python consumers are reached through the helpers described
above.

### Simulation wrappers

- `rtl/simulation/ispy2.v`
- `rtl/simulation/ispy_net.v`
- `rtl/simulation/soc2.v`

### Testbench sources

- `tb/analyse_bootstrap_dut.v`
- `tb/boot_reset_lifecycle_dut.v`
- `tb/c012_parallel_boot.v`
- `tb/core_link_commands_dut.v`
- `tb/memory_reset_dut.v`
- `tb/postnormsn_stall_dut.v`
- `tb/tb_analyse_bootstrap.cpp`
- `tb/tb_analyse_startup_slice.sv`
- `tb/tb_boot.cpp`
- `tb/tb_boot_reset_lifecycle.cpp`
- `tb/tb_boot_serial.cpp`
- `tb/tb_boot_serial.v`
- `tb/tb_branch_timing.cpp`
- `tb/tb_c012_parallel_boot.cpp`
- `tb/tb_control_record_probe.cpp`
- `tb/tb_control_records.cpp`
- `tb/tb_debug_break.cpp`
- `tb/tb_debug_controls.cpp`
- `tb/tb_debug_timers.cpp`
- `tb/tb_engine_wake_pc.cpp`
- `tb/tb_event_move.cpp`
- `tb/tb_fp_interrupt.sv`
- `tb/tb_fp_lifecycle.sv`
- `tb/tb_fp_overlap.sv`
- `tb/tb_fpu_memory.sv`
- `tb/tb_ispy.cpp`
- `tb/tb_ispy2.cpp`
- `tb/tb_ispy_net.cpp`
- `tb/tb_memory_geometry.sv`
- `tb/tb_memory_geometry_top.sv`
- `tb/tb_memory_reset.cpp`
- `tb/tb_memory_startup_hold.sv`
- `tb/tb_native_memory.sv`
- `tb/tb_native_store_order.sv`
- `tb/tb_rom_entry.sv`
- `tb/tb_scheduler_alias.cpp`
- `tb/tb_scheduler_matrix.cpp`
- `tb/tb_scheduler_move_resume.cpp`
- `tb/tb_scheduler_overhead.cpp`
- `tb/tb_scheduler_resume.sv`
- `tb/tb_scheduler_safety.cpp`
- `tb/tb_scheduler_timing.cpp`
- `tb/tb_soc2.cpp`
- `tb/tb_start_buffer.cpp`
- `tb/tb_start_reset.cpp`
- `tb/tb_t425.cpp`
- `tb/tb_t425_crc_core.cpp`
- `tb/tb_t425_instruction_timing.cpp`
- `tb/tb_t425_memory_integration.sv`
- `tb/tb_t425_move2d_word.cpp`
- `tb/tb_t425_move_reset.cpp`
- `tb/tb_t425_move_wake.cpp`
- `tb/tb_t425_mul_core.cpp`
- `tb/tb_t425_shift_core.cpp`
- `tb/tb_timer.cpp`
- `tb/tb_timer_resume.sv`
- `tb/tb_transport_fairness.cpp`
- `tb/tb_tvs1.cpp`
- `tb/tb_tvs2.cpp`

## Verification and handoff

Each implementation PR runs the repository's required code-change gates and its
focused acceptance checks. Documentation ships with the implementation.
Update `PLAN.md` and initiative memory with completed scope, evidence and the
next task. Preserve complete startup traces and verify the state at the test
entry boundary before comparing the test body with a preinitialised model.

Record simulation runtime and production-wrapper synthesis baselines. Attribute
resource savings to measured production changes, because disconnected observation
outputs and disabled preload paths may already be removed by synthesis.

## PR1 validation

The shared ROM harness passes 348 smoke tests and the full 915-test regression
with eight existing optional D7205A toolchain skips. All 19 synthesis profiles,
strict MkDocs and diff checks pass. The focused ROM coverage includes full
startup/body trace comparison, software initialisation, wait-state equivalence,
byte-write mirrors, invalid accesses, reset cancellation/image retention and
typed cold-cache routing. The documented smoke command passes. Production RTL
is unchanged; this stage establishes the replacement path before migrations.


## PR4 validation

The final phase passes 363 smoke tests and 956 full tests, with eight optional
D7205A toolchain skips. The initial cold regression took 1536.681 seconds; the
final run after a quick-selection correction took 460.573 seconds. All 19
synthesis profiles, strict MkDocs and diff checks pass. Production RTL is
unchanged, so no hardware resource saving is attributed to this migration.
The dedicated MOVE2D suite retains 939 executions across four configurations;
control, scheduler, timer, debug, Event and reset assertions remain alongside
full startup/body trace artifacts.
