# T425 source organisation and debug tasks

This work is complete. The user authorised it on 14 October 2026, following the
[gap analysis](t425-t805-gap-analysis.md). This checklist records implementation
and qualification separately. Preserve the existing CPU FSM, instruction trace,
native-memory handshake, module names and public parameters.

| Task | Status | Completion evidence |
| --- | --- | --- |
| Record sources, dependencies and original HDL hashes | Done | All 31 Verilog files and both headers accounted for; only two source-path comments changed |
| Group CPU, arithmetic, memory, links and wrappers; separate adaptors and simulation tops | Done | Parent reviewed the mechanical moves and unchanged execution logic |
| Update Makefile, FuseSoC, simulation/TVS runners and FPGA scripts | Done | Lint, source-inventory and hash checks; FuseSoC lint, attached-memory lint and hardware synthesis passed |
| Update quick-check selection, tests and live documentation paths | Done | 75 focused checks passed, including old/new rename selection; strict documentation build passed |
| Qualify and commit the source migration | Done | Smoke: 165 tests; full regression: 518 tests without skips; synthesis, FuseSoC and documentation gates passed |
| Qualify both breakpoint banks, disabled J0, forced BREAK and stalled memory | Done | 512 independently scored round trips; all opcode/target byte offsets; internal and native external ready stalls |
| Qualify due high/low timer disable and enable independently | Done | Real TIN waiters; clocks advance 1024/16 ticks; enabled waiter runs and disabled peer stays pending |
| Qualify outstanding links during Analyse and HaltOnError | Done | New Analyse reads inhibited; halted input/output completes with exact DMA counts, stable delayed ACKs and no CPU trace |
| Qualify halt snapshots across prefixes, branches and scheduler transitions | Done, with qualified policy | Error I/W retention and seven independent control-flow cases; source sampling ambiguity documented |
| Qualify stock debugger instruction timing | Done | Internal BREAK 9/11 and J0 11/13 clocks; flag/timer controls checked with explicit prefix/refill boundaries |
| Document debug contracts, reference discrepancies and remaining fidelity limits | Done | Architecture, verification, maintenance and source errata describe the tested scope |
| Run cumulative gates, commit debug work and update PLAN/memory | Done | Focused 50, smoke 169, full regression 535 without skips, synthesis, FuseSoC and strict documentation passed; qualified inputs matched the installed tree |

Primary sources are [Inmos (1989)](../reference.md#inmos-debug), especially
sections 2, 4 and 5, and
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425),
sections 3.8, 3.9 and table 11.20. An ambiguous reference or an untested case
must remain qualified; model/RTL agreement alone does not resolve it.

## Qualification limits

Breakpoint timing applies to clean internal instruction and target fetches.
External-ready stalls qualify functional exchange and ownership, not an exact
external cycle count. Branch/scheduler Analyse sampling order and prefixed
Error-pointer interpretation are recorded in
[Source errata](../reference-errata.md#analyse-instruction-pointer-snapshots-after-control-flow).
Incidental silicon D/E contents and asynchronous interference timing remain
outside the evidence supplied by these tasks.

## FPU handoff

TVS2 is available as an oracle for the later FPU phase. Inventory its operation,
rounding, exceptional-result and state coverage before designing supplementary
vectors or an executable numerical model. Its availability does not yet establish
complete CPU/FPU concurrency, preemption or memory-order coverage. FPU/T805
implementation is outside this checklist.
