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
replacement permits removal of an interface. PR1 and PR2 are complete. Later rows describe planned work, not implemented behaviour.

| PR | Status | Work and completion criteria |
| --- | --- | --- |
| 1 | Done | Add reusable simulation ROM on the native external-memory interface, image construction and startup software using genuine ROM boot. Check execution, software initialisation and read-only ROM behaviour. Record preload consumers and their migration destinations. |
| 2 | Done | Add shared parallel-link boot helpers and a second-stage loader for larger images. Check transfer boundaries, backpressure, boot-channel identity and execution from internal RAM without direct injection. |
| 3 | Pending | Migrate instruction and arithmetic CPU tests. Establish and verify a test-entry state, retain startup traces and preserve golden comparison of the test body. Keep internal-memory timing tests in RAM. |
| 4 | Pending | Migrate scheduler, timer, event, debug and Analyse CPU tests. Preserve cycle-level assertions, timer phase and reset-retained state. |
| 5 | Pending | Migrate FP CPU integration tests. Preserve asynchronous completion ownership, overlap, preemption, exception, reset and observation checks. Retain standalone FPU unit tests. |
| 6 | Pending | Migrate network and ISPY setup through each node's real boot route. Preserve discovery, boot-channel identity, reset/reconnect behaviour and software memory mirrors. |
| 7 | Pending | Remove obsolete preload ports, loader-priority muxes and test-entry overrides after their CPU consumers migrate. Retain legitimate internal boot-engine connections and production integration controls. |
| 8 | Pending | Separate functional retirement/descheduling events from trace outputs. Preserve Analyse, scheduler, timer and FP timing while removing functional reads of observation outputs. |
| 9 | Pending | Isolate observation-only state and port plumbing in simulation support. Use authoritative retirement events, retain the trace contract and verify execution with instrumentation enabled and disabled. Measure production synthesis results. |

Harness consolidation, retirement of the pre-core demonstration DUT and changes
to the legacy zero-read external-memory backend remain follow-up candidates.
Each needs a coverage or behaviour inventory before removal.

## Migration groups

### Instruction, arithmetic and memory-move CPU tests

The shared CPU driver (`tb/tb_t425.cpp`) loads both the program image and
timer heads directly while reset is asserted. Its `--mem-load` and `--mem-base`
arguments feed core edge helpers (`tests/core_edge_utils.py`) and many
instruction and FP tests. Preserve or deliberately replace the CLI contract
when changing its implementation. Link boot into RAM is the default migration
route for this group; ROM is suitable where fetch timing is immaterial.

Dedicated instruction, arithmetic, control-record and move drivers are included
in the source inventory below. The MOVE cache builder (`scripts/move_build_cache.py`)
also generates an instrumented copy of the shared driver.

### Scheduler, timer, event, debug and Analyse tests

Use software setup for workspace, process records and reserved-register state.
Use RAM execution when assertions depend on instruction timing. Startup itself
retires instructions, so migrations must account for virtual timer phase and
cycle-driven requests. Reset and Analyse tests must observe the state they
intend to retain rather than reinitialising it as an incidental harness action.

The Analyse fixture (`tb/analyse_bootstrap_dut.v`) and
reset-lifecycle fixture (`tb/boot_reset_lifecycle_dut.v`) expose setup
interfaces that need individual review. Exposing a loader port does not prove
that its driver actively preloads through it.

### Floating-point CPU tests

The FP memory (`tb/tb_fpu_memory.sv`),
overlap (`tb/tb_fp_overlap.sv`),
lifecycle (`tb/tb_fp_lifecycle.sv`) and
interrupt (`tb/tb_fp_interrupt.sv`) fixtures preload CPU programs.
Python FP integration suites also use the shared CPU driver. Prefer link-loaded
RAM for timing and overlap cases. Keep standalone FPU unit coverage independent
of CPU boot.

### Boot and external diagnostic tests

The parallel boot driver (`tb/tb_boot.cpp`),
serial boot driver (`tb/tb_boot_serial.cpp`),
C012 boot driver (`tb/tb_c012_parallel_boot.cpp`) and
TVS1 driver (`tb/tb_tvs1.cpp`) already transfer program bytes through links,
but inject timer-head setup through preload ports. Replace that setup without
weakening their distinct boot/adaptor assertions. The
TVS2 driver (`tb/tb_tvs2.cpp`) disables the direct loader; its protocol-level
loader must not be mistaken for an active RAM preload consumer.

### Multi-core and ISPY tests

The two-core driver (`tb/tb_soc2.cpp`) directly loads programs and timer
heads. Its second-core link-boot mode already routes program bytes across the
parallel connection, but still preloads timer heads. Node zero should boot from
its host link or ROM, and downstream nodes through their actual network routes.

The single-node (`tb/tb_ispy.cpp`),
two-node (`tb/tb_ispy2.cpp`) and
network (`tb/tb_ispy_net.cpp`) ISPY drivers link-boot programs but inject
timer heads at startup and host reset. Downstream initialisation belongs in the
bootstrap/runtime reached through the genuine boot route. Preserve compatibility
with external diagnostics; changing their original code requires an explicit
compatibility decision.

A boot-protocol poke can select the boot link. Do not initialise downstream
nodes by sending synthetic traffic on an unrelated link. Preserve software
memory mirrors across CPU writes, DMA writes and reserved-register writes;
register accesses do not necessarily appear on the RAM DMA write channel.
Snapshot and mirror expectations must follow the software-established state.

### Memory fixtures and focused core fixtures

The memory geometry (`tb/tb_memory_geometry.sv`),
memory reset (`tb/memory_reset_dut.v`) and boot/DMA memory fixtures exercise
module interfaces directly. Such stimulus remains valid for unit tests. Replace
assertions whose sole purpose is proving the deleted loader, while preserving
geometry boundaries, reset cancellation and arbitration checks.

The top-level geometry test (`tb/tb_memory_geometry_top.sv`) specifically
checks public loader reachability. Replace this with a booted CPU or link-DMA
boundary test. The legacy ROM-entry test (`tb/tb_rom_entry.sv`) uses a local
external-memory backend and preload setup; migrate it to shared ROM support.
Native-memory integration fixtures that disable preload still need their
artificial entry controls replaced with genuine boot.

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
