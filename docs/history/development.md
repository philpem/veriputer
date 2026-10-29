# From instruction model to FPGA core

The project began with a clean-room T425 instruction model and grew into a
processor with scheduling, links, native memory interfaces and an optional T805
floating-point unit. Its development repeatedly exposed the same challenge:
instruction results are only part of compatibility. Ownership, interruption,
reset and timing also determine whether real software runs correctly.

## Establishing an executable reference

The first foundation was a Python golden model, instruction tables and an
assembler for small test programs. Verilator then made it possible to compare
RTL and model traces at each committed instruction. This gave changes a useful
feedback loop: a short program could expose a disagreement and become a lasting
regression case.

The integer core expanded to include two-priority scheduling, timers, channels
and ALT. These features brought state that spans many instructions: process
queues, saved workspaces, pending transfers and interrupted block copies.
Repairs increasingly depended on checking the transition between operations,
as well as each operation in isolation. The current contracts are described in
[Architecture](../architecture.md).

## Moving beyond model agreement

A model and its RTL can share the same misunderstanding. Results captured from
T425 and T805 silicon, together with external diagnostic software, supplied
independent checks. TVS exercised instruction results and memory effects; ISPY
exercised boot, links and network discovery. Reference discrepancies became
published [source errata](../reference-errata.md), with their evidence and
interpretation limits.

This work exposed details around scheduler save and restore, timer queues,
Analyse snapshots, link acknowledgement and interrupted memory operations.
Those repairs helped establish a broader verification policy: a passing result
belongs to the source and configuration actually tested. A later optimisation
needs fresh acceptance. [Verification](../verification.md) records the retained
qualification evidence and its scope.

## Giving memory and links clear owners

The memory architecture evolved towards a core-coupled internal RAM and a
native request/ready interface for external memory. CPU data uses one internal
RAM port; fetch and link DMA share the other. Reserved scheduler and link
registers have explicit access paths. These boundaries allow the processor to
remain reusable while external memory backends change.

The attached T425 memory controller added configuration scanning, pin-cycle
sequencing, refresh, ROM boot and external DMA ownership. It also made the
integration boundary explicit: functional simulation and synthesis do not
establish board clock, pad or timing behaviour. The
[HDL user guide](../hdl-user-guide.md) explains the implemented interfaces;
the [memory interface guide](../hdl-user-guide.md) retains the protocol
reasoning and remaining physical work.

## Making the test harness exercise the processor

Early CPU fixtures could establish state through direct preload interfaces.
The harness migration replaced those shortcuts with ROM boot or real parallel
link boot, followed by setup instructions. Tests retained their original
assertions while exercising the processor's actual entry paths.

A second part of that work separated functional retirement from trace
observation. Production hardware can disable observation without changing
execution. The [boot and observation architecture](../architecture.md)
describes the completed migration and its coverage boundaries.

Test runtime also became an engineering concern. Reusable executable bundles,
immutable source snapshots and hosted cache routing reduced repeated build
work while retaining checks of consumed inputs. The
[findings and decisions](../decisions.md#test-harness) page summarises the decisions.

## Extending and measuring the hardware

Optional T805 support added floating-point stack state, numerical operations
and CPU/FPU concurrency. Qualification had to cover delayed completion,
rounding state, process preemption and reset ownership as well as numerical
answers. The [FPU numerical contract](../design/t805-fpu-numerics.md) describes
those semantics and their limits. Enabling the FPU does not establish complete
T805 device or physical timing compatibility.

FPGA synthesis then exposed a different class of problems. Portable RAM
inference and explicit datapath selection improved some implementations, while
other apparently smaller expressions worsened packing or clock speed. Matched
Virtex-6 and Cyclone V measurements helped distinguish useful changes from
candidates whose trade-offs did not justify adoption. The incremental campaign
closed with selected changes integrated and rejected experiments retained as
evidence. These measurements do not establish an absolute performance ceiling.

The resulting core has an executable reference, independent silicon checks,
boot-based CPU fixtures and measured FPGA implementations. Further work should
start from the current project plan and the
[maintenance policy](../maintenance.md), with board qualification and any larger
architectural redesign given their own scope and acceptance criteria. Detailed
session chronology remains recoverable from Git history.
