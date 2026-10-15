# T425 gaps and preparation for T805 support

The baseline audit on 14 October 2026 inspected implementation and existing
test assertions. The subsequent source migration and debugger qualification
are recorded in the [source and debug checklist](t425-structure-debug-todo.md)
and [Verification](../verification.md#debugger-exchange-qualification).
Neither phase supplies new silicon or physical board evidence.

The T425 integer implementation is substantially complete. Its debugger
instructions, timer controls and halt lifecycle now have direct RTL evidence.
Branch/scheduler snapshot interpretations and incidental datapath register
contents remain qualified. T805 support requires a hardware floating-point
architecture and a device profile; enabling the existing integer extensions is
only part of that work.

## Current coverage and gaps

| Area | Current implementation | Remaining work |
| --- | --- | --- |
| Integer ISA | Direct instructions and documented T425 secondaries; optional graphics, CRC and bit instructions | Audit a per-device opcode matrix. `INCLUDE_T800_OPS=0` omits instructions also present on T425 silicon; enable it for a complete instruction profile |
| Debugger | Breakpoint context exchange, J0 and timer controls qualified for both priorities, response stalls and stock internal timing | Asynchronous interference timing and incidental silicon D/E contents remain unqualified |
| Analyse and errors | Halt points, retained snapshots, independent link completion and Analyse-aware ROM/link bootstrap | Silicon sampling order for branch/scheduler snapshots and the prefixed Error pointer convention remain unresolved |
| Memory and DMA | Native bus plus an attached T425 pin controller, configuration, refresh and external DMA | Physical clock/pad/device timing qualification and authentic post-configuration delay remain open |
| Instruction timing | Audited stock paths and configurable faster arithmetic | Whole-ISA cycle accuracy is not established; debug and T805 timing need their own evidence |
| T425 software floating point | Single-length unpacking, rounding, post-normalisation, infinity and error helpers | Preserve existing T425 semantics and silicon compatibility policies |
| T805 hardware floating point | No FP stack, FP execution unit or hardware FP dispatch | Specify, model, observe and implement the complete FP architecture |

The opcode and hardware boundaries come from
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425),
section 11, and
[SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805),
sections 3 and 12. Existing implementations are in `tools/tp_isa.py`,
`tools/golden.py` and `rtl/t425/core/t425_core.v`. The
[HDL user guide](../hdl-user-guide.md#common-configuration-parameters) explains
the current feature switches.

## Organise the Verilog by responsibility

The source tree groups CPU execution, arithmetic, memory and links under
`rtl/t425/`. Independent adaptors live in `rtl/adapters/`, and simulation tops
live in `rtl/simulation/`. The migration preserves existing module boundaries
and leaves the existing CPU FSM intact. Splitting scheduler, decode or
retirement logic is a separate architectural decision.

Current layout:

```text
rtl/
  t425/
    t425.core
    t425_algorithms.vh
    t425_memory_presets.vh
    core/        t425_core.v, core_regs.v
    arithmetic/  t425_mul.v, t425_div.v, t425_shift.v,
                 t425_longshift.v, t425_norm.v, t425_bitcnt.v, t425_crc.v
    memory/      mem_arb.v, mem_bram.v, mem_core.v, mem_ext.v,
                 mem_t425bus.v, mem_t425_bridge.v, t425_memory.v
    links/       link_boot.v, link_port.v, link_engine.v, link_serial.v
    wrappers/    t425_top.v, t425_hw.v, t425_memory_top.v
  adapters/      c011_mode1.v, c011_mode2.v, c011_serial.v, c012.v
  simulation/    tb_stub.v, soc2.v, ispy2.v, ispy_net.v
  t805/          create when implementation starts
    fpu/
```

Keep module names, ports, parameters, include names and FuseSoC target names.
Keeping the headers beside `t425.core` preserves the current include directory.
T805 wrappers can reuse proven modules explicitly. Extract a common package
when actual reuse establishes which semantics and timing belong there.

This move affects more than build commands:

| Consumer | Required update |
| --- | --- |
| `Makefile`, `rtl/t425/t425.core` | Source lists, lint/synthesis tops, include paths and both memory filesets |
| `scripts/run_sim.py`, `scripts/run_tvs1.py` | Replace non-recursive source globs with complete source inventories for each top |
| `scripts/run_tvs1.py`, `scripts/run_release_qualification.py` | Include relocated sources in evidence hashes and path filters |
| `scripts/check_fpga.py`, `scripts/check_arithmetic_fpga.py` | Direct source paths, copied inputs and source snapshots |
| `scripts/run_quick_checks.py` | Exact path rules, arithmetic selection and old/new rename handling |
| Roughly 60 test modules, documentation and harness comments | Embedded source paths, include paths, commands and live source references |

`scripts/rtl_sources.py` defines explicit source inventories for runners and
regression builds. TVS and release evidence includes relocated sources and the
inventory helper itself. Quick checks accept both old and new paths during
renames. Keep FPU integration and CPU refactoring in later changes.

## Qualify the T425 debugger

[Inmos (1989)](../reference.md#inmos-debug), sections 2, 4 and 5, defines
the breakpoint and timer controls. The implementation contains the documented
opcodes and the two breakpoint banks: MemStart words zero/one for high
priority and two/three for low priority. `tests/asm/sec_debug.asm` exercises
the low-priority swap in the trace corpus; `tests/test_debug_ops.py` checks
both priorities in the model.

The completed direct RTL work followed this sequence:

1. Check high- and low-priority breakpoint round trips with distinct banks,
   preserved integer stack, exact saved next-byte Iptr, disabled J0 and an
   explicit `break` while J0 breaking is disabled. Cover byte offsets zero
   through three and delayed native-memory responses.
2. Arm genuinely due timers in both queues. Disable each independently and
   verify that clocks continue while its process remains unscheduled; enable
   it and verify that the pending process becomes runnable. The existing
   golden timer-control test and opcode-only corpus do not establish this.
3. Run outstanding input and output transfers through Analyse and
   HaltOnError. Count output DMA reads and delay ACKs. T425 section 3.8
   requires Analyse to drain buffered output without fetching further output
   data, while outstanding input continues. Section 3.9 describes completion
   of outstanding transfers on error halt. The implementation now inhibits
   new output-read admission and supplies independent engine steps during CPU
   halt. These were separate defects in the audit baseline; service while
   scheduler idle did not establish service after architectural stop.
4. Check halt snapshots for prefixed overflow and descheduling instructions,
   branches and scheduler transitions. Specify expected bootstrap A/B from
   the reference independently of model/RTL agreement. T425 section 3.9
   distinguishes the instruction pointer after Analyse and error halt.
5. Measure stock accurate-mode debug timing for both priorities and timer
   controls against T425 table 11.20 and TN61 section 4. Existing functional
   trace agreement does not qualify those clock counts.

`tests/test_analyse_bootstrap.py` already checks retained flags, halted I/W,
ROM/link bootstrap and retained timer heads. `tests/test_analyse_startup_slice.py`
checks that waiting for ROM Analyse release does not consume process slices.
Extend this evidence rather than replacing it.

`tests/test_branch_timing.py` checks enabled J0 diversion into the breakpoint
state. `tests/test_debug_break_rtl.py` completes both bank swaps and measures
their stock internal timing, with internal and native external response stalls.
Undocumented register-test fidelity has a separate limit: D is modelled as
scratch state changed only by its test store, while E participates in soft-I/O
continuation and preemption, and Status is live scheduler/error state.
[Harriman (1988)](../reference.md#inmos-appendix), section 6, defines their
load/store operations but not every ordinary instruction's incidental D/E
contents. Round-trip tests do not establish silicon datapath introspection.

The datasheet Error output is `errorpin_o`; `error_o` is the implementation's
fatal unsupported-operation indicator. Neither a CPU idle indication nor a
breakpoint swap is a general external debugger stop protocol. See the
[service-pin guide](../hdl-user-guide.md#connect-clocks-reset-and-service-pins).

## Define T805 compatibility before adding an FPU

Separate instruction semantics, CPU/FPU concurrency, instruction timing and
physical pin compatibility. Each needs its own acceptance evidence.

The existing `INCLUDE_T800_OPS` implements `dup`, `wsubdb`, MOVE2D, CRC and bit
operations. Enabling `INCLUDE_T805_FPU` requires that integer group and selects
T805 opcode availability without a separate device-profile parameter. The shared
inventory lives in `tools/tp_isa.py`; wrappers, FuseSoC and runners expose the
FPU gate. `DEVICE_ID` independently selects the reported identity; it does not
constrain either instruction gate.

T805 section 3 requires a three-entry floating-point stack, precision tags for
single and double values, four rounding modes, subnormal support, CPU/FPU
overlap and explicit synchronisation. Ordinary rescheduling does not preserve
the FP stack. High-priority preemption waits for the current FP operation and
saves low-priority FP state internally. Model these rules before selecting
arithmetic hardware.

`fptesterr` at opcode `0x9c` is a device-dependent semantic boundary: the T425
implementation pushes true because no FPU is present; T805 tests and clears
FP_Error. T805 also has `fpchkerror` to propagate FP_Error to CPU Error.
`fpentry` now implements set/clear-error selectors in the gated model and RTL;
other selectors remain unimplemented.
The integer `fmul` operation and T425 software-floating helpers are not
hardware floating-point operations. See T805 sections 12.6, 12.9 and 12.10.

Prepare the FPU in stages:

1. Extract a per-opcode and per-`fpentry` selector specification from
   [Inmos (1988)](../reference.md#inmos-acwg), its errata and T805 tables
   12.23–12.29. Record integer/FP stack effects, tags, memory accesses,
   rounding lifetime, FP_Error, synchronisation and preemption state.
   The clear-error selector `0x9c` is confirmed by ACWG page 157; complete the
   remaining numerical and sequence specifications.
2. Use the TVS1 T805G FP oracle and review its operation, rounding, exception
   and state coverage. TVS2 contains integer memory snapshots and no FP tests.
   The [T805 FPU plan](t805-fpu-plan.md) records the assessed inventory and
   harness tasks. Add supplementary vectors for uncovered cases. Build the executable
   numerical model using integer bit patterns and exact arithmetic.
   Host floating-point arithmetic alone cannot specify all target rounding,
   NaN, conversion or exception behaviour. Cover signed zero, subnormals,
   halfway results, overflow/underflow, infinities and NaNs.
3. Define FP observability and completion ordering. Existing JSONL records
   contain integer state and writes, so FP arithmetic can be wrong while that
   trace agrees. Add a versioned or separate FP observation channel while
   retaining the existing T425 trace contract.
4. Define the synthesizable FPU issue/completion interface, memory ownership
   and scheduler save/restore integration. Start with FP stack, loads/stores
   and error controls, then conversions/comparisons, add/subtract,
   multiply/divide and the reference-defined square-root/remainder sequences.
5. Qualify CPU/FPU overlap, priority preemption, ordinary rescheduling,
   reset/Analyse and stalled memory as well as numerical results. Measure
   binary64 area and timing before reusing existing multicore capacity claims.

Also audit T805 section 12.5's interrupted-MOVE word-boundary/rewrite rules
against the current byte-checkpoint implementation. Compare system services
(section 4), memory timing/configuration (section 6) and links (section 8)
independently; shared module names or pin compatibility do not prove matching
behaviour. Physical qualification remains a separate board task.

## Recommended next work

Source migration and T425 debug work are tracked in the
[source and debug checklist](t425-structure-debug-todo.md). Produce the
device/opcode matrix and exact FP
specification before implementing an FPU. Resolve the existing
[CWORD negative-bound interpretation](../reference-errata.md#cword-error-condition)
and channel/status qualification gaps as separately scoped repairs; this audit
does not change their adopted semantics.

Code, tests, manifests and build changes require `make smoke`, `make test` and
`make synth-check` before commit. This analysis is documentation only and uses
the [documentation gates](../maintenance.md).
