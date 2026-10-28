# T425/T805 Transputer in Synthesizable Verilog — Project Plan

> **Status: active.** This tracked file is the durable cross-session contract.
> Commit implementation status, decisions and next steps with the final phase commit.
> FINDINGS.md remains an uncommitted local errata scratchpad.

## 1. Goal

A clean-room, instruction-accurate implementation of the Inmos T425 transputer in
synthesizable Verilog-2001, developed simulation-first, brought up on FPGA, and structured
so that:

- **Multi-core** is a first-class use case: N cores per FPGA, each with its own ~4KB block
  RAM, fast parallel links between on-chip cores, one pinned host/boot link.
- The **link protocol engine is a standalone reusable module**, decoupled from DMA, so a
  **C011/C012-compatible link adapter clone** can be built later as a separate wrapper.
  (The T425 has its own four link engines onboard; the C011/C012 clone is an independent
  deliverable, not a dependency of the core.)
- A **performance track** (higher IPC / lower gate count) is possible without rewriting.

Non-goals (for v1): bit-exact microcode-level cycle reproduction; FPU (later phase);
pin-exact TRAM replacement (nice-to-have, Phase 6).

## 2. Locked decisions

- The next pass begins with a scoped plan for code review, cleanup and
  documentation work, presented for review before implementation starts.
  Repository close-out below does not start that pass or restart optimisation.

- End the current incremental FPGA optimisation campaign after the final isolated
  MAP LUT-combining measurement and the requested independent Astra review.
  The review supports a practical stopping point for these small changes; fixed
  timing constraints do not establish an absolute performance ceiling. Retain
  qualified production RTL and established implementation settings unless a
  separately reviewed result justifies a change. Do not restart parked probes,
  start a setting/target sweep or begin a microcoded redesign automatically.

- Keep arithmetic/converter qualification records source-specific. Their
  current integration has fresh combined acceptance; later sources require
  their own qualification before publication.
  Keep bounded shared-ALU or microsequenced-family prototypes isolated, with
  their own source, cycle/behaviour contract, measurements and acceptance;
  do not infer gains from isolated probes or separately handled Vivado work.


- Optimisation includes enabled-FPU area and timing on larger platforms, as
  well as the compact T425 target. Measure unit and integrated effects
  separately; retain instruction availability, cycle counts and FP ownership.
  Dispatch selection and guard/sticky rounding change combinational logic
  only. Actual-source manual proofs validate widths/callers and keep the
  original four-state rounding expression outside hardware. New arithmetic
  source requires fresh full regression and TVS acceptance before publication
  as a qualified review change; older source acceptance does not transfer.


| Decision | Choice |
|---|---|
| CPU harness boot and observation | CPU programs enter through simulation ROM on the native memory interface or real parallel-link boot into internal RAM; setup executes as instructions. On-chip core links remain parallel. Remove preload consumers before deleting their interfaces, then decouple functional retirement from simulation observation. One qualified PR per approved phase. FP ownership indices include startup; payload caps do not renumber them. Public CPU preload and injected-entry ports are removed in PR7. PR9 makes observation optional and retires the superseded synthetic tb_stub; retain mem_ext until its active zero-read compatibility consumers migrate. Production core/public-top observation defaults are zero; trace-consuming simulation fixtures explicitly enable it. BootFromROM is sampled on synchronous reset/START and retained during execution for both CPU and receiver. |
| Direct parallel host link | C012 register/interrupt interface over common-clock core byte lanes; shared reset, held TX, host-read-completion RX ACK and continuous-valid boot replies. Board controls and asynchronous bus adaptation remain external. |
| FPGA comparisons | Routine exact Virtex-6 XC6VLX365T-1FF1156 and generic Cyclone V 5CGXFC7C7F23C8 under Quartus II 13.0sp1; Zynq capacity/Vivado checks are conditional. Use one fixed T425 profile per pair: accurate timing, no FPU, 4 KB RAM and parallel C012 host. Pin baseline inputs and timing scope. Installed family breadth is independent of benchmark breadth; keep historical Artix/Cyclone II identities. See the [comparison policy](docs/maintenance.md#fpga-comparison-policy). |
| Approach | Clean-room, instruction-accurate; documented bus-cycle & link timing; microcode ROMs used only as cross-reference (never in RTL — Inmos IP) |
| Device identity reporting | DEVICE_ID is independently configurable; shared symbolic constants define family allocations and inspected ISPY names. Preserve core/model default 0 and TVS2 default 2. ID selection changes LDDEVID only; it does not emulate a silicon stepping or enable an FPU. Internal microword STEP compatibility remains outside the instruction-FSM contract. Evidence and scope: docs/design/device-identity.md |
| Identity recommendation | Prefer generic T32 0xFFFFFFC4 (-60), conditional on intended bootloader and FPU/toolset qualification. Secondary IDs are allocation maxima: 9 without FPU, 19 with FPU (user choice); these do not claim manufactured J steppings. Keep 2/16 for T425C/T805G reference comparisons and existing defaults pending qualification. See docs/design/device-identity.md. |
| T805 FPU gate and validation | INCLUDE_T805_FPU=0 preserves T425 defaults; enabling it selects T805 instruction exclusions and FP semantics and requires INCLUDE_T800_OPS=1. No DEVICE_PROFILE parameter or hybrid mode. DEVICE_ID remains independent. TVS2 qualifies integer memory effects; TVS1 T805G supplies numerical FP references. CPU/FPU concurrency needs independent fixtures. Contract: docs/design/t805-fpu-plan.md |
| TVS2 host lifecycle | Follow the verified published Brüstle tools: ordinary Reset before each tboldr load; -a substitutes Analyse; normal Peek/Poke do not request Reset. Preserve sequential processor/RAM context and drain Poke before resetting. Real Link Reset captures live Iptr/Wdesc into A/B once on release; cold I/W values are unspecified. Record inspected release and historical capture-version limits in qualification metadata |
| T805 FP state contract | Raw binary32/binary64 tagged stack, blocking CPU-owned memory, retained FP state through reset; constructor zeros are model conventions. Rounding selectors persist through integer operations; FP moves/controls reset RN. Indexed double uses A+8B, correcting ACWG appendix G against section 7.3 and TVS1 T805G. Undefined mismatched stores/unaligned operands reject explicitly. Contract: docs/design/t805-fpu-state.md |
| FPU helper optimisation | Preserve raw results, error/rounding policy and request/completion cycles. Use bounded exact range comparisons and fixed-distance sticky-shift stages for hardware, retaining the original X/Z semantics through simulation-only references excluded by both SYNTHESIS and synthesis translation guards. Keep numerical, binary-helper and four-state checks separate. |
| T805 numerical state | Exact integer implementation of binary32/binary64 arithmetic and conversions; hidden 53-bit NOROUND precision survives movement, sequences and auxiliary saves. Undefined-domain and observed-silicon policies are qualified in docs/design/t805-fpu-numerics.md. Core FSM uses eight bits with StFpuExec=128. |
| T805 FP concurrency | One outstanding numerical job; integer CPU work proceeds after issue, following FP work interlocks. Completion is observed separately and associated with issuing CPU commit. Priority transitions wait for completion, save low FP context on low-to-high, preserve it across high-to-high, and restore on low resumption. Reset/START cancels pending jobs and invalidates auxiliary ownership while retaining architectural FP values. Timing is functional, not cycle-exact. |
| Chip | T425 first; the FPU gate selects the T805 feature set. Qualify instruction semantics, CPU/FPU concurrency, timing and physical interfaces separately; enabling the gate alone does not establish complete T805 compatibility |
| Latch inference | Forbidden: Verilator LATCH diagnostics are fatal even with other nonfatal warnings; every generic synthesis profile explicitly rejects generic and mapped latch cells. Intentional-latch negative controls must fail both Makefile gates. |
| Delayed PR landing | Superseding earlier review-only holds, qualify the combined RAM/pointer/temporary/FPU tree with required tests and external TVS before guarded landing. Keep Vivado mapping unverified and retain the RAM comparison switch. Measure later optimisations separately against landed main. |
| Same-edge timer expiry | Compute the modulo clock/deadline difference before applying the current one-bit tick lookahead. Preserve both sign transitions, the original simulation X/Z fallback, queued TIN literal-plus-one policy and all interrupt guards. Add no architectural state, pipeline or instruction cycle. Qualify source-specific behavior and physical QoR separately. |
| Foreground completion data | Select architectural read data from registered transaction metadata, with a private read-only core-bank view and explicit fast-read overrides. Preserve StFetch/raw prefetch, original bank writes, byte collisions and reset retention. Add no architectural state or transfer cycle. Timer PR27 is landed; bank PR28 remains held. Qualify each new source separately and leave new PRs for review. |
| Private link-bank completion | Assess separately against exact PR #29; keep CPU/boot/DMA byte priority, live/fetch views and all cycles. Publish source-specific qualification for review only. Weigh the Cyclone V gain against extra M10Ks and the small Virtex-6 gain; bank PR #28 stays held. Park the separate prefetch-match probe under the measured 20 ns profile. |
| Quartus tiny link bank | Request ordinary logic on the byte arrays and disable late raw-RAM recognition only on the existing explicit engine instance. Keep global recognition On and preserve sibling user RAM. Both guards are Quartus-only; no cycle, arbitration or public-port change. Revisit the instance scope if larger engine memories are added. Qualify exact source and leave the stacked PR for review. |
| Fixed core-window decode | Preserve every byte in 0x80000020–0x8000006f, exact original simulation X/Z behaviour, all five consumer guards and all cycles. Use source-specific proofs, full qualification and matched two-vendor measurements. Parent constraint tightening is separate from RTL gains; publish for review without automatic merge. |
| RTL language | Verilog-2001 (works with ISE 14.7, Quartus II 13.0sp1, Verilator, Yosys) |
| Generated build output | Verilator model builds live under ignored top-level `obj/<top-or-profile>/`, preserving configuration-specific cache names. Traces/reports remain under `sim/build/`; clean removes both and legacy root `obj_dir*` directories. |
| RTL source structure | Group T425 core, arithmetic, memory, links and wrappers under `rtl/t425/`; independent adaptors in `rtl/adapters/`, simulation tops in `rtl/simulation/`. Keep existing module names and include directory; explicit source inventories govern runners and evidence hashes |
| Same-edge datapath selection | Encode control priority with narrow blocking source IDs, default Hold0 and one final nonblocking destination case. Preserve original write order, reset/hold, old-value sampling and FP task-local ternary capture. IDs add no architectural state or instruction cycle. Keep link-bank priority per byte and storage retained/writeable through control reset; qualify vendor area and timing separately. |
| Pointer selector portability | Extend same-edge selection to Wdesc, MOVE pointers and both priority queue heads/tails without arithmetic/cycle changes. Evaluate matched vendor QoR independently: the XST compact saving is 2,783 LUTs, while Quartus adds 47 LEs. Keep the trade-off explicit for review. |
| Execution temporary selection | Apply same-edge source IDs only to whole-word destinations with unchanged priority, reset/hold and RHS sampling. Keep status bit/whole-word overlap outside this mechanical transformation. Preserve feature defaults and instruction cycles; qualify area and timing per vendor. |

| Portable internal RAM inference | Default to one generic word-wide array with byte write enables; Quartus selects four byte-wide banks using ALTERA_RESERVED_QIS. T425_RAM_BYTE_BANKS forces the bank form for Vivado comparison. Both use separate clocked port processes and unconditional WRITE_FIRST results. Preserve public last-read holding outside storage, unchanged response/collision timing, zero initial contents and retention through control reset. Keep mem_tdp_byte in every mem_core source closure. Verilator inspection uses read-only on-demand peek_word; no loader or hardware read port. Validate Cyclone II mapping separately from Xilinx inference. |
| Compact FPGA integration budget | One T425 plus parallel C012, B008-style reset/Analyse/Error subsystem signals, one host link, internal RAM and no external memory. Preserve T425-equivalent functionality. XC7Z010CLG400 has 17,600 LUTs; the 28K logic-cell label is not a LUT budget. Measure area on this integration separately from the full hardware wrapper. |
| Simulation | Verilator + C++ harness + Python/Make regression runner; DVSIM time-boxed spike only (adopt if it beats the simple runner) |
| Static HDL cache scope | Audited HDL-only fixtures may hash explicit listed sources plus literal include closure; validate Verilator dependencies before publication. Reject unsupported options, symlink lookup and injected native inputs; other fixtures retain conservative repository scope. |
| Generated HDL cache identity | Capture immutable relative HDL trees before outputs exist; fingerprint logical paths/bytes and preserve operand order/include layout. Compile private snapshots under repository scope, validate consumed dependencies and reject original/private mutation or unsupported path-sensitive inputs. Preserve core override bytes and caller timeout policy; identical trees at different locations share executables. |
| Control fixture build reuse | Publish fixed per-mode control/branch/debug executable families under `obj/test-cache/control-bundles`; fingerprint tracked HDL/native/header inputs, recipes and both model/native toolchains. Keep generated archives private, retain all runtime checks and accept eager full-family cold setup for direct class selections. Runtime image/trace paths remain serialised. |
| Routing probe build reuse | Keep stable routing C++ in tracked fixture headers/topology wrappers outside `tb/`; capture only generated boundary HDL and publish final executables through the existing cache. Preserve all routing checks and full-network release policy; hosted inventories distinguish ordinary models from complete control bundles. |
| Hosted harness measurements | Compare sequential cold/restored diagnostic jobs at one head and explicit immutable base, using an exact run-specific archive key. Record selection identity, toolchain, actual executable reuse and archive costs. Routine CI keeps an eight-minute fast tier, explicitly defers managed cache misses to a 45-minute cold tier with the same saved selection, and requires completed coverage in the final quick check; semantic failures never request a cold retry. |
| Hosted cache environment | Retain MAKEFLAGS in conservative cache fingerprints. Pass diagnostic QUICK_ARGS through the environment, preserving the empty MAKEFLAGS used by routine quick checks; a command-line Make override creates incompatible keys. Keep within-pair diagnostic reuse separate from verified routine routing. |
| Hosted HDL package reuse | Cache only completed APT archives under exact image/architecture/implementation keys with weekly refresh. Refresh authenticated indexes, verify package/version/architecture/SHA256 before normal full-recommendation installation, and propagate failures. Setup diagnostics use isolated run/attempt keys and exact cold-key binding; package restoration and executable reuse remain separate measurements. |
| MOVE-word build reuse | Publish one four-executable bundle under `obj/test-cache/move-bundles`, preserving two original model recipes and real-model wake/reset links. Fingerprint original and generated instrumentation, require exact substitution anchors, retain private matching archive/header ABI, and publish only final binaries plus hashes. Keep all 67 runtime launches and serial fixture outputs. |
| Standalone native cache adoption | Defer the protocol-checker cache until complete bounded compiler/linker/dependency identity and measured whole-method benefit justify it. Fresh dependency resolution must detect new header shadows and errors; two source hashes plus driver version or previously consumed dependencies are insufficient. Existing Verilator/model bundles retain their current contracts. |
| Simulator compiler optimisation | Retain current compiler flags after the phase-12 combined `-O3` probe failed to establish a repeatable benefit. Future adoption needs actual effective compile-command evidence, immutable baseline/candidate binaries, matched runtime scope and unchanged validation gates. Equal network maps do not establish cross-run trace equality. |
| Corpus assembler reuse | The CLI and corpus share `tpasm.assemble_file`; keep per-program assembly and every golden/RTL run. Preserve file bytes, listing order, messages and failures. Cache identity queries still run before and after locking; no cross-call identity memoisation. |
| Performance comparison | Preserve matched test IDs/order and scheduler ownership, report observation boundaries and retain slower samples. Added-case intervals and nested fixture/cache/subprocess timings do not justify causal whole-suite speedup or regression claims. An unprofiled gate cannot be decomposed retrospectively. |
| ISPY scheduling | Overlap the five private simulator/client pairs only for the complete three-method module selection; keep unittest methods/results serial and direct/partial selections at their original scope. Preserve full maps, boot assertions and clock/read deadlines. Retained comparisons classify timer, scheduler-write and EOF variation; they do not establish cross-run golden-trace equality or reconstruct the lost historical three records. |
| Harness path contracts | Resolve explicit relative cache directories against the caller working directory and return absolute executable paths. Native batch records use `std::quoted` escaping with literal quoted newlines; preserve standalone argv, fresh DUT/reset semantics and full configuration matrices. |
| CI evidence extraction | Use the pinned artifact action's raw-download mode plus Python ZIP extraction for JSON/report evidence while the upstream extractor emits DEP0005. Retain upstream digest verification, exactly one raw archive, original destination paths and downstream selection/package-identity checks; never suppress deprecation warnings. |
| Hosted action runtimes | Use immutable pins to verified Node.js 24 action releases. Preserve cache keys, artifact names, selected coverage and fail-closed cold routing; run actionlint and verify upstream inputs when updating pins. |
| Regression build reuse | Cache immutable completed test executables by content, effective parameters, flags, environment and toolchain; per-key locks and atomic publication precede concurrency. Keep run files private, execute tests on every hit, and retain all arithmetic timing-mode matrices unless measured redundancy proves a safe reduction. |
| First HW target | Zynq-7010 EBAZ4205; Spartan-3A XC3S700A / Cyclone II ports afterwards; eventual EP2C5-on-TRAM wrapper |
| Published documentation | Harvard author-date references and tracked source errata; self-contained findings and tracked evidence, with no private scratchpad or ignored-log dependencies. Documentation-only commits use strict MkDocs and targeted documentation checks; code/test/build changes retain full gates. |
| Process | Session per phase; this PLAN.md + Hindsight memory as handoff |
| Arithmetic hardware | Small iterative units now (t425_div 32-cycle non-restoring per M5, t425_mul ~34-cycle shift-add) — faithful to the T425's historical throughput, not modern DSP speed; request/done interfaces so Phase 6 can substitute faster blocks without touching the core. Phase 6 must deliver **configurable variants** (area-optimised / balanced / performance-optimised) selectable by parameter |
| Timer ratio (1:64, all modes) | Hi:lo timer ratio must be 64:1 in **every** mode — occam code relies on it. Structural fix: **two 32-bit clocks + 6-bit phase divider** (hi ticks every tick; lo on phase rollover; `sttimer` loads both from A and leaves the phase alone). A single 38-bit counter cannot honour sttimer's dual write — see FINDINGS F4. Phase 7 makes the timer **input-driven**: `clk_i` is the processor clock at any rate (the core assumes nothing about it), `tick_i` is the 1 µs tick. Real silicon derives `tick_i` from `clk_i` in the SoC (default 20:1 = T425-20). Golden keeps a parameterised tick policy so traces stay equivalent |
| Timing modes | Timer policy and instruction timing are independent. Virtual SELF_TICK preserves deterministic instruction-level golden trace grouping. SELF_TICK=0 uses external ticks; resumable timer walks and bounded transport interleaving use independent real-time semantic fixtures. ACCURATE_INSTRUCTION_TIMING selects audited reference costs for a partial instruction set; whole-ISA cycle accuracy remains in progress. Golden need not duplicate elapsed RTL clocks to retain the virtual trace contract |
| Link model (corpus-corrected) | Link channels are **8 rendezvous words** (`#80000000..#8000001C`; idle = `NotProcess.p`, waiting = Wdesc; **Wdesc = Wptr \| priority**, bit 0) that **live inside the link engine** as a small register bank — these addresses are **never routed onto the CPU memory bus**. `in`/`out` decode the **channel operand's value** — `chanNum = (addr - MinInt) >> 2`; `chanNum < 8` → hard path (CPU writes Wdesc into the word via a CPU→engine register port, deschedules, hands `{pri, count, ptr}` to the engine); anything else is the ordinary soft path. **Event (`#80000020`) has a dedicated hardware handshake** — chanNum 8 supports input and ALT without link DMA; Event + scheduler state (`#20..#6F`) live in a small **core register bank**. Data never flows through the CPU: the engine does the DMA (per-channel Count/Pointer/Data regs, per `o.testhardchan`) and is a master on the unified memory interface. Between two cores on one FPGA: **parallel byte lanes** (`valid + data[7:0] + ack` per direction, no headers) — no UARTs. The C011-like block is the **serializer** wrapped around a parallel link |
| Serial receiver majority window | For OVERSAMPLE>=3, sample at HALF-STEP, HALF and HALF+STEP after the synchronised start; retain the single-sample path and default 4/4 positions. Parse the stop bit before an adjacent DATA/ACK start; no extra idle clocks or configuration exclusions. RTL and bit-level golden share this timing contract. |
| ISPY network timer default | The network command uses elapsed processor-clock timer ticks by default; explicit virtual mode remains for instruction-quantum testing. Firmware measures its own 256-byte receive interval; host wall time is only a transport watchdog |
| Sequenced memory response ownership | Request arbitration may select a combinational winner; completion-ready belongs only to the latched pending transfer and granted master. Fetch suppression also requires a matching pending speculative transfer or marked valid buffer; an intent marker alone cannot own a response. Native two-edge request/response timing remains unchanged |
| TVS1 oracle and compatibility | External T425A references remain outside the repo; compare all bytes without masks. Reproduce observed undefined register tails and exceptional results as documented compatibility policy, keeping those choices distinct from architectural guarantees |
| TVS1 repair validation | Separate repair commits with smoke and full regression before each; user authorizes synthesis deferred to the end of this batch |
| ISPY timing investigation | Preserve direct parallel links as the baseline; vary byte latency and timer policy independently. Do not assume the user's approximate 10x speed ratio or change production defaults without evidence |
| ISPY repair validation | Each repair has its own commit after smoke and full regression; synthesis is deferred to the batch end under the user's existing authorization |
| Shift counts outside the specified word range | Counts at least 32 return zero as a project convention; ordinary shifts fill vacated positions with zeros (ACWG 5.3.7) |
| Timer ordering | Queue insertion and expiry use modulo-2^32 order; supported deadline intervals are less than half a timer period |
| Real-time slices | SliceCount advances from tick_i when SELF_TICK=0; virtual SELF_TICK quanta remain available for deterministic trace comparison |
| Real-time timer walks and pumping | SELF_TICK=0 permits high-priority service at failed timer-list comparisons and yields at most four transport issue pulses after full DMA retirement. Final queue updates remain atomic. SELF_TICK=1 retains atomic walks and drain-to-quiescence golden trace ordering; real-time interleaving has independent semantic tests |
| Scheduler timing limits | Accurate clean internal scheduler opcodes use recovered Rev C priority/queue path budgets, calibrated for refill and checked against raw ROM branches. Basic table entries are not universal occupancy; preserve ENDP13 versus recovered11/12 as an unresolved reference-context discrepancy. Native and asynchronous caller timing remain separate; bounded MOVE/timer restoration is measured at resume checkpoints |
| ISPY cyclic discovery | All five topologies require exact full maps with correct ALT State.s, soft-input wake and START polling; earlier ring3 completion used an incorrect offset |
| Simulated host read time | One absolute deadline per ReadLink in nominal processor cycles, including reset edges; partial/zero expiry is a byte count. Separate monotonic wall watchdog guards transport hangs. Negotiated demand reads preserve legacy raw clients; no wall-clock semantic override |
| Functional-block timing selection | Stock algorithm constants are zero: `SHIFT_ALGORITHM=SHIFTER_SERIAL`, `CRC_ALGORITHM=CRC_SERIAL`; barrel/parallel choices are one and remain faster even in accurate instruction timing mode. Serial SHL/SHR takes n+2 clocks, serial CRC takes 35/11 clocks. This supersedes `CYCLE_ACCURATE_SHIFT`. Timer source remains independent. Whole-processor timing accuracy is in progress. Native external-memory latency may remain two clocks; optional phase 8 supplies T425 external-bus timing. Do not pad the native backend merely to reproduce the T425 three-clock external transfer. |
| Timer queue heads at reset | Cold-reset values are unspecified; software initializes heads before enabling alarms. Analyse and start preserve low-page memory (T425 3.8/Table 3.3) |
| Debug halt lifecycle | Analyse includes IN, inhibits new output data reads and preserves issued DMA/offered bytes; halted transport continues independently. Golden architectural stop is distinct from scheduler idle and cannot schedule/fetch until reset/start |
| Debug snapshot interpretation | Error I is final opcode plus two; Analyse retains I/W after instruction control flow. Prefix and branch/scheduler sampling are qualified compatibility policies, not independently confirmed silicon readings; see `docs/reference-errata.md` |

| Current instruction-word stores | Reload unconsumed bytes after an aliasing CPU store; preserve consumed prefixes and one store commit. This enforces project per-byte fetch parity, not measured silicon self-modification timing |
| Offered link outputs | The parallel API has no capture/cancellation indication. Preserve every offered byte through software reset or boot handover until ACK; its old ACK cannot retire a new producer byte. Output valid/data must remain independent of combinational ACK; save only offers still unacknowledged on the producer's stopping edge |
| Parallel receive optimisation | On `experiment/link-transfer-bubbles`, capture a fresh byte and launch its write on one permitted step. ACK remains tied to memory retirement; no extra receive buffering or consume chaining. Retained boot bytes preserve their existing path. |

## Optimisation screening workflow — COMPLETE (2026-10-28)

Uncommitted experiments use source-bound proofs and negative controls, smoke,
explicit affected-consumer tests and one matched V6/C5 physical pair before
full qualification. Reject poor PPA probes without another full regression,
synthesis and TVS campaign. Required production-code commit and final landing
gates remain unchanged; run them once on a worthwhile frozen source, retaining
functional byte identities through documentation/publication changes.

The quick selector ignores uncommitted edits, so the ENDP screen names its three
scheduler/coherence methods explicitly. Scenario and cycle coverage matters
more than method count; broad matrices and unrelated numerical packets are
deferred. The documented commands preserve assertions, timeouts and skip rules.

Virtex-6 remains the actual performance target. Cyclone V checks for adverse
Altera effects against its own fixed baseline, using native resource units.
Parts, fabric grades, timing models and constraints are explicit in maintenance;
raw cross-family Fmax is not a calibrated family comparison. Board and alternate
target research is separate from this optimisation work.

PR23/28 remain held. PR34 is fully qualified but remains a draft because lower
V6 LUT use comes with worse packing and only 5 ps margin. The ENDP research
probe specialises only the early-read `sched_arm` consumer in `t425_core.v`,
retaining general scheduler logic, request ownership, RAM arbitration and
architectural cycles. Candidate `445840f4` passed bounded source/consumer
proofs, smoke and the three-method screen, including exact 36-row baseline
cycle comparison. The completed physical pair saved 625 V6 LUTs but increased
occupied slices by 14.22%, with Fmax 62.613→62.555 MHz. C5 cost 82 ALMs for
41.79→42.91 MHz, still failing 50 MHz. Park this source uncommitted; full
qualification was deliberately not run. See the screening example in
`docs/verification.md` for scope and limitations.

The separate default-geometry store/prefetch comparison (`b2c16158`) also passed
bounded proofs, 372 smoke tests and four focused methods (79.208 s), preserving
all 36 baseline alias rows. Park it uncommitted: V6 LUTs fell 510, but occupied
slices rose 5.92% and Fmax fell 62.613→62.523 MHz; C5 grew 26 ALMs and fell
41.79→40.63 MHz. This is an adverse Altera effect, not a portable win. RAM
inference remains unchanged. Full qualification was deliberately not run.

The independent B-register restore-source screen (`5e3ba45a`) is also parked.
Only `StSnpRstN`/save slot 3 gained a known-owned-bank operand selecting
`completion_core_rdata`; other or unknown ownership kept `body_rdata`.
The local consuming-edge proof passed both hardware views and four abstract
negative witnesses, plus 694 finite checks/436 X/Z cases. Smoke passed 372;
three focused methods passed 58 scenarios in 76.887 s, with all 24 saved-MOVE
checkpoint outputs byte-identical to baseline. V6 saved 249 LUTs but occupied
19.02% more slices at 62.566 MHz, versus 62.613 MHz. C5 added 67 ALMs with
41.78 MHz versus 41.79 MHz. RAM inference and existing warning classes remain
unchanged. No full qualification or production code PR is justified by this
pair. Preserve all three independent sources and their original evidence.

The early private scheduler-bank tap screen is complete and parked. Core
`273664c8` removed only command permission from the private completion-address
selector, retaining busy/reset/write/state/window checks and all real request
ownership. Compositional bank/sequencer/guarded-consumer proofs and the
53-scenario focused screen passed, but V6 occupied slices rose 13.82% at
62.520 MHz and C5 fell 41.79→39.36 MHz (−5.81%) for six fewer ALMs. Keep this
source uncommitted; no full qualification or code PR is justified. See
`docs/verification.md` for the evidence scope.

The unchanged-netlist MAP register-duplication comparison is complete. Both
explicit off/on roles reused the same accepted NGC, with fresh NGDBuild and
unchanged V6 part, 16 ns, cost 3 and effort. Off reproduced 24,877 LUTs,
7,431 slices and 15.971 ns (62.613 MHz). On added 13 registers and 239 LUTs,
used 7,469 slices and reached 15.929 ns (62.779 MHz), with zero timing errors.
The PSR confirms actual replication and global/logic optimisation and retiming
off. The 42 ps single-point improvement (+0.264% Fmax) costs 0.96% more LUTs
and 0.51% more occupied slices. Retain this as an optional experiment; keep
the established implementation settings. No repeatability, board closure,
frequency ceiling, enabled-FPU or new C5 result is established. No XST or RTL
changed, and this result must not be combined with rejected bank-tap source.

The final isolated MAP `-lc auto` screen is complete. It reused the completed
explicit-duplication-off control and unchanged accepted NGC, part, 16 ns,
cost 3 and all other settings. All four stages and the container exited zero,
with no timing errors. Auto uses 24,652 LUTs, 7,438 slices and 5,570 flip-flops,
with 15.949 ns (62.700 MHz) and 51 ps margin. Against the control it saves
225 LUTs (0.90%), adds seven slices and 99 AND/OR register sites, and improves
the period by 22 ps (+0.138% Fmax). Dual-output LUTs rise from 3,316 to 3,515.
This marginal single-fit result leaves established settings unchanged; no
RTL, enabled-FPU or C5 result changes.

The requested independent Astra review agrees with ending this incremental
campaign after the final screen. Recent local rewrites and physical settings
show diminishing returns and competing critical paths. This is a practical
stopping point, not a proven absolute frequency ceiling: the fits were driven
towards 16 ns, and external I/O remains unbudgeted. Retain production core
`53cdd4b2`, the qualified FPU integration and the established implementation
profile. Keep rejected probes parked; PRs #23, #28 and #34 are closed without
merging, as recorded below. No further
RTL probe, physical-setting combination, tighter-clock or seed sweep is
scheduled. Microcoding or pipeline/cycle redesign requires a separate decision.

The separate CPU RAM address priority-mux proposal remains unimplemented and
has low expected area leverage in the 4 KB profile, where only ten address
bits survive. Board/alternate-target work remains separate.

## Repository close-out — COMPLETE (2026-10-28)

The three remaining optimisation PRs are closed without merging after
independent disposition review:

- [PR #23](https://github.com/philpem/veriputer/pull/23): the current-platform
  rebase increases V6 LUTs for a marginal clock point and reduces C5 Fmax.
- [PR #28](https://github.com/philpem/veriputer/pull/28): the qualified bank
  result belongs to the older timer parent; its vendor trade-off does not
  establish a gain on the current completion/read implementation.
- [PR #34](https://github.com/philpem/veriputer/pull/34): full regression,
  synthesis and all five TVS suites passed, but the measured slice/clock
  trade-off does not justify adoption.

Their immutable source-specific records and PR histories remain available.
This closure supersedes earlier held/draft status entries, preserving those
entries as historical decisions. No open issues required closure. Obsolete
branch refs were archived before removal; existing research worktrees,
uncommitted files and measurement evidence were retained. The original dirty
user checkout and its branch remain separate from the clean main checkout.
Production RTL and implementation defaults are unchanged.

**Next pass: planning only.** Prepare and review the scope, priorities,
deliverables and validation strategy for code review, cleanup and documentation
before starting changes. No cleanup implementation, documentation overhaul,
new optimisation or architectural redesign is scheduled by this close-out.

## Current FPU integration — COMPLETE: qualified implementation (2026-10-28)

PR29–32 are merged at `629d9f4176ba956f93adfc30aab7d1f6bf527f61`;
hosted CI run 40676956376 passed. This integration adds the exact PR24
arithmetic and PR25 converter modules and their thirteen optional manual
fixtures. The qualified PR32 core remains byte-identical (`53cdd4b2`).
PR23 and PR28 remain held; the extra selectors and serial pruning are excluded.

Fresh source-specific acceptance passed 372 smoke tests, 1,013 full tests
without skips, all nineteen synthesis profiles and five complete TVS suites.
TVS1 passed 54 stock, 54 fast and 481 T805G cases, including all 432 FP
schemas and 1,819,648 FP input packets. Ordered TVS2 passed 690 snapshots
per identity. Final verification checked all 531 functional inputs, 3,929
corpus files, actual simulator binaries/configurations, complete consumption
and raw byte-exact unmasked outputs. Fresh proof inputs and runners are
separately frozen (71 and ten). The raw capture remains `629d9f4` with
`source_dirty=true`; later merge ancestry does not relabel that capture.
Record: `docs/investigations/fpu-current-integration-qualification.json`.

The current selector probe remains held: V6 adds 587 LUTs for only a 0.088%
clock point, while C5 saves 152 ALMs but falls 41.79→39.63 MHz. That source
has bounded proofs/eight focused tests but no new full TVS acceptance.
Its record and original historical qualification remain separate. Current
FPU-enabled V6/C5 physical performance is unmeasured. Retained PR32 FPU0
physical references are hardware-equivalent only; historical unit/Artix
figures are not additive or current-platform gains.

The FPU integration landed through PR33 at main `4c35fc31`, with exact qualified
tree identity. PR and post-merge hosted CI passed. PR24/25 are superseded and
PR26's useful policy is integrated; PR23/28 stay held.

The separate Boolean `sec_routes` experiment completed its own full qualification
and is published as draft PR34. Its mixed packing/clock result does not justify
merging it. Do not transfer this FPU run's acceptance to another source.

The later ENDP eligibility screen is parked; its source, limits and physical
results are recorded above and in `docs/verification.md`. The independent
store/prefetch and scheduler B-register response screens are also parked.
The bank-tap screen above is now parked; the unchanged-netlist MAP profile
comparison above is complete. The final isolated LUT-combining measurement
and Astra stopping-point review close this incremental campaign; no further
probe is scheduled. Report-only C5 detail from
PR34 remains a structural observation, not an exact source-assignment or
reachability proof for another candidate.

## 3. Reference corpus

Local (git-ignored, `scripts/fetch_docs.sh`):
- `docs/external/tis-acwg.pdf` — *Transputer Instruction Set: A Compiler Writer's Guide* (primary ISA reference)
- `docs/external/tis-sum.pdf`, `appendix.html` — ISA summary/appendix
- `docs/external/t425.pdf`, `t805.pdf`, `c011.pdf`, `c012.pdf` — datasheets
- `docs/external/tn29.pdf` — TRAM spec (pinout verified: 4×LinkIn/Out, notError, Reset, Analyse, ClockIn 5MHz, LinkSpeed{A,B}; **no procClockOut**)
- `docs/external/t414b.occ` — T414 high-level microcode (occam) — literal CPU semantics
- `docs/external/ucode.zip` + t425c/t805d ROMs — microcode dumps (cross-reference only)

Web references:
- JServer / transputer emulator site (Gavin Crate): https://sites.google.com/site/transputeremulator/ — **T425 microcode listings and explanations**
- T42 — Transputer in FPGA (Mielke/Zabel/Bruestle): open VHDL T425; TVS verification methodology (54 instructions × thousands of samples vs real silicon)
- TPCORE/TPCORE2 (Tokyo Metropolitan University): FPGA T425 papers
- github.com/nanochess/transputer — T805 emulator + assembler (golden-model cross-check)
- github.com/devzendo/transputer-emulator (Apache-2.0) — golden-model cross-check
- github.com/devzendo/transputer-macro-assembler — validated encoding tables
- github.com/pahihu/t4 — runs the Inmos Occam 2 Toolset (toolchain path)
- github.com/dg1vs/Transputer-TRAM-TangNano — T805+4 links in a 20K-LUT Gowin part (resource proof)

## 4. Current architecture

The implementation is described in `docs/architecture.md`. RTL is grouped into
`rtl/t425/core/`, `arithmetic/`, `memory/`, `links/` and `wrappers/`; independent
adaptors and simulation tops live in `rtl/adapters/` and `rtl/simulation/`.
Headers and the FuseSoC descriptor remain in `rtl/t425/`.
`scripts/rtl_sources.py` supplies explicit inventories for runners, tests and
source evidence. `t425_core` directly decodes instructions, maintains the A/B/C
stack and scheduler state, and uses configurable arithmetic units.

`mem_core` holds parameterized user RAM (1024 words by default). CPU data
uses port A; instruction fetch and engine DMA share port B with engine
priority. Conflicting mixed-port writes retry behind CPU data accesses.
The reserved low page is register storage: eight link words in `link_engine`
and Event/scheduler words in `core_regs`, not user RAM. External accesses use
`mem_arb` and a selected backend. Hardware defaults to the native request/ready
interface; the legacy `mem_ext` zero-read stub remains an explicit simulation
option. `t425_memory_top` attaches configuration, pin timing, refresh and DMA
through that native interface. Physical board qualification remains open.

Four independent parallel byte lanes carry valid/data/ACK. `link_serial`
provides physical bit framing. Boot control bytes mean 0=poke, 1=peek,
greater than 1=count-load. BootFromROM executes external ROM, through a native
backend or the attached controller. CPU commands have one outstanding token
and consume replies only after completion. An offered output byte is
irrevocable until ACK because the parallel interface has no cancellation.
Analyse inhibits new output data reads; input and issued transfers can retire
after CPU halt. Architectural debug stop is distinct from scheduler idle.

`t425_hw` omits trace fanout; CPU loading uses genuine boot paths. Board
clock/reset conditioning, serial pin integration and physical memory timing
require board qualification.
External tick operation uses a board-supplied microsecond tick; SELF_TICK
is retained for deterministic virtual-time tests. FPGA checks presently
establish pre-ABC BRAM mapping only. Historical multi-core LE/LUT budgets
are planning targets, not measured device-fit or timing results.

## 5. Phase history and deferred roadmap

The checkpoints below describe their recorded revisions. The final repair
handoff at the end of this file defines current validation and next work.

**Phase 0+1 — Foundations & verification infrastructure (merged, ~2–3 wks) — IN PROGRESS**
- Repo skeleton, .gitignore, PLAN.md (this file), git init ✅ (commit 6f888b5)
- Toolchain inventory; Verilator 5.032 + gtkwave installed ✅
- `scripts/fetch_docs.sh` reference corpus + t414b.occ (T414 high-level microcode) ✅
- `tools/tp_isa.py` — encoding/decoding tables, validated vs devzendo vectors ✅
- `tools/tpasm.py` — two-pass assembler (labels, jump-offset convergence, .org/.word/.byte) ✅
- `tools/golden.py` — Python ISA model v0 (direct ops + core secondary set) ✅
- `rtl/t425/` — **2a core**: t425_core.v (fetch/decode/exec FSM, all 13 direct ops,
  pfix/nfix machinery, word-crossing prefix chains, call pushes, error halt),
  t425_ram.v (1K×32 on-chip RAM + load port), t425_top.v ✅
- Verilator harness (tb_t425.cpp: image load, commit-trace + write-channel
  collection, max-instructions stop, FST waves) ✅
- Trace-diff: run_sim.py t425 mode (golden_trace.py as oracle) ✅
- **2a corpus green**: smoke_direct (all 13 direct ops, both cj paths), prefixes
  (deep pfix/nfix chains incl. 0x80000000 + overflow-flag case), calls (nested
  pushes) — 26 tests total ✅
- Yosys synthesizability gate: `make synth-check` + CI job (needs yosys install) ⏳
- **2a complete** (commits db41241..da9c865): core + corpus trace-equivalent; Yosys gate green; docs site live
- **2b tranche 1 complete:** opr dispatch + 38 single-cycle secondary ops (ALU, checks, flags, 64-bit long ops, ret) trace-equivalent; corpus sec_alu/sec_checks/sec_long
- **2b tranche 2 (next):** div/rem/ldiv via iterative dividers (combinational divider hangs yosys - and is wrong for EP2C5), move (block-copy FSM), norm, lb/sb byte lanes; then occam toolchain + DVSIM spike
- **Exit gate:** `make test` green with the 2a core trace-diffed against golden.py on a direct-op corpus.
- **Build systems:** DVSIM/FuseSoC deferred - the Make+Python harness is fine at this scale (user decision). FuseSoC: pip is PEP-668-blocked (venv at ~/.local/opt/fs-venv works, fusesoc 2.4.7) but edalize's yosys backend crashed on defaults in the smoke test. core/t425.core kept in-repo for later IP packaging; revisit at Phase 6 multi-core.
- **Style:** RTL follows the LowRISC Verilog style guide's Verilog-2001-compatible subset (docs/maintenance.md documents the SV-only deviations). CI now runs the full `make test` regression.

**Phase 2 — Integer core (4–6 wks):** 2a boot/fetch/decode + on-chip RAM → 2b ALU/stack ops (per-instruction data sweeps vs golden) → 2c memory ops + external bus FSM → 2d jumps/calls/error/breakpoint semantics. **Gate: full integer ISA trace-equivalent.**

**Phase 3 — Scheduler & concurrency (3–5 wks):** startp/endp/runp/stopp, priorities, timers, ALT, preemption. Spec model + dual-emulator diffing before RTL. **Gate: deterministic multi-process occam trace-equivalent.**

**Phase 3d — Timer ratio 1:64: COMPLETE.** Two 32-bit clocks + 6-bit phase
divider in golden **and** RTL (see the §2 decision row and FINDINGS F4 for
why the 38-bit single counter was rejected): `_tick_clocks` / `phase_r`
advance every quantum, lo increments on rollover, `sttimer` loads both
clocks from A. All per-priority views (`ldtimer`/`tin`/fire-checks) read
the registered clock of the process's own priority. Timer corpus retimed
for the lo domain (tin_wait 760, alt_timer 1400 steps); hi-pri
tin_preempt unchanged (1 tick/instruction). RTL gotchas that bit: the
StIdle tick block must ALSO roll `clk1_r` on `phase_r == 63` (the idle
loop is the only thing advancing time while descheduled), and the
boundary fire checks use `clk1_eff = clk1_r + (phase == 63 & pulse)` —
the in-flight-tick convention, per-priority.
**Gate: 1:64 ratio observable in traces; timer corpus green — 38/38.**

**Phase 4 — Channels & links (4a–4d):**
- **4a Channel semantics (memory channels):** COMPLETE (Phase 4a, this
  tree): golden `_op_in/_op_out/_op_outword/_op_outbyte/_op_enbc/_op_disc/
  _op_resetch` per t414b.occ 998-1085 (park via SaveRegsPendingSoftIO:
  chan:=Wdesc, Wptr-1:=Iptr, Wptr-3:=C, GotoSNP — NO State.s write;
  second-arrival copy + Run(peer); output ALT interlock
  Enabling/Waiting/Ready; outword/outbyte park datum at Wptr[0]);
  RTL states StChanW/StIo2/StPark/StChCopy/StChRun/StEnbc2/StDisc2/
  StDisc3/StRst2 with hard-channel guard (operand <8 → StError, 4b);
  Run dispatch reuses the runp pattern (enqueue/preempt StSaveW/idle
  StActR); boot_iptr_i port replaces the ENTRY_IPTR param (harness
  --entry works for both models); corpus tests/channels/ 8 files
  (rendezvous both orders + firsts, outword/outbyte, ALT deferred copy,
  resetch) all trace-equivalent. 62/62 green. dist timer-half was 3c;
  channel-guard enbc/disc/altwt wake order covered by the corpus.
  **Gate: channel corpus trace-equivalent — MET (8 files, 20 prior
  subtests still green).**
- **4b Hard channels + link engine + parallel link — COMPLETE:** golden hard
  path + `LinkEngine` (55410b3); RTL `link_engine.v` (8 hard channels,
  Count/Pointer/Data regs, second RAM port, 4×6 flat parallel-link ports) +
  `t425_core` hard states + boundary pump (c583e4a); two-core SoC
  `soc2.v` (t425_top ×2, Link1↔Link2 cross-wire, zero glue; other lanes
  tied off) with `tb_soc2.cpp` + `golden_trace2.py` two-core co-sim
  (00832c1). Cross-core engine race fixed (committed-byte lane `ch_ov` +
  ack sampled every clock).
  **Gate: MET — single-core engine loopback (hard_loopback 32 records) and
  two-core exchange (core0/core1 15 records each, trace-equivalent, payload
  0x11223344/0x55667788 visible); 80/80 green, synth OK.**
- **4c Serial serializer (link_serial) — COMPLETE (d56f47b):** parallel_link
  ↔ bit-serial Inmos link per t425.pdf §7: quiescent LOW, DATA =
  start(1)+marker(1)+8 bits LSB-first+stop(0), ACK = start(1)+marker(0)+stop(0);
  parameterised `CLKS_PER_BIT`/`OVERSAMPLE` from a reference clock; oversampled
  receiver + per-token resync. Bit-level golden (tools/serial_link.py) diffed
  cycle-for-cycle vs RTL; pin loopback + hostile peer; oversample/bitrate swept
  over (4,4),(4,2),(8,4),(8,8),(10,10),(16,8),(16,16),(40,8) incl. 40 MHz/10 Mbit/s.
  **Gate: MET — protocol-conformance corpus green (7 link_serial tests); 87/87
  green, synth OK. Polarity corrected to datasheet (FINDINGS F10: the initial
  brief stated it inverted; not a blanket inversion — marker and data bits are
  shared, only idle/start/stop flip).**
- **4c adversarial repair P2: adjacent serial DATA/ACK — done:**
  `rtl/t425/links/link_serial.v` now centres the three-sample window on each
  bit rather than starting near the centre. `OVERSAMPLE=3` previously completed
  its stop-bit sampling on or after an adjacent start edge, losing that token
  and leaving an outgoing byte waiting for its ACK. The counter's first-sample
  value is now `HALF-STEP-1` for majority sampling; default `4/4` positions and
  the single-sample path are unchanged. `tools/serial_link.py` uses the same
  corrected schedule. The wire framing remains T425 datasheet section 7.
  `tests/test_link_serial.py` adds adjacent DATA/ACK and ACK/DATA pairs at every
  reference-clock offset within each bit period, four payload patterns,
  held receive backpressure, exact byte/TX-ACK/output-frame assertions and
  cycle-by-cycle golden comparison across 17 configurations. It also checks
  one-clock payload glitches and extends ordinary hostile-peer/round-trip and
  pin-loopback coverage to `6/3` and `12/3`.
  **Focused evidence:** the immutable original RTL fails all 144 adjacent cases
  for `6/3` and `12/3` on independent byte/ACK assertions; the repaired serial
  suite passes all 14 tests in 100.343 seconds. Architecture and verification
  prose describe the corrected sampling window. No silicon erratum is asserted.
  **Final gates:** 370 smoke tests and the full `make test` suite passed
  (1,003 tests in 3,199.433 seconds, 12 host-tool skips). The four skipped
  Yosys-dependent checks passed separately in the project container; the other
  eight require the optional D7205A occam toolchain. All 19 `make synth-check`
  profiles passed using Yosys 0.52 in that container, as did a direct `6/3`
  serial synthesis with latch rejection. Independent review, strict MkDocs
  and staged diff checks passed. Original baseline: `e9d8ff4`.
  **Next:** review the PR for `fix/serial-adjacent-ack` against `main`, inspect
  hosted checks and land it separately from the re-arm ACK repair. Both patches
  apply together cleanly; keep their implementation and evidence in separate
  commits and PRs.
- **4d Boot-from-link + occam end-to-end — COMPLETE (efd0048, c68fc11, e59986f):**
  engine-side boot receiver (`link_boot`): control byte >1 = count → load N bytes
  at MemStart, start low-pri at MemStart with C = the winning link's
  input-channel word (`boot_c` = 0x80000010+4*link, F12), workspace above the
  code; 0 = poke (4+4 LE), 1 = peek (4 LE addr, reply LE on the same link's
  output). Any of the 4 links may boot; a **first-arrival commit** across the
  link ports (lowest-index tie-break) matches the original part — non-winning
  links' bytes are retained unacked until a normal input consumes them
  (t425.pdf §3.5). RTL holds the core in StFetch and adopts the engine-computed
  Wptr; `link_port` ×4 + one central `link_boot`. Block-level host peer
  (`tb_boot`) plus top-level serial integration (real `link_serial` on Link0,
  `tb_boot_serial`). Landed queue-pointer stores stlf/sthf/sthb/stlb (F18: they
  are queue front/back pointer stores, not FP-register stores) + fptesterr, and
  fixed a latent `lend` bug (F16). **Gate MET:** real occam `compute.btl`
  (2310 B) booted over the bit-serial link — 11231 commit records RTL == golden,
  final RAM 354 non-zero words / 0 diffs, all 8 results correct; pahihu t4
  emulator register/queue cross-check exact (emulator MemStart 0x80000048 vs
  datasheet 0x80000070, F17; memory diff is RTL-vs-golden as the emulator has no
  non-interactive dump). VIRTUAL.IN% is a linker-supplied library routine
  resolved by ilink — no decoder change (pinned by tests/test_occam_virtual.py).

- **4b/4d cross-core link boot (test-only coverage):** core0 (RAM-loaded) sends
  core1's bootstrap stream over the existing soc2 Link1↔Link2 cross-wire;
  core1 starts in link-boot mode and its engine boot receiver loads and runs
  it. `soc2.v` gained `boot0_en_i`/`boot1_en_i` (wired to each core, both 0 in
  the exchange test so its trace is unchanged); `tb_soc2.cpp --boot-core1`;
  corpus `tests/channels/soc2_boot/` (core0 sender + `data`-appended stream,
  core1 payload); golden `tools/golden_trace_soc2_boot.py` (sink acks each
  byte, feeds a `BootReceiver` on link 2, asserts the crossed stream equals
  core1's image). `tests/test_soc2_boot.py`: 13 core0 / 7 core1 records,
  trace-equivalent.

**Phase 5 — C011/C012 link-adapter clone (COMPLETE, ff493cd; sim-verified, no board):**
`link_serial` wrapped with both adapter front ends, per c011.pdf/c012.pdf:
**Mode 1** peripheral (`c011_mode1.v` — I0-7/IValid/IAck input port +
Q0-7/QValid/QAck output port handshakes); **Mode 2** bus (`c011_mode2.v` —
memory-mapped 4-register file: input/output data + input/output status, with
data-present/output-ready flags + interrupt-enable, InputInt/OutputInt),
combined in `c011_serial.v` (`parameter MODE=1|2`); `c012.v` = Mode 2 pin
wrapper (C012 ≡ C011 Mode 2). Mode/link-speed are elaboration parameters
(mode must not change dynamically, c011.pdf §3.4); runtime mode switching is a
deliberate stretch goal, deferred. Cycle-accurate golden `tools/c011.py` +
per-front-end replay + Mode 1 ↔ Mode 2 round-trip over real serial pins.
**Gate MET: datasheet behaviours reproduced in sim — 119/119 green, synth OK.**

**Phase 6 — Options (open):** a) T805 FPU (behavioral, documented quirks);
b) multi-core SoC productisation (N cores + synthetic links + host-link
boot — 4b de-risks this); c) performance track (pipelining, wider fetch,
faster links, faster arithmetic variants; trace-equivalence invariant);
d) optional microcode-fidelity research.
**Phase 6 work in progress (post-review):** the memory-interface refactor —
native single-outstanding `mem_req`/`mem_ready` core↔backend contract (D1),
internal Fast RAM as an address-decoded **2-cycle block RAM** (the real M6
fix), parameterised `INT_RAM_WORDS` (default 1024 words = 4KB), the reserved low page as
**registers never on the bus** (link words in `link_engine`, Event + scheduler
state in a core bank; CPU→engine and engine→core ports), and a **unified
arbitrated port** with CPU/prefetch priority over
link DMA (so the engine can DMA to any memory) — see §4.1. Replaces the
rejected falling-edge half-clock read.

**Phase 6 ISA completeness (T425 parity):** all documented T425 secondaries
are implemented, plus the extra register-test instructions
(`testlds/lde/ldd`, `teststs/ste/std`, `testhardchan`) and the debugger group
(`break`, `j0` breakpoint, `clrj0/setj0/testj0break`, timer enable/disable) —
the test/register-test group sits behind the `INCLUDE_TEST_OPS` parameter
(default on; off = not decoded, never silently mis-executed). The ACWG
"additional instructions on IMS T800" main-processor group — `dup`, `wsubdb`,
`move2dinit/all/nonzero/zero`, `crcword/crcbyte`, `bitcnt/bitrevword/
bitrevnbits` — is gated by a new `INCLUDE_T800_OPS` parameter **default 0/off**
(user decision; per-file corpus opt-in via `; t800=1`). Status: the whole
group is implemented + trace-diffed (golden + RTL) — the ALU/CRC/bit half and
the `move2d*` half (fully interruptible/resumable, per-byte preemption, 3-word
per-priority parameter workspace in the reserved low page; FINDINGS F32/F33).
**T425 documented-ISA parity is complete.** `start` (#1FF) is now implemented
(golden + RTL, Phase 7f): its effect is the RESET/BOOT sequence — timer alarms
off, timeslice cleared, the link-boot receiver re-armed, then a BootFromROM
jump (ROM entry `#7FFFFFFC`, W = MemStart, low priority) or a wait for a link
bootstrap; it does NOT clear RAM or the low-page register banks. The core reuses
its single reset block via a one-cycle `start_rst_r` pulse that ORs into the
reset condition; `t425_top` routes `start_rst_o` to `link_boot`'s
`boot_rearm_i`. The golden `_op_start` mirrors the reset state and continues at
the construction entry (see FINDINGS F31/F40). Encoding pinned by
`test_start_memory_code`; trace-diffed by `tests/asm/sec_start.asm`.

**Phase 7 — Core service pins, hardware event channel, integration testing
(complete — see NEXT at end):** close the core semantic gaps so the T425's system-service and
event pins behave as the datasheet describes. The pin inventory and extraction
are in `docs/design/phase7-pins.md`. Scope:

- **Reset/Analyse** — DONE: `analyse_i` input; halts at the
  next descheduling point (`out/outbyte/outword/taltwt/tin/stoperr/altwt/j/
  lend/endp/startp`); `testpranal` reports analysed-vs-reset; reset clears
  `Error`/`HaltOnError`/`EnableJ0Break` unless `Analyse` is asserted. Post-halt
  `Iptr` reading and the two-boundary halt check are in FINDINGS F38.
- **Error/ErrorIn/HaltOnError** — DONE: `errorin_i` input; `errorpin_o` =
  `ErrorFlag | ErrorIn` (ErrorFlag not cleared by reset); the HaltOnError halt
  fires only on a 0->1 `Error` rise while `HaltOnError` is set.
- **BootFromROM**: an input selecting the ROM entry (`#7FFFFFFC`, W=MemStart,
  low priority) over link boot. The execute-in-place ROM access and the
  configuration scan are Phase 8. **Done** (core select: `bootfromrom_i` sets
  the reset fetch address and workspace; `tests/test_bootfromrom.py`).
- **Hardware event channel** — DONE: `eventreq_i`/`eventack_o`/
  `eventwaiting_o` for an `in` on the event channel (`#80000020` = hc 8),
  not for `enbc`; one user at a time; `EventAck` low at reset and following
  `EventReq` low. Golden + RTL conventions, the `out`-undefined routing and
  the reset ignore-until-low rule are in FINDINGS F39. Tests:
  `tests/test_event_channel_golden.py` (park/wake/ack/enbc),
  `tests/test_event_pins.py` + `tests/pins/event_pins.asm` (pin handshake),
  trace corpus `tests/asm/sec_event.asm` (`; eventreq=1`).
- **Real-time timer and tick architecture** — DONE (commit 9c47a05): `clk_i` is the processor clock at
  any rate and the core assumes nothing about it; `tick_i` is the 1 µs timer
  tick (high-priority clock each tick, low-priority clock every 64th through
  the phase divider). The core drives `tmr_step_o` on each quantum event
  (commit, per-byte move/2D step, process-running idle); the corpus ties
  `tick_i` to `tmr_step_o`, and the SoC divides `clk_i` by the speed grade.
  Default 20:1 (T425-20), testable at 25:1/30:1.
- **Simulation SoC** (`t425_soc.v`): core + internal RAM + link pins + the
  service/event pins, no PLL. **Deferred:** `t425_top` already serves as the
  sim top (it carries the service/event pins and the link lanes); a dedicated
  `t425_soc.v` adds little until the FPGA SoC (Phase 8).
- **Integration testing**: add `INMOS-ispy` as a submodule and a wrapper that
  connects its link transport to Verilator, so a network of transputer cores
  exchanges messages over links in simulation. FTEST is deferred pending a
  value assessment.
  **Step 1 done:** `tb/tb_ispy.cpp` exposes the core's Link0 parallel byte lane
  over an AF_UNIX socket; `tb/verilatorlink.c` is the ispy LINK-API drop-in;
  `tests/test_ispy_transport.py` boots a program and does a poke/peek
  round-trip over the socket. **`start` (#1FF) implemented** (golden + RTL,
  `tests/asm/sec_start.asm`) so a second-stage loader can reset the core and
  re-arm the link-boot receiver over the link. ISPY's `check` now identifies
  the core as T32 and loads TYPE32.
  **Blocker (FINDINGS F41) — FIXED:** the Inmos boot loader sets its workspace
  to `MemStart-20 = 0x8000005C` (inside the reserved low page) and
  hard-channel-`in`s the load parameters to `0x80000060`; engine DMA writes to
  that page went to `mem_bram` while the CPU read `core_regs`, so the loader
  read a zero code length and parked. `link_engine`'s transport FSM now decodes
  `#00..#1C`/`#20..#6F` and answers them from the link-word/`core_regs` banks.
  ispy `check` now reports **T425a-255, 32.0M, link 0 = HOST** and loads the
  ispyload stage. **Blocker (FINDINGS F43) — FIXED:** `link_port`'s one-byte RX
  buffer (`i_rdy`) survived the `start` (0x1FF) boot re-arm: a wire byte latched
  while the port was idle was delivered twice — once as the bootstrap control
  byte and again as the first byte of the next hard-channel `in`, corrupting the
  stage-2 parameter block. `link_port` now clears `i_rdy` while `boot_active_i`
  is high (the boot block owns the lane and re-reads the byte). RTL-only (the
  golden's boot receiver and `HardChan` are separate objects, so the golden never
  had the bug). Regression: `tests/test_ispy_transport.py::
  test_boot_rearm_drops_stale_rx_byte` (+ `tests/ispy/reboot_p1.asm`/
  `reboot_p2.asm`), verified red without the fix. ISPY `check` now completes all
  three link probes and prints `Matching network to template`; it then segfaults
  in its own network-matching code (host-side, past the link-probe stage).
  Next: the routed two-core network, and the ISPY post-probe segfault (check.c).
  **Step 2 done (milestone 3): routed two-node network.** `rtl/t425/ispy2.v`
  wraps two `t425_top`: node0.Link0 is brought out to the host socket and
  node0.Link1 cross-wired to node1.Link1 (node1 link-boots from node0's probe
  bootstrap over the network link, no RAM image). Harness `tb/tb_ispy2.cpp`
  reuses the `tb_ispy.cpp` socket protocol / lane handshake / trace+mirror,
  resetting both cores together (timer heads in each) and recording a per-core
  commit trace. `scripts/run_sim.py --top ispy2` builds it;
  `tests/test_ispy2_network.py` runs INMOS-ispy `check -x -i` and asserts both
  nodes appear with the link occupied. `check` output (rc=0):
  `0 T425a-255 32.0M 0 [ HOST 1:1 ... ... ]` and
  `1 T425a-255 432k 1 [ ... 0:1 ... ... ]`. `ispy2` added to `make lint`
  (-Wall, 0 warnings) and `make synth-check`. Next: the ISPY post-probe
   segfault under template matching (check.c, host-side, when `-x` is omitted) —
   not required for network discovery.
   **Step 3 done: parameterised topology regression harness.** `rtl/t425/ispy_net.v`
   is one wrapper parameterised by `TOPOLOGY` (integer code) + `NODES`: it
   instantiates 1..3 `t425_top`, wires node0.Link0 to the host ports and the
   remaining links per a top table (`single`, `line`, `ring`, `ring3`, `all`),
   and ties off unused lanes; nodes beyond `NODES` are not elaborated but their
   observation ports are still driven (constant 0). `tb/tb_ispy_net.cpp` mirrors
   `tb_ispy2.cpp` over three nodes (per-node `--trace-out{,2,3}` /
   `--mem-out{,2,3}`). `scripts/run_sim.py --top ispy_net --topology <name>`
   maps the name to `-GTOPOLOGY`/`-GNODES` and builds into a distinct
   `obj_dir_ispy_net_<name>`. `tests/test_ispy_topologies.py` builds each model,
   runs `check -x -i`, and asserts the final map. **`single` and `line` fully
   discover** (`0 … [ HOST ... ... ... ]`; `0 … [ HOST 1:1 ... ... ]` +
   `1 … [ ... 0:1 ... ... ]`). **`ring`/`ring3`/`all` remain incomplete**. Their tests assert
   a stable root and unsuccessful discovery, retaining `EXPECTED_FULL` for
   future exact-map acceptance. The cause remains unassigned (FINDINGS F60).
   Earlier full ring3 maps used the incorrect hard ALT State.s offset.
   `ispy_net` was added to
    `make lint` (-Wall via ring3, 0 warnings).
   **Blocker (FINDINGS F44) — FIXED:** a byte retained unacked on a losing link
   was handed to `link_port`'s RX buffer and then dropped by the `start`
   re-arm, so the still-valid wire byte was re-read as a bootstrap control byte
   and a node reachable over two links was booted twice. `link_port` now flags
   boot-retained bytes (`i_bootret`) and the flush drops only fresh wire bytes;
   `link_boot` skips any link whose port already holds a byte
   (`port_rx_busy_i`). This removed the double-boot; the multi-link *discovery*
   limitation below is separate.
   **Deferred:** emulated-time pacing and complete cycle-accurate instruction
   timing. Neither pacing nor an upstream probe diagnosis is an established
   fix for the incomplete cyclic maps. `--steps` limits trace output, not
   execution; diagnostic experiments must distinguish these budgets.
   **Gate: the core service/event semantics are trace-diffed and an ISPY
   network (single + line) runs in simulation.**

**Phase 8 — FPGA SoC and external memory (final; deferred):** the T425 bus
interface `mem_t425bus` (synthesizable T-states/`notMemS0-4`/`MemWait`/refresh/
`MemReq`/`MemGranted`), `mem_rom` and the **BootFromROM execute-in-place** path
(32-bit external ROM, no copy and no byte-wide EPROM path), the `MemConfig`
reset scan (config data at `#7FFFFF6C`), `ClockIn` plus the PLL/
`ProcSpeedSelect` wrapper, `DisableIntRAM`, the external-memory backends
(`mem_sdram`, `mem_axi`), and board bring-up (EBAZ4205 first, then Spartan-3A
XC3S700A / Cyclone II / EP2C5-on-TRAM). `mem_t425bus` holds the core in reset
through the post-reset sequence (144-clock delay, external-config scan, 36
default-config reads, 8 refresh cycles) and releases it to boot. **Gate: real
occam programs run on the board.**

## 6. Verification strategy

1. Instruction-level equivalence: T42-style per-op data sweeps (golden vs RTL traces).
2. Program-level: compiled occam on RTL + emulator; diff final memory + channel output.
3. Link protocol conformance incl. ack timing/backpressure; oversample ratio swept.
4. Assertions on DMA/CPU arbitration; decode coverage matrix; CI on every push.
5. **Synthesizability gate**: `make synth-check` runs Yosys generic `synth` on the
   RTL modules that go to hardware — the core (`t425_top` in its default and
   `INCLUDE_T800_OPS=1`/`INCLUDE_TEST_OPS=0` configurations) and the C011/C012
   adaptors. Harness/wrapper tops (`soc2`, `ispy2`, `ispy_net`) are checked by
   `make lint`
   (Verilator elaboration) only. The Verilog must stay synthesis-clean for
   ISE/Quartus II later (Verilog-2001 discipline). Yosys ≠ final timing/fit, but
   it catches latches, multiple drivers, unsupported constructs early. Test
   tiers: `make smoke` (pure-Python, ~1 s), `make test` (syntax + full
   regression, ~1.5 min), `make check` (syntax + synthesis, merge gate), `make
   ci` (tests + synthesis).

## 6b. Findings / errata

Published source corrections and interpretation limits are in
`docs/reference-errata.md`, with Harvard citations in `docs/reference.md` and
tracked discriminating evidence. `FINDINGS.md` remains an untracked working
scratchpad; it is not a dependency of the published documentation.

## 7. Risks

- Scheduler corner cases → spec model first, dual-emulator diffing.
- DMA/CPU arbitration bugs → dedicated tests + assertions, tiny FSM.
- Aging EDA tools → strict Verilog-2001, linted for ISE/Quartus II from day one.
- occam toolchain flakiness → own assembler; nanochess assembler fallback.
- Scope creep (FPU, TRAM pin-compat) → Phase 6 only.

## 8. Open checklist (Phase 0)

- [x] Verilator installed (5.032) + gtkwave
- [ ] Yosys installed (synthesizability gate: `make synth-check`)
- [ ] Cyclone II (EP2C5) PLL input frequency range from datasheet
- [ ] C011/C012 ClockIn → bit-rate ratios from datasheets
- [ ] Cyclone II test board: exact board + SDRAM part/timings
- [ ] occam toolchain working end-to-end

## 9. Session handoff (current state)

**Phases 0-2b: COMPLETE.** Every T425 integer op is implemented in
golden+RTL and trace-equivalent (26 tests + lint + synth green). RTL follows
the LowRISC style guide's Verilog-2001 subset (docs/maintenance.md).

**Phase 3a: COMPLETE** (commit 9c223ce). Golden-model scheduler, 32 tests +
synth-check green. What landed:

- `tools/golden.py`: scheduler state (WdescReg/Priority/FptrReg[2]/
  BptrReg[2]/StatusReg/SliceCount; boot Wdesc = wptr|1 LOW priority, per
  the t4 emulator loader). Helpers: _update_wdesc, _enqueue (back),
  _dequeue (front), _activate, _save/_restore_registers (SaveBase
  0x8000002C slots 0-6; Ereg save/raise deferred to Phase 4 MoveBit), _run
  (3-case), _timeslice (SliceCount<2 skip; fires from j and the
  lend loop-continue branch - see the Phase 6 timeslicing entry below),
  _start_next_process (exact both-priority structure). Status bits:
  GotoSNPBit=2, IOBit=4, MoveBit=8, TimeDelBit=0x10, TimeInsBit=0x20,
  DistAndInsBit=0x40, HaltOnErrorBit=0x80, ErrorFlag=0x80000000.
- Ops: startp (starts at CURRENT priority), endp, runp, stopp, ldpri,
  stoperr, lend (record at Breg, stride Areg). j/lend call TimeSlice.
  call/ret/ajw/gajw ALL route Wptr through _update_wdesc - the .occ never
  mutates Wptr directly (this was a real bug: ajw used to leave WdescReg
  stale so SaveRegisters captured the pre-ajw descriptor).
- step() preamble: GotoSNPBit -> StartNextProcess with NO trace record;
  idle (Wptr==NotProcess.p) -> halted. Switch writes land in the NEXT
  instruction's record (matches RTL wr-pulse accumulation).
- tpasm: label-label diffs + label+const operands.
- Corpus tests/sched/{startp,stopp,endp,runp,ldpri}.asm +
  test_scheduler_golden.py (golden-only); test_sim_t425.py skips sched_*
  until 3b. GOTCHA: startp's jump offset is relative to the instruction
  AFTER startp - put the label (go0:) right after it, not at the resume
  point.

**Phase 3b: COMPLETE** (commit 31667f6). RTL scheduler in t425_core.v,
trace-equivalent with golden on the full corpus (32 tests + synth-check
green, sched_* now diffed by test_sim_t425.py). What landed:

- Wdesc descriptor reg (bit 0 = priority; `wptr`/`pri` are derived wires) -
  ajw/call/ret/gajw all route through it. Status register replaces
  err_flag/halterr (bit31 error, bit7 halt-on-error, bit1 GotoSNP).
- Queue regs Fptr/Bptr per level; 9 new FSM states: StSnp (decision),
  StSnpD/StSnpDeq (dequeue), StSnpRst/StSnpRstN (restore), StActR
  (activate: reload fetch, trace only when act_from_op), StSaveW
  (SaveRegisters, 6 write cycles at SaveBase 0x8000002C), StStartp2
  (startp Run dispatch), StHalt (idle; new halted_o -> tb exit 0).
- GotoSNP diverts at the TOP of StFetch AND StDecode (the in-flight byte is
  discarded - the dying process already saved Iptr.s = next_now).
- Ops: startp (2-cycle: write Iptr.s = next+Breg, then Run at CURRENT
  priority), runp (Run dispatch in decode: enqueue single-cycle with
  commit-tail, or StSaveW->StActR preempt), stopp/stoperr (single-cycle:
  conditional Iptr.s write + GotoSNP), endp/lend (2-phase via StRead keyed
  on exe_op + endp_phase/lend_phase), ldpri (generic sec path,
  sec_a = {31'b0, pri}).
- Read mux: rd_addr drives RAM reads for StRead AND StSnpRst/StSnpRstN/
  StSnpDeq/StActR (use_rd_addr wire).
- Harness: tb_t425.cpp breaks on halted_o (exit 0); run_sim.py max-cycles
  = steps*40+400; test_sim_t425.py globs tests/asm AND tests/sched.
- Trace-diff bugs found: (1) new SEC_* ops must be marked sec_known=1 in
  the effects block or they fall to StError before the dispatch chain;
  (2) startp's Iptr.s is next_now + BREG (data operand), not op_now (the
  sec number) - same operands-are-A/B/C rule as every other sec op.

**Phase 3c: COMPLETE** (this commit). Timers + the timer half of ALT,
trace-equivalent on the full corpus (38 tests + synth-check green,
timer_* now diffed by test_sim_t425.py). What landed:

- RTL (`t425_core.v`, state reg widened to 6 bits, 42 new states):
  - Timer clocks clk0_r/clk1_r tick once per committed instruction (the
    registered trace_valid_o pulse = the golden model's post-commit tick)
    and once per StIdle iteration; TNextReg/TEnabled per queue; TPtr heads
    at TIMER_BASE 0x80000024 (written by the tb loader BEFORE the image so
    a program occupying those words wins, matching golden's init order).
  - Boundary fire divert at StDecode (gated on insn_first = instruction
    boundaries only; hi queue at any priority, lo queue only when machine
    low) using clk_eff = clk_r + trace_valid_o. StIdle: idle tick+fire
    loop (entered from StSnp/StSnpRst idle paths when ten0|ten1; halts
    when nothing pending). StFireA..H/StFireQ implement
    HandleTimerRequest with golden's exact write order (TLink, TPtr,
    Pointer.s).
  - StInsA..H: atomic timer-queue insert (State.s, Time.s, walk, link,
    Iptr.s, TNext/TEnabled re-read, GotoSNP) shared by tin and taltwt.
  - Ops: ldtimer (generic sec path, sec_a = current clock), sttimer
    (generic + both clocks := A), tin (insert or generic skip), alt
    (single write), talt (StTalt2/3), altwt (StAltwt2..4: write
    NoneSelected, read State.s, Wait if not fired), altend (StAltend2
    jump), enbs (conditional write), diss/dist/enbt (StDiss2, StDist2..4,
    StEnbt2..6 - queue-link branches = StError, Phase 4), taltwt
    (StTaltwt2..6: fired -> Ready+Time.s:=clock; not set -> Wait; set ->
    fire-or-insert).
  - later_than(t1,t2): wrap-safe AFTER ((t1-t2) != 0 && (t1-t2) < 2^31).
- Trace-diff bugs found (all fixed): (1) StFireC/StInsH must be in
  use_rd_addr (they read RAM via ram_rdata_i) - missing entries read the
  fetch address instead; (2) StSaveW must SKIP slots 1-5 when the saved
  descriptor is NotProcess|1 (idle-fire saves only the Wdesc slot) and
  must install save_desc (not areg) as the newcomer descriptor; (3) a
  boundary-fire save writes the INTERRUPTED instruction's pc (pc_now) not
  exe_next - the golden model preempts before decode, so the interrupted
  instruction re-executes after restore (runp-preempt saves still use
  exe_next; save_fire selects); (4) StFireH must clear act_from_op or
  StActR emits a spurious trace record with stale pc/fn/op.
- tb_t425.cpp: TPtr words initialised via the load port before the image.

**Historical handoff — adversarial review, then Phase 6/7.** Phases
4a–4d and Phase 5 are COMPLETE (4a: golden ops f4f6287, RTL states 9bdde79 +
boot_iptr_i port, corpus tests/channels/ 8 files trace-equivalent; 4b: golden
hard channels + LinkEngine 55410b3, RTL hard path + link_engine.v c583e4a,
two-core SoC 00832c1; 4c: `link_serial` datasheet-polarity serializer +
bit-level golden/tb d56f47b; 4d: boot-from-link + link_port×4 + arbitration
efd0048, serial integration c68fc11, occam `compute.btl` end-to-end e59986f;
5: C011/C012 clone ff493cd — Mode 1 peripheral + Mode 2 bus, c012 ≡ Mode 2).
119/119 green, synth OK. The adversarial review pass is DONE and its Fix-Now
findings are committed (c635829: C011 Mode1 output byte-loss, full-hierarchy
lint to zero warnings, boot-base single source, tb DMA mirror, div/mul reset,
core reset completeness, docs). Historical Phase 6 next steps: the
**memory-interface refactor** — native `mem_req`/`mem_ready`, internal Fast
RAM as a 2-cycle block RAM, parameterised `INT_RAM_WORDS`, reserved low page
as registers (link words in the engine, scheduler/event words in the core —
never on the bus), unified
arbitrated port (CPU/prefetch > link DMA) so links can DMA to any memory
(§4.1); plus a **BootFromROM** research pass. Then Phase 6 options (T805 FPU /
multi-core productisation / performance variants / microcode research) and
Phase 8 physical bring-up (`mem_t425bus` + `mem_rom` + BootFromROM + real DRAM).
Known gaps: a full emulator *memory* diff (blocked — the emulator lacks a
non-interactive dump; memory equivalence is RTL-vs-golden); C011 runtime mode
switching (stretch goal, deferred); BootFromROM / `mem_t425bus` / `mem_rom`
(deferred to Phase 8); L11 zero-length hard `in` (reference gap, FINDINGS F20);
link_serial hostile-peer robustness (L12, Phase 7).
Corpus-corrected link model (verified in t414b.occ + t425.pdf):
the 8 link channel words are ordinary RAM rendezvous words at
`#80000000..#8000001C` (bottom of the 4KB); `in`/`out` decode the CHANNEL
OPERAND — `(addr-MinInt)>>2 < 8` → hard: store `Wdesc = Wptr|priority` into
the word, deschedule, `PerformIO{priority, count, ptr}` to the engine;
completion via `RunRequest`/`ReadyRequest` tokens (scheduler ALTs over the
8 hard channels, both priorities); `Event #80000020` (hc 8) is served by the
core, not the engine: it has no data/PerformIO, only the `in` park + an
EventReq-sourced RunRequest wake (Phase 7c; see FINDINGS F39 — the earlier
"chanNum 8 takes the soft path" reading was corrected).
Engine = second RAM master with per-channel Count/Pointer/Data regs
(`o.testhardchan`). Two cores cross-wire parallel byte lanes
(valid/data[7:0]/ack per direction, no wire headers — the consumer knows
the count from its pending op); the bit-serial layer is the 4c serializer
`link_serial` (parallel_link ↔ Inmos bit-serial: quiescent LOW, DATA =
start(1)+marker(1)+8 bits LSB-first+stop(0), ACK = start(1)+marker(0)+stop(0),
oversampled receiver, reference-clock `CLKS_PER_BIT`/`OVERSAMPLE`) and the
C011 clone wraps that (Phase 5). Key 4d gotcha (from
D7205 codegen):
plain `in ? x` on a PROC-parameter channel compiles to `call` past
end-of-text targeting VIRTUAL.IN% — an external virtual-channel linkage
routine supplied at link/config time; the .btl decoder must handle it (or
supply the routine). compute.btl oracle already builds.

Trace-contract note for Phase 4: DMA transfers collapse into the
committing instruction's single record (as multi-cycle mul/div already
do); the peer's resumption is a scheduler switch (no record) — same rule
that already hides scheduler churn. Two-core runs produce two traces, one
per core.

**Timer real-time rates (TN51; implemented in Phase 3d):** earlier phases
ticked both clocks in LOCKSTEP (1:1). **Decision (user): the 1:64 ratio
must hold in every mode**, because occam code using both timers expects
it. Phase 3d implements it with two 32-bit clocks + a 6-bit phase divider
(a 38-bit single counter cannot honour sttimer's dual write — FINDINGS
F4): virtual mode advances 1 quantum per committed instruction / idle
iteration (hi ticks every quantum; lo every 64th — faster than real time,
ratio exact). Per TN51: hi-pri timer 1 µs, lo-pri 64 µs (15,625 ticks/s);
32-bit wrap 1.2 h / 76 h. Real-time mode (Phase 7): 1 µs master clock
divided from procClock on the FPGA feeds the same counter; `sttimer`
loads both clocks from A and leaves the phase divider alone. Golden and
RTL share the parameterised tick policy so traces stay equivalent in both
modes.

**Arithmetic hardware note (post-3b):** mul/prod/lmul moved from a
combinational 32x32 multiplier to an iterative shift-add unit
`rtl/t425/t425_mul.v` (~34 cycles, request/done, StMul state) — one
unsigned 32x32+32→64 unit serves all three ops (two's-complement low 64
bits are sign-agnostic; mul overflow = high word ≠ sign-extension of low).
Evidence (same yosys script both trees): core 34,393 → 25,921 + 1,358
(mul) = 27,279 cells, -20.7%. Corroboration: Gavin Crate's recovered-T425
microcode reconstruction (t425-arith.tar.gz) uses the same add+shift
recurrence for LMUL (S = C + (B[0]?A:0), 33-bit) and a signed variant for
MUL that is provably equivalent on the low 64 bits; its 32-step
non-restoring divider is the Phase 6 substitute candidate for t425_div.

Working rules: `AGENTS.md` (gates, handoff, agent usage). Hindsight page:
kp-8c1e56408afa4a4285cc91f86208c3c2.

**Phase 6 ISA parity — COMPLETE (this session; commits af93ba6, 980fe1e,
ccbee20, ea6d1db).** Full T425 documented-ISA parity. The ACWG "additional
(T800) main-processor" group (`dup`, `wsubdb`, `crcword/crcbyte`,
`bitcnt/bitrevword/bitrevnbits`, `move2dinit/all/nonzero/zero`) is gated by a
new `INCLUDE_T800_OPS` parameter (default 0/off; per-file corpus opt-in via a
`; t800=1` directive -> `run_sim.py --t800` -> `-GINCLUDE_T800_OPS=1` +
`golden_trace.py --t800`, built in `obj_dir_t425_top_t800`), and is fully
implemented in golden + RTL. `move2d*` is fully interruptible/resumable
(per-byte preemption, `MOVE2D_BIT` status[9], variant in status[11:10], save
slots 6..9 reused for the 2D cursor, 3-word per-priority workspace in the
reserved low page). The coverage corpus `tests/asm/sec_misc2.asm`
(bsub/wsub/bcnt/wcnt/xword/cword/csngl/lsub) exposed and fixed latent
`xword`/`cword` bugs (FINDINGS F34); the degenerate `OVERSAMPLE=1` link-serial
receiver was added to the sweep; `INT_RAM_WORDS` docs reconciled to 1024 words
(4KB, F23). Gates: `make test` 165/165, `make synth-check` 8/8, `make lint` 0
warnings.

**Phase 6 immediate items — COMPLETE.** Four-link concurrency (committed;
`tests/asm/four_link_concurrent.asm`), cross-core link boot (committed;
`tests/channels/soc2_boot/`, `soc2.v` `boot0_en_i`/`boot1_en_i`), and the
in-system CPU/engine memory arbitration rationale (documented, FINDINGS F37:
`t425_top` freezes the CPU in `StEngPump`, so the corpus does not contend and
`tests/test_mem_arb.py` tests the arbiter directly).

**Phase 6 SliceCount timeslicing: COMPLETE.** A low-priority process that has
run two slice periods is descheduled at its next `j` or loop-continue `lend`,
per `github:pahihu/t4` `D_check()` (p.c ~4737). What landed:

- `tools/golden.py`: `_slice_ticks` divider advances in `_tick_clocks`; every
  1024 ticks `SliceCount` increments, saturating at 2. The divider is NOT
  reset on a fire (pahihu keeps its `count3` remainder); `_timeslice` clears
  `SliceCount`, saves Iptr.s, enqueues Wptr and raises GotoSNP. `_op_lend`
  now calls `_timeslice` only on the loop-continue branch (`s32(creg) > 0`),
  matching pahihu (the microcode `TimeSlice` t414b.occ 588 calls it on BOTH
  branches - a reference discrepancy, FINDINGS F36).
- **Idle ticks do not count.** `_tick_clocks` advances the divider only while
  `Wptr != NotProcess.p`; the RTL omits the divider update in `StIdle`. Idle
  iterations are transport-timing dependent (the RTL's bit-serial boot link
  idles far more than the golden's functional engine), and are invisible to
  the trace, so counting them would make the first timeslice model-dependent
  and break the occam `.btl` RTL-vs-golden diff. Only committed instructions
  and per-byte move/copy cycles tick the divider.
- `rtl/t425/t425_core.v`: `slice_ticks_r` (10-bit) / `slice_count_r` (2-bit,
  saturating) advance at the commit, `StMove`, `StM2dCopy` tick sites. Three
  states preserve the microcode write order: `StTsIptr` (7'd107, save Iptr.s
  + clear SliceCount), `StTsEnq` (7'd108, enqueue link write + fptr1/bptr1),
  `StTsCommit` (7'd109, trace pulse + GotoSNP) -> `StSnp`. Hooks: the `j`
  direct-op path and the `lend` loop-continue branch. Only Iptr.s is saved
  (no full register save), matching `_timeslice`.
- Tests: `tests/test_timeslice_golden.py` (divider/saturation, hi-pri
  immunity, j requeue incl. link write, lend continue vs finished) and RTL
  trace corpora `tests/asm/timeslice_{j,lend,link}.asm` (>4096 steps; fires
  at records 2048 and 4096). The emulator cross-check in
  `tests/test_occam_btl.py` sets `Machine.timeslice_enable = False` because
  pahihu's timeslice is host-TOD driven and never fires headless.
- Gates: `make test` 171/171, `make synth-check` 8/8, `make lint` 0 warnings.

**Real-time timer clocks (Phase 7 addendum).** The hi/lo timer clocks now
advance on every external tick, not only at commit/move/idle states: the
advance is one free-running block keyed on the tick, and `tmr_step_o` is
redefined to exactly the union of the old per-site conditions so the fast
(corpus) schedule is unchanged. `t425_core` gains a `SYNC_TICK` parameter (a
two-flop synchroniser + rising-edge detect) for an asynchronous `tick_i` from
another clock domain. The ispy harness gains `--clk-mhz N` (drive `tick_i` one
cycle in N = true 1 us at N MHz) and prints an effective-MHz performance
metric; `t425_top` exposes `timer_hi_o`/`timer_lo_o`. Verified by
`tests/test_timer_rate.py` (hi = cycles/N, lo = cycles/64N, SYNC_TICK 0 and 1).
See FINDINGS F46. The corpus stays in the fast per-instruction mode; the full
cycle-accurate corpus mode remains deferred.

**Historical pre-repair handoff — Phase 8 planning.** Phases 0-7 are complete, and a substantial
performance thread has landed on top: the pipelined-core milestones (M0/M1/M2/
M3 fetch-ahead + M5 divider) and the internal-memory-path stages (S0-S4 coupled
CPU port) are all committed and gate-green with the corpus byte-identical
throughout. Phase 7 delivered the core service/event pins (`Analyse`,
`Error`/`ErrorIn`/`HaltOnError`, `BootFromROM`, the timer tick and the hardware
event channel), the real-time timer clocks, the ISPY link transport, `check` to
completion, and the topology regression harness (single + line discover;
ring/ring3/all remain incomplete with their cause unassigned). Deferred: the emulated-time pacing hook and cycle-accurate
instruction timing (accepted as a throughput gap - the register-op peak is
matched and the datasheet sustained rate is beaten). Phase 8 is the FPGA SoC:
`mem_t425bus`, `mem_rom` + BootFromROM execute-in-place, the PLL/`ClockIn`
wrapper, external-memory backends and board bring-up. `memif` is now the
external bus, so the T-state controller sits cleanly behind it. The pin
inventory is in `docs/design/phase7-pins.md`.

**Phase 8 design note — `docs/design/phase8-mem-bus.md`.**
Extracts the authentic T425 EMI T-state protocol (T1-T6, `Tm`, `notMemS0-4`,
`notMemWrB0-3`, `notMemRd`/`notMemRf`, `MemWait` and the `E`/`EW` periods,
refresh, `MemReq`/`MemGranted`), the reset memory-configuration sequence (144
`ClockIn` delay, internal scan, 36 external config reads at table 5.10, eight
refresh cycles, the Analyse skip), BootFromROM execute-in-place, and the
`ClockIn`/`ProcSpeedSelect`/`DisableIntRAM` concerns. Proposes a synthesisable
`mem_t425bus` behind the external `memif`, a behavioural memory/ROM model, and a
staged plan **P8-0..P8-6 (simulated + yosys-verified only)**; **P8-7 (real
board bring-up, `mem_sdram`/`mem_axi`) needs hardware and is out of reach on
this machine**. P8-0..P8-6 are proposed acceptance gates, not established
validation results; this note is design work only.

**Performance addendum — pipelined core (M0+M1+M2+M3 DONE; see
`docs/design/pipelined-core.md`).** FINDINGS F47 measured ~2.43 cycles/commit
on a short program, but steady-state straight-line register ops are actually
**1.5 cycles/commit** (the rest was fixed startup/shutdown); the datasheet's
*sustained* rate (~2.08 cyc/instr, 12 MIPS at 25 MHz) is already beaten, and
the only gap to the 1-cycle peak is the non-overlapped 2-cycle block-RAM fetch.
The change is a one-entry **fetch-ahead buffer** (Option A) that hides the
fetch; it touches only the fetch path, so decode/execute hazards do not arise
and the trace-diff corpus is unaffected.

- **Status.** M0, M1, M2 and M3 are implemented and gate-green
  (`make smoke` 143, `make test` 200, `make synth-check` 4/4, `make lint`
  0 warnings). M0+M1 at `8688035`; M2 at `9d5270c`; M3 at
  `6945273`; M5 at `6bac057`.
- **M0 — throughput regression.** `tests/test_throughput.py` builds
  `t425_top` once, assembles five fixtures (register-op stream, `ldl`, `stl`,
  taken-branch loop, prefix chain), runs each with `TB_TIMING=1` and asserts
  cycles/commit below a ceiling slightly above the pre-change baseline
  (reg 1.50, ldl/stl 3.50, branch 4.00, prefix 10.50). It passes on both the
  old and the new core, so it only fires on a real slowdown.
- **M1 — fetch-ahead buffer (the win).** In `rtl/t425/t425_core.v`: a
  one-entry `{pf_valid, pf_word, pf_addr}` buffer, a background read of
  `ibase+4` through the existing sequencer (new `mem_pf` bit distinguishes it),
  and a **single centralised adopt** after the FSM case that overrides a
  register-op word-boundary `state <= StFetch` with the buffered word
  (nonblocking last-assignment-wins). **Measured:** register-op and `add`
  streams **1.00** cycles/commit (from 1.50); prefix chain **7.00** (from
  10.50); `ldl`/`stl`/branch unchanged (M2/M3 territory).
- **M2 — precise store invalidation + refill (DONE).** In `rtl/t425/t425_core.v`:
  (a) the store invalidation is precise - `wr_hits_pf = wr_act &&
  ((ram_waddr_o & ~3) == pf_addr)` replaces M1's drop-on-any-store, so the
  buffer stays live across `ldl`/`stl` workspace traffic; (b) the centralised
  adopt also fires when a sequential memory op (`ldl`/`ldnl` in `StRead`,
  `stl`/`stnl` in `StWrite`, `dec_mem_seq`) completes its word's last byte; and
  (c) `pf_issue` also fires on a *load's* last-byte decode (`dec_load_last`:
  `ldl`/`ldnl`/`lb` at `ibyte==3`), so a pure-load word refills. Stores are
  excluded from the refill (a prefetch on a store decode would drop the
  one-cycle write pulse - the F48 hazard). **Measured (M1 → M2):** `ldl` **3.50
  → 3.25**; `ldc`+`ldl` **2.50 → 2.00**; `stl`+register **2.76 → 2.01**;
  register/`stl`/branch/prefix unchanged. **Deviation:** the design note's
  `ldl`/`stl` → ~2.5 is not reachable with Option A - see `FINDINGS.md` F49
  (pure-`stl` has no free bus cycle; pure-`ldl`'s Option-A floor is 3.25).
- **M3 — branch-target prefetch (DONE).** In `rtl/t425/t425_core.v`: a taken
  direct transfer (`j`, taken `cj`, `gcall`) prefetches its target word through
  the `mem_pf`/`pf_*` machinery; a new `br_pf` register marks the wait and the
  following `StFetch` adopts the word on its ready cycle (`rd_act` is gated by
  `!br_pf` so no second read starts). The sequential prefetch is suppressed on
  any decode whose word still contains a transfer opcode, freeing the single
  memory port for the target read (the `nfix 0; j -2` self-branch otherwise
  blocks it). **Measured (M2 → M3):** taken branch **4.00 → 3.00** (datasheet
  3); register/`ldl`/`stl`/prefix unchanged (1.00/3.25/3.49/7.00). **Deviation:**
  `call` is **not** prefetched - its decode arms a write and its redirect cycle
  is the last push's write-completion cycle, so no free port cycle exists; the
  note's `call 7 → ~6` is not reached (a `call`/`ret` loop still improves
  `8.02 → 7.67` via its `j`). See `FINDINGS.md` F50.
- **Decisions / deviations from the design note.**
  1. **No `FETCH_AHEAD` parameter** (user decision): a one-entry buffer is
     small, the parameter is not worth its cost, so it is unconditional.
  2. Adoption is restricted to sequential boundaries (register ops via
     `dec_reg_only`, memory ops via `dec_mem_seq`) and refused for same-cycle
     stores (`dec_store`); the central override means the ~56 `state <= StFetch`
     word-boundary sites are untouched.
  3. `pf_valid` is also invalidated on **link-engine activity**
     (`eng_pump_active_i`/`eng_busy_i`/`eng_pend*`): the engine DMA-writes RAM
     (boot load, hard-channel `in`), including code, invisibly to the CPU - the
     design note only anticipated CPU stores. Without this, `tests/test_occam_btl`
     (real occam `.btl` booted over the serial link) diverged.
  4. `pf_issue` requires `!rd_act && !wr_act`: a commit can arm a read/write one
     cycle before its transfer starts, and servicing that pending transfer as a
     prefetch drops it (caught by `asm_four_link_concurrent`).
  5. M2's refill is **last-byte-of-a-load only**, not every load decode: issuing
     earlier is redundant when a register op later in the word would issue it,
     and regressed mixed `ldl`+register streams (2.01 → 2.26).
- **Corpus safety (verified).** All 52 `t425_top` corpus RTL traces
  (`tests/asm`, `sched`, `timer`, `channels`) are byte-identical before/after
  M1, M2 and M3; `tests/test_occam_btl` (engine-DMA boot) also matches.
- **M5 (faster `t425_div`) — DONE (committed `6bac057`).** `t425_div` replaced by the
  recovered 32-step non-restoring divider behind the same request/done
  interface: the unit is 64 → 32 cycles, so `div`/`rem`/`ldiv` drop by exactly
  32 cycles (~68 → ~37 instruction cycles, meeting the datasheet 39/37).
  Outputs are bit-identical to the old restoring unit for every valid input
  (600k-case direct Verilator unit test + Python model cross-check); error
  paths (divisor 0, ldiv C≥A) unchanged architecturally. Corpus byte-identity:
  all 52 `t425_top` traces and `tests/test_occam_btl` green; `make
  smoke`/`test`/`synth-check`/`lint` green. See `FINDINGS.md` F51 and
  `docs/design/pipelined-core.md` §6/M5. M4 (full pipeline) is
  explicitly **not** recommended; it is the only way to push `ldl`/`stl` below
  Option A's ~3.25/3.50 floor and to overlap a `call` target read with the last
  push. M3 is done bar `call` (see above).

**F52 — coupled internal-RAM port (S0-S5 DONE).** See
`docs/design/internal-memory-path.md` for the full design. The gap M1-M3 left
was the core's own memory **sequencing**: every load/store spent a dedicated
request cycle on top of decode (`cycles = 1 decode + 1 request + 1 ready`), even
though the RAM is already 1-cycle and the arbiter adds none. F52 gives the core a
coupled, full-speed port (port A) to its internal 4 KB RAM beside the engine DMA
port (port B); `memif` becomes the external bus.

- **Status.** S0-S4 implemented and gate-green (`make smoke` 143,
  `make test` 200, `make synth-check` 4/4, `make lint` 0 warnings); the whole
  52-file corpus is byte-identical to a pristine HEAD worktree (`cmp`
  IDENTICAL over all 52 `rtl.jsonl` + `mem.json`), and
  `test_mem_arb`/`test_occam_btl`/`test_boot_serial`/`test_ispy2_network`/
  `test_ispy_topologies`/`test_throughput` all green. Committed (`0f3a069`
  S0-S2, `48ae6ab` S3/S4). See FINDINGS F53.
- **S0 — `rtl/t425/mem_core.v` (new).** A true dual-port internal RAM: port A is
  the coupled `cpu_ram_*` interface (addr/re/fre/we/fwe/be/wdata in; rdata/ready
  out), port B keeps the engine's 2-cycle `memif`. `t425_top.v` instantiates it
  as `bram` in place of `mem_bram`; the CPU's internal traffic moves off the
  arbiter onto port A with the *same* request/ready sequencing, so timing is
  unchanged. `Makefile CORE_RTL` gains `mem_core.v`; `tb/tb_boot_serial.cpp`
  updated for the renamed public array.
- **S1 — engine port split.** `t425_top.v` decodes the engine `memif` before the
  bus: internal user-RAM -> port B, else -> the external arbiter. `mem_arb` is
  now the external-bus arbiter only; `e_we_o` is centralised.
- **S2 — stores commit in decode.** In `t425_core.v`, the direct `stl`/`stnl`
  forms fire the coupled write in `StDecode` (`cpu_ram_fwe_o`, fire-and-forget)
  and commit there (`stl`, = 1 cycle) or in the following `StWrite` body
  (`stnl`, = 2). `dec_fast_we` gates on the user-RAM window, `!mem_busy`
  (a draining prefetch shares port A), and the pf_issue engine-idle terms.
  **Measured:** `stl` 3.49 -> **1.51**, `stnl` 3.49 -> **2.53**, `stl`+`adc`
  2.00 -> **1.50**. `test_throughput.py` `stl` ceiling lowered 3.50 -> 2.00.
- **S3 — loads issue in decode.** The direct `ldl`/`ldnl` forms issue a coupled
  read in `StDecode` via a fire-and-forget strobe (`cpu_ram_fre_o`) and commit
  in the single `StRead` cycle; `fast_ld_r` excludes that `StRead` from
  `use_rd_addr` so the body runs and `body_rdata` reads `cpu_ram_rdata_i`
  directly. Routed reads/writes (`ret`/`lb`/`endp`/`lend`, channel, timer,
  scheduler, register bank) keep the two-cycle path. **Deviation from the
  design sketch:** a distinct `fre` strobe, not `re` (see FINDINGS F53).
  **Measured:** `ldl` 3.25 -> 2.50 (S3 only).
- **S4 — fetch-ahead re-tune.** The M1-M3 prefetch already reads internal RAM
  through port A (S0). A fast load's `StRead` cycle leaves port A free, so a
  word-boundary load issues the successor prefetch there (`pf_issue_ld`); the
  following `StFetch` adopts it (`seq_pf_wait`), recovering one boundary cycle.
  **Measured:** `ldl` 2.50 -> **2.25**, `ldnl` -> **2.29** (datasheet per-access
  `ldl`/`ldnl` = 2). `test_throughput.py` ceilings lowered: `ldl` 3.70 -> 2.60,
  new `ldnl` fixture 2.65.
- **Hazards hit.** (1) A fast store must not fire while a prefetch drains port A
  (same-cycle request/address collision) nor while the link engine is active
  (the store lands one cycle earlier than the sequencer path and would overtake
  an engine DMA write to the same word). Both gates are in `dec_fast_we`; the
  same two gates apply to the fast load (`dec_fast_ld`). Without them the Phase
  7f `ispy2` network corpus broke. (2) A store to the reserved low page (`stnl`
  to a link word, e.g. `hard_resetch.asm`) must keep the sequencer path
  (register bank), so the fast path is windowed on the user RAM; same for
  `ldl`/`ldnl`. (3) The fast read must be fire-and-forget (`fre`), or the S4
  boundary prefetch is dropped and a same-cycle fast load corrupts the drained
  prefetch.

**F54 — dedicated instruction-fetch RAM path (S5 DONE).** The demand `StFetch`
read and the M1-M3 prefetch move off port A onto a dedicated coupled read port
on `mem_core`'s second physical port, time-multiplexed with the engine memif
(engine wins; the engine only starts a transfer on a `step_i` pump, so the two
never assert together). Port A now serves CPU *data* only.

- **Status.** S5 implemented and gate-green (`make smoke` 143, `make test` 200,
  `make synth-check` 4/4, `make lint` 0 warnings); the 52-file corpus is
  byte-identical to a pristine HEAD 48ae6ab worktree (`diff -rq` zero diffs over
  all 52 `rtl.jsonl` + `mem.json`); `test_mem_arb`/`test_occam_btl`/
  `test_boot_serial`/`test_ispy2_network`/`test_ispy_topologies`/
  `test_throughput` green. Implemented and tracked in 7147164. These are historical S5 measurements;
  later repairs and final gates are recorded below. See FINDINGS F54.
- **RTL.** `mem_core.v` gains `fetch_*` (shares port B via `b_is_eng`; one write
  + one registered read per port, BRAM idiom preserved). `t425_core.v` splits
  `rd_act` into `fetch_rd_act`, selects the fetch port via `x_fetch` (gated by
  `!x_wr` so a store combined with a following fetch read sends only its read
  phase to the fetch port), latches `mem_xpf`, and defines
  `portA_busy = mem_busy && !mem_xpf`. `t425_top.v` wires it through.
- **Timing.** Widened the refill to any load decode (`dec_load_any`) and added a
  fast-store refill (`dec_store_fast_pf`) plus a boundary `stl` adopt
  (`store_bd_adopt`, `!wr_hits_pf`), all now safe because the fetch has its own
  port. Project-model steady-state counts (not measured silicon timing): `adc`/`ldc` 1, `stl` 1, `ldl` 2, `ldnl` 2,
  `stnl` 2, taken `j` 3 (prefix `ldc` 7). `tests/test_throughput.py` asserts the
  N=300->400 steady-state delta equals the integer exactly.
- **Hazards hit.** (1) `mem_xpf` for a combined fetch+store marked the *write*
  phase as a fetch -> hang; fixed by `x_fetch && !x_wr`. (2) `store_bd_adopt`
  initially fired for `stnl` in `StDecode`, skipping its `StWrite` commit; fixed
  by restricting it to `stl` (dfn D).




## 6. Adversarial repair handoff

**Implementation complete.** Each defect has its own commit and passed
`make smoke`, `make test` and `make synth-check` on cumulative source before
commit. The hardware boundary also passed `make synth-fpga`. Final validation passed all four gates on implementation revision `5565b60`
plus the reviewed documentation. Smoke ran first, then three independent
gate workers ran regression, generic synthesis and FPGA mapping.

| Commit | Repair |
|---|---|
| `ecd0632` | Keep stores from reviving stale prefetched instructions |
| `f4ac2c5` | Fix signed multiply overflow checks |
| `989af47` | Allow MinInt division by positive one |
| `bce106c` | Make right shifts fill with zeros |
| `548b84f` | Preserve an exact long-sum carry |
| `87283ef` | Return ISPY link ACKs to the correct port |
| `b63a658` | Compare timer deadlines across clock rollover |
| `072abc9` | Count real-time slices from timer ticks |
| `c8885f2` | Reset pending memory responses without clearing RAM |
| `9cabd1d` | Retry conflicting accesses on the second RAM port |
| `863bd10` | Preserve byte lanes in link channel words |
| `9b9f39d` | Finish accepted link DMA when pumping pauses |
| `bf9add9` | Apply link commands after an overlapping DMA completes |
| `3c8ef4d` | Let the CPU handle pending link events |
| `0486249` | Use the correct workspace slot for hard ALT wakeups |
| `dc953db` | Support the hardware event channel in ALT |
| `5715ba0` | Service high-priority wakeups during block copies |
| `9fbb560` | Preserve the halted process for Analyse bootstrap |
| `891646a` | Keep diverted decode from skipping a prefixed instruction |
| `af06423` | Finish skip-guard selection at an instruction word boundary |
| `be3a145` | Avoid sending a registered producer byte twice |
| `4025e9c` | Parse serial ACKs while an input byte is held |
| `3675e82` | Reject serial ACKs that do not belong to an active byte |
| `e24989f` | Hold boot reply bytes until their ACK edge |
| `469b72e` | Drain accepted link work before boot takes ownership |
| `e798e62` | Fail lint when any checked module has an error |
| `bf6a5f1` | Fail the synthesis gate when Yosys is missing |
| `9e15717` | Report installed-tool build failures as test errors |
| `00120d6` | Keep bootstrap completion out of link activity |
| `f007112` | Separate hardware ports from the simulation loader |
| `9cf9d5a` | Reload instruction bytes changed by a CPU store |
| `62d5f3c` | Keep an offered link byte through software reset |
| `d436520` | Resume the branch target after a high-priority link wake |
| `5565b60` | Wait for link commands to finish before continuing |

Current contracts:

- Event is a core service channel, not a ninth physical link channel. Input
  consumes its handshake; ALT readiness leaves it pending until selection.
- An interrupted move emits one record when it suspends. Resumption emits no
  second move record; its writes join the next record (project F29 convention).
- Cold timer heads are unspecified and software initializes them. Analyse
  and start preserve low-page memory (T425 3.8/Table 3.3).
- Store invalidation and current decoded-word reload match the project's
  per-byte fetch model. This is not a measured silicon self-modification rule.
- Branch interruption saves the actual continuation PC; copy interruption
  preserves its cursor. Deferred engine replies block CPU continuation, and
  stalled states submit commands once.
- Boot handover drains accepted memory work. Offered output bytes retain
  ownership through re-arm or software reset until their ACK; new traffic
  cannot retire on the old ACK. Losing bootstrap input remains unacknowledged
  until normal consumption, which sends its required ACK.

Historical migration checkpoint: ISPY single and line required exact full
maps. Ring, ring3 and all remained incomplete; passing limitation assertions is not successful discovery.
Earlier full ring3 maps through 3c8ef4d used the incorrect hard ALT
ReadyRequest State.s +12 offset. Correct HandleChannelRequest uses -12 and
reproducibly exposes partial discovery. Neither branch-PC nor command-wait
repairs establish an ISPY fix. No upstream or timeout cause is assigned.

Next work:

1. Investigate cyclic discovery in `tests/test_ispy_topologies.py`,
   `rtl/t425/ispy_net.v`, `link_engine.v`, `link_port.v` and `t425_core.v`.
   Capture per-node CPU/engine/boot state with correct ALT notification.
   Use actual crossbar arrays, not unused generated port aliases. `--steps`
   is a trace cap, not an execution budget. Tighten tests to `EXPECTED_FULL`
   only after exact complete maps are demonstrated reproducibly.
2. Implement Phase 8 from `docs/design/phase8-mem-bus.md`: authentic external
   bus controller, ROM execution, memory configuration, clock/PLL wrapper
   and memory backends. Preserve reserved banks and synchronous BRAM.
3. Run vendor implementation and board bring-up. Bounded Xilinx mapping
   checks cover BRAM inference before ABC; LUT count, fmax, placement, device
   fit and physical operation are still unvalidated. Supported RAM geometries
   are 0/256/512/1024/2048/4096 words. Full wrapper checks cover default,
   optional instruction configuration and synchronized external tick at 1024
   words; the remaining geometry checks are focused RAM probes.

Final gates target implementation revision `5565b60` plus this documentation update.

External verification follow-on (approved; completed in section 7):

Michael Brustle's suite remains external at `/workspace/brustle-tvs`.
The TVS1 runner, matrix and compatibility repairs are complete; see section 7
for the newer evidence. TVS2 memory snapshots remain deferred pending a
completion/Analyse and reserved-bank review. The following archived gates
belong to the earlier repair batch and exclude TVS1.

Final validation evidence (2026-10-11 UTC):

| Gate | Result |
|---|---|
| `make smoke` | Passed (0.07 s) |
| `make synth-fpga` | Passed (145.19 s) |
| `make test` | Passed (158.91 s) |
| `make synth-check` | Passed (185.39 s) |

The full regression ran 273 tests with no failures or skips. A strict
MkDocs build also passed. Local logs are in
`sim/build/migration-state/t425-final-*.log`; generated evidence stays
uncommitted. Final FPGA reports retain the same bounded scope: each
1024-word wrapper inferred one RAMB36E1; focused probes inferred 0/1/1/2/4
BRAM cells for 0/256/512/2048/4096 words. These are pre-ABC memory results,
not LUT counts, timing, device fit or board validation.

## 7. External TVS1 validation — done

Run `make tvs1 TVS_DIR=/path/to/unpacked/tvs`, or use
`python3 scripts/run_tvs1.py --tvs-dir /path/to/unpacked/tvs --workers 3`.
Suite programs, inputs and silicon references stay external. The runner reads
`one/ref/t425a.cmd`; generated evidence stays ignored under `sim/build/tvs1`.
`tb/tb_tvs1.cpp` boots through Link0, uses INCLUDE_T800_OPS=1 and SELF_TICK=0,
and checks 10,000 quiet cycles after the expected output. No comparison masks
are used. Case-directory reuse clears only runner-generated artifacts.

The full baseline had 41 matches and 13 raw failures. Final replay on RTL
revision `9d78230` passes all 54 rows, consumes all 3,179,360 input packets and
matches every output byte. JSON/Markdown matrices, per-case observations,
hashes and model provenance are in `sim/build/tvs1/results.{json,md}`.
Unsupported instructions, output shortages and diagnostic failures remain
explicit failures; sampled passes never claim full coverage.

### Separate repair commits

| Repair | Commit |
|---|---|
| MinInt REM -1 valid result/Error (ACWG remainder erratum) | `1a6ec4a` |
| LDINF stack push | `fb9db67` |
| CFLERR packed-single classification | `bc269d9` |
| UNPACKSN fraction/classification, corrected sketch shift | `9c7c0d5` |
| ROUNDSN ties-even packing and measured tails | `bb5b76b` |
| FMUL signed Q1.31 rounding, iterative multiplier | `d8ce971` |
| POSTNORMSN workspace read, exponent/sticky correction | `9e9507e` |
| Long-shift tails and out-of-domain count policy | `79f5ddd` |
| LMUL high result in C | `eb2fdc2` |
| DIV/REM/LDIV measured tails and exceptional results | `0d35e1e` |
| XWORD sign filling and corrected UnSign interpretation | `9d78230` |

Each repair passed smoke and full regression before its commit. The user
explicitly authorized synthesis deferred to the end of this TVS1 batch.
Final gates passed: smoke, 327 regression tests with no failures/skips,
generic synthesis, FPGA BRAM checks and strict MkDocs. Logs are under
`sim/build/tvs1-final-gates`. FPGA evidence retains its pre-ABC BRAM scope;
physical implementation remains Phase 8 work.

Reference discrepancies and compatibility evidence are in ignored FINDINGS
F61–F64 and Hindsight. UNPACKSN aligns fraction<<8 and adds the normal implied
bit, discriminated by all 128 silicon vectors. FMUL follows ACWG 5.3.6, correcting
sketch shift/negative-rounding issues. POSTNORMSN reads Wptr+0 without writing
it; signed-wide W0-C avoids wrapping before clamp/underflow comparisons.
ACWG leaves several register tails and exceptional results undefined; the
measured T425A values are compatibility policy, not expanded formal guarantees.
Long-shift out-of-domain evidence covers count 65; other counts >64 clear by
project policy. XWORD negative-A evidence covers #80000000 only. No silicon
suite contents were vendored or committed.

### ISPY cyclic-network investigation — done

TVS1 acceptance is complete. The ISPY repairs below now establish exact
full maps for all five topologies with State.s at Wptr-12; never restore
the obsolete +12 workaround. Finish the repaired timing matrix and rerun
full TVS1, generic synthesis, FPGA BRAM checks and strict docs. Preserve
unequal-index ACK coverage and require complete maps in the topology tests.
TVS2 and physical Phase 8 work remain deferred.

Investigation began after TVS1 and is now **done**. The opt-in timing infrastructure
is committed as `bd7f6a2` (165 smoke / 329 regression tests and strict docs).
Fresh baseline captures in ignored `sim/build/ispy-investigation/` isolated
spurious soft-channel input resumption. Bounded scheduler snapshots confirm
stale `ch_run_after=1` in `StChanW` when the channel is empty: `StPark`
dispatches `StChRun` with the current worker's stale descriptor, enqueues it
and immediately resumes it. The repair clears the flag on empty-channel
parking. Independent timed/untimed ALT-wake-then-empty-input tests reject
premature marker/payload reads; both fail before and pass after the repair.
See `tests/test_soft_channel_alt.py` and reference Input/Output in t414b.occ.

Before the START repair, the fast baseline discovers **exact full single/line/ring3 maps**
with State.s at Wptr-12. Ring/all now return success but omit additional
edges between the same two nodes. Tests pin their exact partial maps and
retain `EXPECTED_FULL` targets; do not call these full acceptance passes.
Captured node 1 helpers receive **27 bytes**, consisting of an old
24-byte bootstrap followed by a three-byte identity reply. Their comparisons
against 3 and 24 both fail, producing `[00, localLink]` (empty classification).
Evidence: `repaired-traces/helper-count-evidence.json` under the investigation
directory. This establishes the response boundary, not an upstream defect.
Do not change retained-byte ACK semantics without reference evidence:
T425 datasheet 3.5 requires no ACK until a process inputs the retained byte.

Timing controls in `ispy_net.v`, `tb_ispy_net.cpp` and `scripts/run_sim.py`
cover host/network lanes without a queue. Separate SELF_TICK=0 caches
receive external ticks. `tests/test_ispy_pacing.py` covers reset,
backpressure and exact socket byte streams under both timer policies.
The initial 32-case matrix, before timer-read and START repairs, is in `timing/results.md` / JSON under the investigation
directory: virtual timers at delay 0/14/28/56 clocks preserve full line/ring3
and partial ring/all maps. Measured default consumed-byte gaps have minimum
6 and median 9 processor clocks; no fixed 10x ratio is established. These
pacing settings are experiments, not silicon-throughput claims.

The initial period-20 external timer cases reached host read timeouts,
including line. The fourfold timeout diagnostic is historical and was
insufficient per read; the successful 40-second control below supersedes
its missing-wake interpretation. Preserve direct fast defaults and keep
each repair separate. Final timing and full TVS1 must cover repaired RTL.

The first scheduler repair is **done**: 165 smoke tests, 331 full regression
tests, generic synthesis, strict docs, FPGA BRAM checks and the
54-case TVS replay pass against an isolated matching model. The subsequent repairs below complete the network investigation. User
confirmed failures should be pursued as RTL defects rather than changing
ISPY assumptions.
Its matrix records the parent revision from the dirty build;
the isolated model manifest's source hashes identify the actual repaired RTL.
External timer capture identifies the next concrete defect: clock1=5 and
head Time.s=4005, but cached tnext1 contains the head workspace address
#80000174, causing premature firing. The captured DIST deletion identifies
the StDistD4/StDistD5 read handoff; keep this repair separate from the
completed ALT flag repair.
`StDistD5` was missing from `use_rd_addr`, so it consumed the prior head
pointer instead of reading Time.s. The independent regression in
`tests/test_timer_delete_deadline.py` fails at clock 6 and passes at 201
when only this read is restored. This repair is **done**: 165 smoke and
333 full regression tests pass, as does strict documentation. Synthesis is
deferred to the final batch gate under the recorded user authorization.
The same audit finds a separate missing `StTaltwt2` read: TALTWT must read
State.s after writing its selection word (t414b.occ 1675–1683). An isolated
ready-skip-guard regression fails before and passes after adding that read.
This repair is **done** in `tests/test_taltwt_ready.py`: 165 smoke and
335 full regression tests pass, along with generic synthesis and FPGA BRAM
checks. Final TVS1 must cover both timer-read repairs together.

START ownership transfer repair is **done** in `rtl/t425/link_port.v`. Appendix
section 2 requires START to poll already-received bytes in link order. The
previous handover kept a retained byte excluded from bootstrap selection;
an independent START-only first boot followed by a held lower-link control
byte demonstrates the defect. Preserve retention and no ACK during the
first boot, then release the port's retained shadow on explicit handover so
the still-held wire byte can enter the next bootstrap. Revise post-START
winner assumptions in the retained-input and boot-handover harnesses; retain
their normal input, DMA retirement and exact-once ACK coverage. Keep this
repair in its own commit with its independent full-core regression.

The external-timer line capture delivers all three complete host replies.
The unchanged-host control with 40 seconds per individual read **passes**
the exact full line map: 10,617,690 cycles in 32.592 seconds, period 20,
zero byte delay. Only the ignored transport timeout changed; the prior
16-second individual timeout was shorter than the response and the host's
negative-return handling corrupted collection. Results are retained in
`sim/build/ispy-investigation/host-40s-control/results.md`. The START repair now passes exact full ring/ring3/all maps on the virtual
zero-delay baseline (`start-virtual-baseline/results.md`). Topology tests
now require all full maps. 165 smoke, 336 full regression tests, generic
synthesis and strict docs pass; the first gate only failed obsolete partial
map assertions. Independent START and six handover tests pass. Finish
FPGA checks and the final timing matrix
with adequate per-read allowance and full TVS1 on final RTL.

Final timing validation is **done**: all32 cases in
`sim/build/ispy-investigation/start-final-timing/results.md` pass exact full
maps with both exits0. Four topologies × two timer policies × delays0/14/28/56,
max3 harnesses, external tickperiod20 and40s per individual hostread. Source
hashes stayed unchanged; executable fingerprints match the build manifests.
No failure is attributable to the tested link delays; this does not establish
serial-link timing equivalence. Final fullTVS1 replay is **done**:54/54 full cases,3,179,360 input packets,
no byte mismatches/missing/extra output,3 workers. Matrix and source hashes
are at `sim/build/ispy-investigation/start-final-tvs1/results.md` and JSON;
the isolated model manifest matches the final22 source files. Summed case
durations are973.680seconds; this is local simulator work, not GH minutes.
Its revision label precedes the host-only commit; model source hashes bind
it to the tested final RTL.

The external-timer control also exposed a map-reader defect: ISPY's padded
part identity `T425a- 0` was skipped by `parse_map`. Accept its documented
field width while preserving exact node/link checks. Independent captured
map fixtures in `tests/test_ispy_map.py` check all nodes and reject partial
maps. This reporting repair is **done** separately from START: 165 smoke and
338 full regression tests pass. RTL is unchanged from the passing synthesis
and FPGA checks.

The earlier host control was introduced at623fccb as opt-in
`T425_READ_TIMEOUT_MS=40000` in `tb/verilatorlink.c`, affecting ReadLink
alone. The independent real-socket regression checks short default waits,
delayed successful reads with the override and invalid-value fallback.
This temporary workaround was committed separately and is superseded by
the simulator-time protocol below. The repository-built
host integration control **passes** the complete external line map with the
environment setting alone:21,945,327 cycles in73.398seconds, both exits0
(`repo-timeout-control/results.md`). Final timing used the equivalent ignored
40-second control. 165 smoke and340 full regression tests, final generic synthesis, FPGA
BRAM checks, strict docs and the full54-case TVS1 replay pass.

Next work is the requested CI pilot strategy above/below: select an external
suite URL/checksum and measure actual GitHub runner setup/build/execution
before enabling recurring TVS1. TVS2 and physical Phase8 remain deferred;
physical serial-link timing, device fit and board operation are not covered
by this simulation matrix. Preserve default fast links and all full-map
regressions. The ignored restart notes and Hindsight record this checkpoint.

### Simulator-time host read deadlines — done

Replaced the wall-clock read workaround with simulator-time expiry using a
negotiated demand-read protocol shared by all three socket
harnesses (`tb/tb_ispy.cpp`, `tb/tb_ispy2.cpp`, `tb/tb_ispy_net.cpp`).
`V` negotiates version 1; `r` carries bytecount and timeout microseconds;
`d` returns requested bytes and `t` terminates every read with success/expiry.
Keep legacy raw clients on their existing push protocol. `P/p` tests buffered
readiness without consuming data. A single simulated cycle deadline applies
to the entire read, including partial data; ordinary expiry returns actual
bytes or zero, avoiding ISPY negative-return buffer corruption.

Use declared nominal processor MHz for conversion; keep simulated time
monotonic across reset and include bytes at the deadline boundary. Keep a
separate configurable monotonic wall watchdog for a hung/broken transport;
remove T425_READ_TIMEOUT_MS. Test boundary/partial/queued/fragmented reads,
slow versus fast simulator execution and distinct watchdog failure. Run full
regression, exact maps under both timer policies and required synthesis before
committing. RTL and the TVS1 harness are unchanged; the previous full 54-case model
manifest still matches all 22 source files, so fullTVS1 coverage remains
applicable. Current gates: 165 smoke, 354 full regression and generic
synthesis pass; all 16 focused protocol tests pass, including 5 actual RTL
checks. The no-override 32-case timing matrix passes exact full maps for all 32 cases
(four topologies × two timer policies × delays 0/14/28/56), all check/harness exits 0,
max 3 harnesses and default 300000 ms wall watchdog. Longest wall run 110.228 s.
Evidence: `sim/build/read-deadlines/timing/results.md`/JSON; provenance
separates model RTL+harness+header inputs from the independently compiled
C host transport, with matching source and executable hashes. Strict docs,
independent client/server review and diff checks pass. No RTL or third-party
sources changed. All required gates passed before the feature commit.

Next: preserve simulated deadlines as the default, including zero/partial
expiry counts and mandatory terminal markers. Wall-watchdog failures are
transport failures, not simulated timeout evidence. Keep the declared clock
consistent with the intended processor frequency when configuring experiments.
The CI feasibility pilot below, TVS2 and physical Phase 8 remain deferred.

### CI feasibility follow-up (requested; not enabled)

The final prebuilt-simulator replay took 358.167 seconds with 3 workers while
`make test` ran concurrently; summed case times were 978.398 seconds. Timing
is retained in `sim/build/tvs1/timing.json`. This excludes compilation and
GitHub setup; no GitHub Actions run has measured usage yet. The restored
origin is a local bundle.

Add a manual full-suite pilot after selecting a durable external TVS download
and checksum. Publish `results.md` via GITHUB_STEP_SUMMARY and upload JSON,
logs and failure traces even on failure. Measure setup, build, execution and
whole-job elapsed time on the actual runner; compare 1 and 3 workers within
one job before selecting PR samples and full-run frequency. Keep the suite
external and cache builds only with complete source/tool/parameter keys.

### Selectable single-word shifter — done (original API superseded below)

User requested independent functional-block timing and algorithm choices,
starting with the shifter. `rtl/t425/t425_shift.v` implements logical SHL/SHR
with `CYCLE_ACCURATE`; the core, hardware and network wrappers expose
`CYCLE_ACCURATE_SHIFT`, default `0`. Accurate execution latches at final-opcode
decode, shifts one bit for every unsigned-count clock, then commits once:
`n + 2` clocks excluding prefixes and fetch waits (T425 table 11.11).
Do not truncate counts above 32 or stop after zero. Long shifts remain atomic
under the existing instruction-boundary scheduler and engine pumping policy.
Appendix section 4 omits shifts from its interruptible list; the datasheet
58-clock Event response bound for oversized counts remains unestablished.
LSHL/LSHR have separate piecewise timing (table 11.12) and are outside this step.

`tests/test_shift.py` covers both block modes; `tests/test_shift_core.py` checks
144 accepted-decode-to-commit timing/value/alignment scenarios and two huge-count
reset cancellations. `run_sim.py --cycle-accurate-shift` isolates build caches.
All five ISPY topologies pass exact maps with external ticks every 20 clocks:
every node reports `T425a-20`, root rates 4.7 MB/s and forwarded rates 2.0 MB/s.
At most three harnesses ran concurrently. Evidence:
`sim/build/shift-validation/ispy/results.md` and `results.json`, with complete
per-topology output and build fingerprints. These are parallel-interface rates,
not physical serial throughput. Passed: 165 smoke tests, 357 full regression
tests, generic synthesis covering both shifter modes, and strict MkDocs.
Gate logs: `sim/build/shift-smoke.log`, `shift-test-final.log`, `shift-synth.log`
and `shift-docs-final.log`. The first full run exposed missing module entries
in two explicit test source lists; both lists were corrected before the clean
full regression rerun.

Next timing work: extract separate multiply/divide reference latency tables,
choose independent implementation selectors (iterative/Booth/combinational
where applicable), and add independent execution-clock tests before claiming
accuracy. The subsequent stock-zero decision supersedes the original fast default; preserve separate timer source selection.
Full processor timing, physical serial timing, external TVS CI feasibility
pilot and TVS2 remain future/deferred work. The previous complete TVS1 result
predates this shifter feature; this step uses the full repository regression
and independent shifter tests rather than claiming a new complete TVS replay.


### Reference-oriented algorithms and instruction timing — initial batch done

First repair — done: named shifter/CRC selectors and a serial CRC datapath.
Stock defaults are zero, with serial SHL/SHR n+2 clocks and CRCWORD/CRCBYTE
35/11 clocks. Accelerated barrel/parallel algorithms take one decode clock.
`rtl/t425/t425_algorithms.vh` defines module-local constants; wrappers forward
both selectors. `scripts/run_sim.py` exposes `--shift-algorithm` and
`--crc-algorithm` and isolates accelerated caches. This replaces the old shifter
API. CRC stays behind INCLUDE_T800_OPS. Independent unit/core tests check results,
timing, pending register stability, reset cancellation and external timer ticks.

Repairs completed in separate fully gated commits:

- Aligned internal-RAM MOVE — done: real-time
  word copying reaches table 11.14's 2w+8 (16 clocks for16bytes, formerly80).
  Two-edge word pairs preserve aligned forward overlap, word-boundary wake
  journals and byte-ordered trace writes through wr_copy_word_o metadata.
  Virtual SELF_TICK scheduling retains the legacy byte path; external ticks
  continue during the hardware word path.
- Multiplier interface — done: direct accepted decode
  start and final iteration commit reach LMUL33. PROD short-A early exit is in place;
  ACWG 5.3.4 and T425 table 11.11 give positive b+4 and negative m+5, while
  MUL is bpw+6=38. The recovered T425C listing supports the early exit and
  the five-clock A=3 case. Zero's three-clock path is a decoder inference,
  not an explicit published formula. Naive recovered LMUL microstep counting
  differs from published33; follow the published timing without claiming that
  recovered clock accounting is resolved.
- Accurate instruction timing mode — done:
  including MUL38, DIV39, REM37 and data-dependent FMUL/PROD. Faster selected
  algorithms must remain faster. Recheck prefix and refill accounting before
  changing branch/call/return costs; the two-byte NFIX/J loop currently takes
  three clocks, whereas the reference basic J3 plus its prefix requires four.
- Documentation and final validation — done: full TVS1 replay with external
  TVS_DIR, 33 ISPY cases and all required gates passed. Harness concurrency
  stayed at or below three. Full ISA timing, physical links and CI runner-minute
  measurement remain future work.

Proposal artifacts and gate logs are under `sim/build/timing-work/`; they stay
uncommitted. Reference sources: local T425 datasheet tables 11.11/11.12/11.22,
ACWG 5.3.4, t414b.occ and the recovered decoded T425C listing. Do not copy the
external microcode or TVS into the repository.

First repair gates passed: 165 smoke tests, 360 full regression tests, generic
synthesis (stock core, accelerated core, C011/C012 and serial CRC), and strict
MkDocs. Logs: `sim/build/timing-work/selector-crc-{smoke,test,synth,docs}.log`.


Multiplier repair: `rtl/t425/t425_mul.v` now supplies the final sum before its
last iteration edge; `t425_core.v` starts it directly at accepted decode and
commits in StMul on that same edge. Native LMUL/MUL/FMUL33; PROD native
max(1,bit_length(abs(A)))+1 at95e2aee. The later accurate-mode repair supplies
MUL38, FMUL35/40 and positive/negative PROD overhead; that earlier native
interface commit alone does not supply those published costs. Independent block/core tests
cover 21,874 operations and 170 instruction cases. New tests are
`tests/test_mul_block.py`, `tests/test_mul_core.py` and corresponding tb files.
Aligned MOVE landed separately in beeb395.
CRC silicon replay at ae7d64e passed all 409,600 CRCWORD/CRCBYTE packets,
byte-exact/unmasked, with no missing or extra output. Matrix:
`sim/build/timing-work/crc-tvs/results.md` and JSON build provenance.

Multiplier repair gates passed: 165 smoke tests, 364 full regression tests,
generic synthesis and strict MkDocs. Logs: `sim/build/timing-work/mul-{smoke,
test,synth,docs}.log`. Full external MUL/PROD/FMUL/LMUL vectors also passed
all 281,600 packets byte-exact with no missing/extra output; matrix and source
provenance: `sim/build/timing-work/mul-tvs/results.md` / `results.json`.
The subsequent aligned MOVE and accurate-mode repairs are recorded below.


Aligned MOVE repair uses StMovePre/Rd/Wr/Post113–116 in `t425_core.v`,
VIRTUAL_TICK forwarded from top SELF_TICK, and wr_copy_word_o propagated to
all JSON harnesses. Positive aligned complete internal ranges take2w+8;
all other cases and virtual timers retain the old path. Focused tests in
`tests/test_move_words.py` / `tb/tb_t425_move_wake.cpp` / reset fixture compare
56 golden traces plus exact clock counts and real pin/link/timer interruptions.
The optional generic synthesis core now uses SELF_TICK0 to retain the new path.

Gotcha for future overlap work: +1 unaligned overlap disagrees with golden in
both modes and on pristine ae7d64e; the recovered high-level reference buffers
source words (t414b.occ865–932), unlike golden's forward per-byte reads. That
mismatch alone does not prove RTL is wrong. Resolve separately before changing
byte-copy semantics. T42511.5 says interruption rewrites the last word; the
existing nonduplicate resume policy is preserved here and remains a separate
silicon-visible timing/side-effect question. Details and baseline evidence:
`sim/build/timing-work/move-proposal/README.md`, focus/provenance JSON.
The accurate-instruction-timing whitelist (StPad120) is now implemented and
forwarded through wrappers and CLI. Final validation below records the new
full TVS1 replay and its source/mode provenance.

Aligned MOVE repair gates passed: 165 smoke tests, 368 full regression tests,
generic synthesis (legacy virtual and real word paths), strict MkDocs and a
final four-test focused rerun after making Verilator include discovery portable.
Logs: `sim/build/timing-work/move-{smoke,test,synth,docs,focused-final}.log`.
No full TVS1 replay is claimed at this intermediate repair; final replay follows
the accurate-mode integration.


Accurate timing repair adds ACCURATE_INSTRUCTION_TIMING0/1 (default0) through
all processor wrappers, including serial boot. `scripts/run_sim.py` and
`scripts/run_tvs1.py` accept --accurate-instruction-timing0/1 and isolate caches;
TVS requires exact mode provenance and rejects stale/mode-less manifests.
StPad120 defers A/B/C/Error until target clocks, covering EQC/GT, long add/sub
and checks, TESTERR, MUL/PROD/FMUL/LMUL/DIV/REM/LDIV, defined long shifts/NORM
and bounded bit operations. The 792-case independent suite checks both modes,
all alignments, actual FMUL rounding, HaltOnError and cancellation immediately
before commit. Serial SHL/SHR and CRC are already timed; accelerated choices
stay faster. MOVE's word path remains SELF_TICK0 only to preserve virtual
per-byte quanta. Optional synthesis now enables accurate mode to retain StPad.

Coverage limits are explicit in docs/architecture.md: CALL/RET/J/CJ, LB/SB,
other memory/channel/scheduler paths and unaligned MOVE remain unaudited or
unrepaired for timing. This is a completed step toward cycle accuracy, not
whole-ISA timing certification. Future control-flow work must first resolve
prefix/refill accounting and CALL9 versus published7; byte memory needs actual
retirement timing, not early side effects hidden by padding. Zero PROD3 is a
recovered-path inference; BITCNT zero and out-of-domain shift/bit counts have
no published timing claim. Final full TVS1 passed 54/54 cases and 3,179,360 packets. The clean regression
and topology validation passed; this repair and validation batch are complete.


Final validation checkpoint: full external TVS1 in accurate mode1 passed all54
cases /3,179,360 packets byte-exact, unmasked, with no missing or extra output.
Matrix and complete source/executable/mode provenance are in
`sim/build/timing-work/final-tvs1/results.md` / results.json. The first374-test
regression found four serial boot build failures: parameter forwarding changes
Verilator's generated child specialization name. `tb/tb_boot_serial.cpp` now
includes the generated symbol-table header, which supplies the actual child
classes instead of hardcoding a t425_top header. The clean gates passed:
165 smoke tests, 374 full regression tests, generic synthesis and strict MkDocs.
Logs: `sim/build/timing-work/padding-{smoke,test,synth,docs}-final.log`.
FPGA BRAM checks passed for three hardware profiles and memory geometries
0/256/512/2048/4096 words; `final-fpga.log` records mapping before ABC,
without establishing fmax/device fit. All 33 ISPY cases passed exact maps and
both process exits: single external-clock case plus line/ring/ring3/all,
virtual/external timers and byte delays 0/14/28/56. Matrix and complete logs:
`sim/build/timing-work/final-ispy/run-20261012-022042/`. Two ISPY workers
ran alongside the one regression harness.

Next timing work: use docs/architecture.md coverage table and the internal-RAM
audit to resolve prefix/refill accounting before repairing J/CJ/CALL/RET;
optimize CALL memory sequencing toward seven clocks, then audit LB/SB effects
at retirement. Reference-check BITCNT zero, scheduler/channel timing and
unaligned MOVE interruption semantics. Do not override virtual MOVE byte
quanta or infer physical link timing from parallel-lane ISPY pacing. CI-minute
measurement still needs a durable external TVS download/checksum and a GH run.


### Historical control-flow and scheduler assessment at 4cc22cc

User scope clarification: retain native external-memory two-clock transfers.
The T425 external bus (minimum three processor clocks, configurable slower)
is phase 8 work. Audit internal-RAM instruction/control overhead separately;
do not add native bus wait states merely to emulate it.

Read-only baseline measurements at 4cc22cc in both accurate modes found basic
final-opcode-to-next-byte occupancy J2/CJ taken2/CJ not1 (word-end3), CALL11,
RET5, GCALL2, LEND continue13/exit8. Compare T425 basic J3/CJ4/2/CALL7/RET5/
GCALL4/LEND10/5 plus one per prefix. RET therefore needs no extra padding.
All final-opcode alignments and direct-transfer target alignments are covered.
Raw sources/commands/results: sim/build/control-timing-review/. The table and
accounting are in docs/architecture.md; do not use decode-to-trace alone.

Controlled scheduler fixtures (both accurate modes, internal RAM, no engine
traffic) found STOPP occupancy9 with queue1,11 with queue2,18 restoring low;
RUNP preempt18, enqueue1/2; STARTP3; ENDP>1 queue1=11, last=7. T425 table11.18
basic STOPP11/RUNP10/STARTP12/ENDP13 does not specify each queue subcase.
Synchronous already-armed high Event latency to first handler byte is23 at a
clean boundary,61 when requested just after accurate DIV begins,56 for SHL32.
Datasheet section6 typical19/max58 internal-memory latency makes DIV61 a
concrete timing gap. This harness excludes physical input synchronization and
transport load. Sources, hashes and raw indices: sim/build/control-scheduler-
assessment/scheduler/. Existing timer/event/scheduler focused suite passed11.

Repair order:
1. rtl/t425/t425_core.v StSaveW/StSnpRstN/StActR and scheduler queue reads:
   reduce routed low-page save/restore and internal-RAM activation overhead.
   Add Event request-to-handler tests with DIV/MUL/shift/MOVE residue, both
   priorities, queue sizes, fetch alignments and engine traffic. Preserve
   scheduling semantics, flags and exact write/commit traces; do not shorten
   long instructions by preempting them without reference support.
2. CALL/StCallw: direct safe internal stack writes and independently managed
   target prefetch. dec_br's old collision comment predates separate fetch
   hardware, but single mem_busy still serializes routed transfers. Test code/
   stack aliasing, pending engine work and self-modifying fetch invalidation.
3. LEND/StRead: optimize count/index access, avoid exit's needless same-word
   refetch, then target10/5 in accurate mode. Preserve timeslice resume target.
4. Add J/CJ/GCALL overhead with explicit prefix/refill/next-byte accounting;
   cover taken/untaken/word-end, target alignment, j0 breakpoint, Analyse and
   timer/Event diversion. Recheck prefix-crossing refill bubbles separately.
5. Once scheduler native overhead is reduced, time enqueue/STOPP/ENDP paths
   by reference subcase rather than padding every commit to one fixed number.

This assessment changes documentation and priorities only. No RTL repair is
claimed; full TVS1/ISPY need rerunning after the subsequent RTL changes. Each
repair retains its own smoke/test/synthesis-gated commit.


Additional scheduler audit priorities: StEngPump (core.v5104) waits for transport
quiescence before high requests; bound/test sustained engine work. Timer list
walks StInsT/StInsC and StDistD1 are atomic in RTL, while t414b.occ2157–2197
services high requests between InsertMiddleStep/DeleteMiddleStep iterations.
Investigate resumable timer-walk context and queue-length response tests before
changing priority checks; cursor state must survive high-priority execution.
Assessment documentation gates passed: smoke165, full regression374, generic
synthesis and strict MkDocs. Logs: sim/build/control-scheduler-assessment/.


### Scheduler save/restore repair — done

Direct scheduler access reuses core_regs CPU port only with no outstanding
mem_busy, armed ram_wr_o or engine command stall. StSaveW payload is shared
between bank writes and trace/routed fallback; restore reads suppress routed
rd_act only when direct access is eligible. Reset gating and load/engine bank
collision priorities are preserved. No native memory bus timing changed.
Accurate isolated Event DIV61→54, MUL60→53, SHL32 56→49, MOVE16 35→24;
RUNPpreempt18→11, highSTOPP restore18→12. New independent semantic-first
scheduler timing test and existing MOVE/virtual trace suites check flags,
zero-register restore, cursor state and reset. Main focused suite passed12.
Gates passed: smoke165, full regression375, synthesis and strict docs; logs
under sim/build/scheduler-repair/gates/. Next proposals remain isolated: resumable
real-time timer walks, transport fairness, CALL/LEND and control-flow overhead.


### Resumable real-time timer walks — done

StTimerYield123/StTimerRestore124 permit only high timer/link/Event service
after failed low insertion/deletion comparisons when VIRTUAL_TICK0. Final
link/unlink remains atomic. TimeIns5/TimeDel4 with canonical A/B/C travel
through the six standard save slots; DIST A is already FALSE per o.dist.
Private low frontend metadata survives high tin/dist scratch reuse and restores
before fetch, emitting exactly one original timer commit after completion.
SELF_TICK1 retains atomic golden trace grouping. External/native bus unchanged.
Full mem_core tests exercise insert/delete × timer/Event with high timer scratch
overwrite, save slots, queue chain/write order, deadline rearm and reset; no
forced body enable/read responses. Reference: t414b.occ667–769, o.dist1738–1761,
main2157–2197. Root review corrected saved DIST A from1 to0 and made public SaveBase.Iptr
authoritative on resume. High-handler successor edits are independently tested.
All gates passed after both corrections: smoke165, regression378, synthesis
and strict docs. Logs: sim/build/timer-repair/gates/. Next: transport pump fairness; CALL/LEND
optimizations and accurate control/scheduling overhead proposals remain isolated.


### Bounded real-time transport pumping — done

VIRTUAL_TICK0 alternates at most four registered transport issue pulses with
one CPU instruction/copy checkpoint. High timer/link/Event pending stops new
issue immediately; credit waits for engine dma_idle_o and previous eng_step0,
including TS_SEND's optional chained consume. Credit survives high service and
prefixes. Default virtual1 retains exact pump-to-quiescence golden ordering.
Top forwards new idle signal; five direct test mocks explicitly wire it.
Root review fixed off-by-one budgeting by including the old registered pulse
in the effective count and corrected fixture DMA priorities to1 (low).
Actual sustained256-byte TX/RX tests check handler progress, byte/order/address/
lane/data, request stability, max4 pulses, DMA retirement, exclusivity and reset;
Event during accurateDIV responds56 synchronous clocks. This is not a universal
physical pin/externally stalled memory bound or Inmos four-step microcode claim.
Required gates passed: smoke165, full regression379, synthesis and strict docs.
Logs: sim/build/pump-repair/gates/. Next safe activation/STOPP, CALL/LEND, accurate
branches and safe activation/STOPP improvements; no universal scheduler padding.


### Scheduler activation and STOPP — done


Status: safe internal-port repair implemented and independently verified;
universal Table 11.18 timing is deferred pending reference reconciliation.

The final SaveRegisters edge writes the reserved register bank and can also
issue the new process's Iptr read on the existing user-RAM port. StActR consumes
that registered response instead of starting another sequencer transfer.
STOPP/active STOPERR can write internal Iptr.s in decode, with normal write
metadata; external/reserved addresses and busy ports retain routed transfers.
The new fast write is disabled during reset. Fetch invalidation includes it.
No new FSM states, trace-padding states, or memory ports are introduced.

Reviewable files: rtl/t425/t425_core.v, tb/tb_scheduler_overhead.cpp,
tests/test_scheduler_overhead.py; optimization.patch applies only this change
against base.v (which includes the root's timer-resume and fair-pump repairs).
Root owns gates and any commit. The original tb_scheduler_overhead.cpp and
run.py are isolated reproduction artifacts; they do not replace tracked files.

Next reference work:
1. Reconcile datasheet section 11.1.3/Table 11.18 with recovered T425C
   RUNP paths 1AC/1AE and queue tails 13C/13D/136/137. Establish whether each
   microword, memory request, and common 124/AC/Next tail consumes one clock.
2. Count STARTP paths 2BA/94/96, STOPP paths 28D/F4/F6 and dequeue/restore,
   and ENDP 29A/E0/E1 through successor byte acceptance. Include priority,
   empty/singleton/multiple queues, and NotProcess save descriptor.
3. Obtain a silicon/emulator discriminator for enqueue-empty vs nonempty
   and high vs low priority. Keep prefixes, final opcode, architectural
   commit, and next accepted byte separate; do not add activation/fetch twice.
4. Only then implement accurate-mode subcase occupancy. Existing table-budget
   experiment is an ignored model-policy experiment, not an adoption proposal.

Locked decision proposal: preserve reference-supported scheduler variation;
unqualified table entries do not justify uniform padding across all paths.

Required integrated gates passed: smoke165, regression380, synthesis and strict docs. Logs: sim/build/scheduler-overhead/gates/. Next CALL/LEND then branch/prefix overhead; final full TVS1/ISPY replay after all RTL.


### Internal CALL/LEND control records — done

rtl/t425/t425_core.v states117/118/119/121/122 use existing port-A strobes.
CALL emits four ordered stores and commits on fifth edge; demand refill gives7
basic clocks. Accurate LEND continuing10/exiting5 includes successor refill;
native continues faster. Fast selection requires full internal user record,
free port and idle engine; once selected, completes atomically despite engine
arrival. Reserved/external fallbacks unchanged. New control writes participate
in both iword and prefetch invalidation. mem_core comments now describe bounded
pumping and engine/fetch arbitration accurately.

Tests: tests/test_control_records.py, tb/tb_control_records.cpp and
tb/tb_control_record_probe.cpp. Full golden/write-order comparison, allaligns,
nonzero/nested calls, code aliases, count0/1/2/sign cases, reset everynewstate,
engine guards/arrival, slice continuation and virtual timer quanta. External
read-zero stub cannot be compared with RAM-backed golden external records;
that is existing backend behavior, not a new instruction mismatch.

Required gates passed: smoke165, regression385, synthesis and strict docs;
external TVS1 ALT/TALT byte-exact spot checks passed. Logs sim/build/control-rebase/gates/.
Next accurate J/CJ/GCALL and prefix refill; RET already5 with fetch. Final full
TVS1/ISPY/FPGA BRAM replay remains after last RTL.

Independent review found no concrete defect. Coverage does not exhaust partial records crossing RAM limits or reset after every later CALL store; range/reset guards reviewed directly. See sim/build/control-rebase/independent-audit.txt.


### Branch and prefix timing — done

rtl/t425/t425_core.v StControlPad127 accounts for target refill: accurateJ3,
CJtaken4/not2 includingbyte3, GCALL4; RETunchanged5. Decode prefetch is gated
by accepted opcode so diverted/j0/slice paths do not claim branch timing.
Ready-edge prefix adoption and byte3 branch-tail successor prefetch make
NFIX/J loop4 across both tested placements. Native mode remains faster.

Tests tests/test_branch_timing.py and tb/tb_branch_timing.cpp reuse control
records fixture configurations, compare all opcode/target alignments and
full golden write traces, repeated loops, reset bothpadedges, Analyse, engine
arrival, highEvent/timer/j0/slice decode diversion, and virtual timer parity.
Required gates passed: smoke165, regression389, synthesis and strict docs;
independent review found no concrete defect. Logs sim/build/branch-rebase/gates/.

Final replay and the subsequent memory/fetch ownership repairs are recorded
below. The earlier branch candidate is retained as historical evidence.


### Pending-transfer response ownership — done

Final FPGA validation of1fde1e5 found3 combinational dependencycycles in
optionalSELF_TICK1 profile (defaultSELF0 andaccurate-stockSELF0 passed).
Accepted-decode/prefetch issue fed live request routing back into body_en
through ready_xfer and mem_arb's unlatched request-cycle response winner.
Raw/accepted target split and core-only latched mux experiments each failed
the same unchanged detailedcheck; both are excluded.

rtl/t425/t425_core.v now selects completion readiness from mem_xaddr,mem_xpf,
mem_xwr and requires mem_busy. rtl/t425/mem_arb.v qualifies CPU/engine ready
with granted/sel; request payload priority is unchanged. No new registers,
states or nativebus cycles. Removed unused owner_cpu wire. tb/tb_mem_arb.v/.cpp
held-ready publicinterface test reproduces3 prematureacks onoldRTL and
passesnewresponseowner logic plusallpreviouschecks.

Required root gates passed: smoke165, regression389, generic synthesis,
strict docs and fullFPGA profiles/geometry/accurate-stock checks; logs
sim/build/prefetch-feedback/gates/. Root standardFPGA default/optional/sync-tick profiles and RAM geometries pass,
plus accurate1 stockalgorithms profileBRAM1. Agent9focused branch/control
methods pass in3profiles; old/fixed held-ready discrimination proved independently.
Candidate1fde1e5 fullTVS stoppedincomplete and9ISPYmodels builtbutnotrun;
retain evidence sim/build/control-scheduler-final/candidate-1fde1e5.txt.
The structural repair was committed as `a601844`. Its external replay exposed
a separate speculative-fetch defect; `3f1c13d` and final validation below
supersede that candidate. External TVS remains outside the repository.


### Speculative fetch ownership — done

Final accurate-mode TVS1 at a601844 passed54/54 cases and3179360 packets
with source hashes matching that revision. Final ISPY matrix passed32/33;
fully connected external-timer delay0 stalled at root probe. A diagnostic
rerun of the same binary passed; a second reached the node1 probe before a
12M-cycle cap, with correct decoded firmware and byte streams matching the
passing run. The original root-probe stall is not yet causally explained.
Preserve original matrix and diagnostics under sim/build/control-scheduler-final/.

Focused branch fixture proves a completing speculative fetch can be invalidated
by engine activity while StControlPad retains br_pf. StFetch then suppressed
demand fetch and decoded stale architectural read data (LDC7 becameJ0).
rtl/t425/t425_core.v now derives speculative fetch ownership from matching
pending transfer or marked valid buffer, independently of marker lifetime.
Matching pending fetch is adopted at ready or explicitly waited for; discarded
words require a demand read. No extra clean-path cycle or ready feedback added.

Repair and final validation are complete. Keep the original failure and
isolated old-versus-new discriminator; passing replay does not supply the
missing causal trace of the original network stall.

Regression additions in tests/test_branch_timing.py and
tb/tb_branch_timing.cpp cover ready-edge invalidation for J/CJ/GCALL, stale
sequential markers and six-edge held responses in native, accurate and
virtual profiles. Independent current-patch review found no outstanding
defect; older review of marker-dependent ownership was superseded.

Root gates passed for this repair: 165 smoke tests, 392 regression tests in
555.456 seconds, generic synthesis and strict documentation. Standard FPGA
profiles/RAM sizes and the accurate-stock profile pass; the latter maps one
BRAM for 1024 words. Logs: `sim/build/prefetch-ownership/gates/`.


### Final control/scheduler validation — done

| Commit | Repair |
|--------|--------|
| `935af42` | Scheduler register save/restore |
| `5bd6709` | Resumable real-time timer walks |
| `c4bc794` | Bounded real-time transport pumping |
| `cdc4397` | Internal activation and STOPP port bubbles |
| `e03ab89` | Internal CALL/LEND records |
| `1fde1e5` | Branch timing and prefix refill |
| `a601844` | Latched memory-completion ownership |
| `3f1c13d` | Live speculative-fetch ownership |

Each repair passed smoke/test/synth before its own commit. Final RTL is
`3f1c13d`. Fresh accurate-mode TVS1 passes all 54 cases and 3,179,360 input
packets, with no sampling or masks. Its raw revision `a601844` and dirty flag
reflect a precommit start; recorded source hashes match `3f1c13d`. The final
ISPY matrix passes all 33 exact maps with both process exit codes zero. Two
additional fully connected external-timer zero-delay runs also pass. Preserve
the original 32/33 matrix and its failure; the isolated stale-fetch defect is
proven, but the original network stall has no causal instruction trace.

Final artifacts under `sim/build/control-scheduler-final/`:

- TVS1: `tvs1-prefetch-ownership/results.md` and `.json`.
- ISPY: `ispy-prefetch-ownership/run-20261012-052641/results.md` and `.json`.
- Full output for all five topologies: `topology-output.md`.
- Source, executable, tool, reference and parameter evidence:
  `validation-provenance.json`, with raw metadata preserved.
- Standard FPGA profiles/RAM geometry: `fpga-prefetch-ownership/`; separate
  accurate-stock mapping: `fpga-accurate-prefetch-ownership/`. These are
  pre-ABC BRAM checks, not place/route or board validation.
- Documentation commit gates: `documentation-gates/`; 165 smoke tests,
  392 regression tests in 277.193 seconds, synthesis and strict docs pass.

Next work:

1. Reconcile priority/queue/common-tail scheduler costs against T425
   tables 11.17/11.18 and recovered scheduler paths. Keep uniform scheduler
   padding deferred until subcase clocks have discriminating tests. Start
   with `rtl/t425/t425_core.v` save/restore, run and queue states and
   `tests/test_scheduler_timing.py` / `tests/test_scheduler_overhead.py`.
2. Audit remaining LB/SB, channel/memory and unaligned-MOVE timing. Add
   record-boundary and later CALL-reset coverage in
   `tests/test_control_records.py`; preserve semantics, context/cursors,
   ordered writes and transport fairness.
3. Select durable external TVS provenance and run a GitHub Actions pilot
   using `scripts/run_tvs1.py` and uploaded matrices/logs. Measure actual
   setup/build/execution and total job minutes. Local aggregate case wall
   time was 1346.920 seconds under shared validation load; it is not GitHub
   usage. No GitHub run is claimed.

Native external memory remains two clocks; the physical T425 minimum of
three clocks belongs to optional Phase 8. TVS2 and board work remain deferred.
Whole-ISA cycle accuracy and a universal physical Event latency bound remain
unvalidated. Runtime validation used at most three harnesses in aggregate;
new builds used two compiler jobs. Never stage ignored artifacts,
`FINDINGS.md`, `docs/external/` or the user's `.opencode/`.


### Remaining scheduler timing and ISPY timebase — done

User approved completing the scheduler priority/queue timing audit and
using simulated elapsed time for ISPY throughput. Reference reconstruction
is under `sim/build/scheduler-reference/`: 39 paths/362 transitions checked
against raw T425C ROM, with one microcode word per processor period from
datasheet section 5.1.12. Queueing and switching have different budgets;
RUNP's published 10 is compatible with low-priority nonempty enqueue, not
a universal preemption cost. Fetch overlap depends on when Iptr changes.
Implementation and discriminating tests are complete in the gated commits below.

ISPY already measures throughput with target LDTIMER, not host wall time.
The shipped type32 firmware consumes one warmup byte, samples LDTIMER at
offset0xd7, receives256bytes and samples again at0xe5. The host reads its
16-bit duration and computes256e6/duration bytes/s. Root traffic is enqueued
as one complete257-byte frame before delivery, so host pauses cannot split
the timed block. Virtual timer quanta caused the misleading32M/433k values.

`scripts/run_sim.py --top ispy_net` now defaults to SELF_TICK0, with
`--ispy-timer external|virtual` and the legacy external alias. Direct build()
API defaults remain unchanged for existing functional fixtures. External
network harnesses reject an explicit nominal clock inconsistent with the
timer period; runtime tick_period20 gives1us ticks at20MHz. Legacy ispy
requires runtime --clk-mhz20, legacy ispy2 is virtual-only; network single/line
provide elapsed-clock equivalents. Pure CLI tests cover default/explicit/
legacy choices, separate caches and invalid configurations.

The ISPY configuration, clean scheduler paths and bounded continuation
checkpoints are committed and validated below.
Keep native external bus at2 clocks; no blanket table padding or shared
RUNP budget for asynchronous Event/link/timer entry. Keep each repair
separately gated, maximum3 RTL runtime processes, compilerjobs2 for newbuilds.


ISPY elapsed-time configuration is complete. Required root gates passed:
165 smoke tests, 396 full regression tests in310.224seconds, synthesis and
strictMkDocs. Public default network/single firmware reportsT425a-20 and
2.8Mbytes/s with exactmap and zeroexits; explicit clock/tick mismatch is
rejected before opening the socket. Evidence: `sim/build/ispy-timer-cli/`
(firmware/default-cli-evidence.json, gates/firmware-verification.log).
No RTL or third-party firmware changed in81da740. The separate scheduler
repairs below complete this timing batch.

### Scheduler priority/queue timing repair — done

Reference contract: sim/build/scheduler-reference/contract-notes.txt and
path-counts.txt, 39 paths/362 raw-ROM transitions. One recovered microword
per processor period, internal memory actions overlap that word, Next is a
flag, and target refill is calibrated against published control costs.
This is recovered Rev C inference, not independent silicon measurement.
No ROM/microwords are embedded in clean-room RTL.

Accurate clean opcode occupancy includes accepted final opcode through first
accepted successor BYTE. Enqueue varies by priority and queue: RUNP high8/9,
low9/10; STARTP high10/11, low11/12. Active low→high RUNP18, high STOPP restoring
low18, ENDP restoringlow19. STOPP own-queue singleton10/multiple11; ENDP
nonlast own-queue11/12 and last7. Preserve published unqualified ENDP13 as an
explicit unresolved table/revision discrepancy, not a measured silicon error.
Idle paths use bounded idle-entry accounting, not an invented finite successor.
Native timing remains accelerated; asynchronous callers are separate.

Files: `rtl/t425/t425_core.v`, `tb/tb_scheduler_matrix.cpp`,
`tests/test_scheduler_matrix.py`, `tb/tb_scheduler_safety.cpp`,
`tests/test_scheduler_safety.py`, `tb/tb_scheduler_alias.cpp`,
`tests/test_scheduler_alias.py`, and updated scheduler-overhead expectations.
Independent matrix passes1,728 fixtures (864 per mode), golden semantics before
path timing; native baseline unchanged. Safety passes29 Analyse pulse offsets,
hard/soft reset at fast END count-write, and80-clock elapsed saturation.
Alias36-case comparison passes both modes with real prefetch overlap.
The older overhead probe now measures dec_op_ok acceptance and receives the
selected accurate/native mode explicitly; held decode is not acceptance.
Required root gates pass: smoke165, full regression399 in289.796seconds,
synthesis and strictDocs. Standard FPGA profiles/geometries and accurate-stock
FPGA (oneBRAM) also pass. Logs: sim/build/scheduler-clean-gates/; test-final.log
is authoritative, the earlier398-case run records the corrected old probe failure.
Committed clean repair d2cf7bc; final external acceptance is recorded below.
Public elapsed-timer
ISPY configuration already shipped in81da740; no further CLI change is needed.

The stock1D MOVE and timer-walk checkpoints are complete below. Future IO/2D
and asynchronous activation/restore audits need independent reference and
occupancy evidence. Keep native external bus2, optional
physical bus3 deferred. No universal scheduler padding, whole-ISA timing or
physical Event bound claim. Preserve separately gated repairs and update the
initiative memory only after the phase outcomes are known.

### Bounded continuation checkpoint timing — done

Clean scheduler repair `d2cf7bc` is committed with the root's 399-test
regression. Continuation repair dca0a83 adds StSchedResumePad126 in
rtl/t425/t425_core.v; isolated proposal evidence remains under
sim/build/scheduler-resume-repair/.
Focused evidence passes12 MOVE cases per mode and16 genuine timer cases,
including native parity, external-source fallback and saved-successor redirects.
Two reset and two Analyse checkpoint probes are included; root strengthened
Analyse to one-clock pulses in the integrated harness; all pass.

Metric: inclusive checkpoint N executes on D(N-1) from accepted final opcode;
clean next BYTE cost N ends on D(N). STOPP/ENDP nonlast MOVE entry20/21
inclusive (D19/20), first source21/22; TimeIns first middle TLink21/22,
TimeDel20/21 inclusive. Do not charge the full MOVE/timer operation budget.
Only exact stock1DMove flag8 (Error/Halt allowed) with internal first accesses,
and realtimer private savedbank/matchingdescriptor/internalcursor qualify.
IO/2D/mixed/external fallbacks and native timing remain unchanged with no
new timing claim. Deferred high opcode emits once before low cursor work;
original low identity, public SaveBase.Iptr and ordered writes survive.

Files: `rtl/t425/t425_core.v`, `tb/tb_scheduler_resume.sv`,
`tb/tb_scheduler_move_resume.cpp`, `tests/test_scheduler_resume_timing.py`.
Root continuation fixture methods pass24 MOVE,16 genuine timer and4 checkpoint
reset/one-clock Analyse cases. Required gates pass: smoke165, full regression401
in729.662seconds under shared external-validation load, synthesis and strictDocs.
Standard FPGA profiles/geometries and accurate-stock FPGA (oneBRAM) pass.
Evidence: sim/build/scheduler-resume-gates/.
Fresh full TVS1 workers2 passed54/54 and3179360 packets with matching frozen
RTL dca0a83; nine fresh ISPY builds match it and all33 cases pass.
Artifacts: sim/build/scheduler-final/.
Preserve separate commits and distinguish recovered inference from silicon.
Next asynchronous/IO/2D/external path audits need their own reference and
semantic fixtures. Nativebus2 and optional physical Phase8bus3 remain separate;
no universal full-cycle-accuracy or Event-bound claim is added.


### Final remaining-scheduler and ISPY timebase validation — done

Accepted RTL: dca0a83097ad185666e2c9c82f997391525d0663; CLI81da740 and
clean scheduler d2cf7bc each have their own gated commit. Core SHA256
e49feab18bf7d006e51e2cfa1de3faff1813afb852f86be58183e9df4b982632.
Final TVS1 passes54/54,3179360 full byte-exact packets from external
/workspace/brustle-tvs, no masks/sampling/vendor additions. Matrix and
reference/executable/source fingerprints are under sim/build/scheduler-final/.
The raw precommit revision/dirty fields are preserved; source hashes match
accepted dca0a83. Aggregate case wall1492.046seconds is shared local execution,
not GitHub Actions usage. Final CI feasibility still needs an actual GH pilot.

Public CLI default accurate1 firmware passes T425a20/2.8Mbytes/sec and rejects
clock/tick mismatch. Two additional all/external0 cases pass before the fresh
33-case ISPY matrix (single control plus four topologies, bothtimer policies,
delays0/14/28/56). Fresh matrix passes33/33 exact maps and zero exits from
both processes.
Artifact: ispy/run-20261012-112147/results.md; raw output for all five elapsed-
timer topologies is collected in topology-output.md.

Final root gates pass smoke165, regression401 in283.426seconds and synthesis.
Standard default/optional/sync-tick FPGA profiles and RAM0/256/512/1024/2048/4096
pass; accurate1stock profile maps oneBRAM. Strict docs and final provenance
are verified before the documentation commit. validation-provenance.json ties
TVS/ISPY/source/executable/reference/tool hashes to accepted code and records
raw precommit metadata unchanged. Preserve source immutability and maximum3 aggregate
harnesses; never stage the external TVS, build evidence, FINDINGS or .opencode.

Next after closure: audit asynchronous Event/timer/link caller occupancy and
valid IO/2D continuation branches independently; RUNP opcode budgets are not
shared interrupt bounds. Audit LB/SB, channel/memory retirement and unaligned
MOVE timing with semantic/write/cursor fixtures before new accurate budgets.
Use scripts/run_tvs1.py in a GH pilot with external TVS_DIR, immutable suite
provenance, uploaded matrices/logs and measured setup/build/execution/job
minutes; do not infer GitHub usage from local aggregate case time. Native
externalbus2 remains accepted; optional physicalbus3, TVS2 and boardwork defer.


### Parallel-link receive transfer bubbles — done on experimental branch

Branch: `experiment/link-transfer-bubbles`, based on final scheduler docs
`4b0c734`. User approved the first optimisation only: remove redundant DMA
launch overhead, preserving ACK after memory retirement and bounded transport
pumping. `rtl/t425/link_port.v` offers a fresh wire byte to consume arbitration
on the same step that captures it into the existing empty receive buffer.
CPU tokens, pending DMA, retained boot bytes and occupied buffers preserve
their existing ordering; no extra buffering, early ACK or consume chaining.

New `tb/tb_link_throughput.cpp` / `tests/test_link_throughput.py` check complete
256-byte receive, send and simultaneous traffic, memory stalls, pump pauses,
TX ACK backpressure and reset of an outstanding receive. A CPU ResetRequest
also waits for write retirement with the pump paused. Baseline HEAD source
and measurements are under `sim/build/link-bubbles/`: two-clock RAM isolated
RX gap 4, TX gap 4, duplex gap 5. Fresh elapsed-clock accurate-mode single ISPY
reports 4.3 MB/s versus baseline 2.8 MB/s. Candidate RX gap 3 and 768 clocks for
256 bytes (baseline 1024); TX gap 4/1024 and duplex gap 5/1280 unchanged.
The initial native-timing exploratory run was superseded by accurate-matrix
validation; retain its partial results as exploratory evidence only. These are effective parallel payload
rates, not physical serial rates or a whole-core timing claim.

Root gates pass: 165 smoke tests, 409 regression tests, synthesis and strict
documentation. The 13 focused cases and the 17-case accurate elapsed-timer
topology/delay matrix pass; source/executable fingerprints and benchmark
comparison are under sim/build/link-bubbles/.
Keep this experiment on its branch. Next, review it for integration; measure
TX launch overhead independently before any further transport changes.
Buffering, word packing and broader transport scheduling changes require
separate measured work and remain deferred. Full external TVS1 was not rerun
for this branch; its previous acceptance retains its original source revision.

Validation gotcha: `tests/test_ispy_topologies.py` invokes the public CLI
(default elapsed ticks) but then executes the historical unqualified object
paths. For this experiment those five virtual-model paths are explicitly
rebuilt from candidate RTL before the full gate; the separate accurate matrix
uses fresh tagged models. Follow up by making that test use the executable
reported by its build, with an explicit timer policy, in a separate repair.

### Documentation review and published source errata — done (2026-10-14)

Branch: `work/documentation-review`, based on main `2c1c5cc`. Installed and used
`tech-doc-style` and the Acorn reviewer from philpem's published gist. Harvard
author-date citations take precedence over the reviewer's bibliography rule.

Published pages now use self-contained findings and tracked tests rather than
FINDINGS.md, ignored reference downloads, temporary extracts, historical build
logs or personal workspace paths. Reproducible commands explain generated
outputs. `docs/reference.md` has verified author/edition metadata and stable
citation anchors. `docs/reference-errata.md` publishes eight source corrections,
qualified interpretations, reference gaps and repository reading errors.
Source mistakes, undefined-result compatibility and recovered timing inference
remain distinct. Current attached memory/DMA support is documented; physical
board clock/pad/device-fit/timing qualification remains open.

User requested documentation-specific verification after questioning the full
regression. `AGENTS.md`, `docs/maintenance.md` and `docs/verification.md` now
require strict MkDocs, diff/link/citation/tracked-file checks and changed-example
validation for docs-only commits. Code, test, build, CI and hardware-manifest
changes retain smoke/test/synthesis gates. The already-running full regression
was stopped intentionally; no complete regression or synthesis pass is claimed.
Smoke had passed (165 tests). Final documentation gates passed: strict MkDocs,
`git diff --check`, citation anchors and tracked evidence links, 15 shell syntax
examples and assembly of all five newly documented test-image build inputs.

Pre-existing local PLAN addenda and `.opencode/` remain outside the commit.
Only this review's PLAN decisions and handoff are staged with its documentation.
No RTL/test/build-script changes, merge or push are part of this work.

Next steps, if separately authorised:

- Qualify board clock/pad constraints and actual physical memory/DMA timing;
  start with `docs/hdl-user-guide.md` and `docs/design/phase8-mem-bus.md`.
- Resolve CWORD negative-bound interpretation using independent reference or
  silicon evidence before changing `tools/golden.py`, `rtl/t425/t425_core.v`
  or `tests/test_debug_ops.py`.
- Add discriminating regressions for empty-word ReadyRequest and zero-count
  hard input in `tests/test_channels_golden.py`, and a zero flag-bit status
  write preserving an already-set ready flag in `tests/test_c011.py`. Current
  C011 stimulus 0x03 does not prove its zero-bit assertion. See the published
  errata page for exact scope; these test/semantic changes need the full gates.
- Keep public source citations and errata evidence current as features land;
  private scratchpad IDs and ignored logs must not become published dependencies.

### T425 gap analysis and T805 preparation — analysis done (2026-10-14)

Read-only implementation/reference/test audits completed for source organisation,
T425 debugging and T805/FPU preparation. Published handoff:
`docs/design/t425-t805-gap-analysis.md`. No RTL, test, build or manifest change;
no directory migration or FPU implementation is claimed. Phase 6 FPU remains
deferred pending the exact FP specification; T425 debug qualification and source
migration are proposed next work. Physical Phase 8 qualification remains open.

Scope decision: preserve T425 behaviour and the existing trace/native-bus/FSM
contracts. T805 compatibility must distinguish instruction semantics,
CPU/FPU concurrency, timing and physical interfaces; FPU presence alone is
insufficient. The suggested directory layout is a proposal, not an implemented
or locked path migration.

Next steps:

1. Inventory sources per top; replace flat globs in `scripts/run_sim.py` and
   `scripts/run_tvs1.py`; audit evidence hashes in TVS/release/FPGA scripts.
   Move files mechanically using the design note's groups, preserving headers,
   module names and FuseSoC target names. Update `Makefile`,
   `rtl/t425/t425.core`, `scripts/run_quick_checks.py`, embedded paths in tests
   and live documentation. Review source inventories and rename diffs; run
   smoke/full tests/synthesis plus affected FuseSoC and docs checks.
2. Extend direct RTL debug evidence: high/low breakpoint banks and stalls;
   independently due H/L timer disable/enable; Analyse versus error-halt link
   DMA/read/ACK behaviour; precise halt snapshots; stock debug clock counts.
   Start from `tests/test_debug_ops.py`, `tests/asm/sec_debug.asm`,
   `tests/test_analyse_bootstrap.py`, `tests/test_branch_timing.py` and
   `rtl/t425/link_engine.v`. Existing J0 branch tests only enter the swap path;
   no new link-halt defect is established. D register introspection is scratch
   state, while E and Status have functional uses; incidental silicon D/E
   contents remain unqualified.
3. Define device/opcode/selector profiles in `tools/tp_isa.py` and propagate
   through model, wrappers and runners. Existing optional T800 integer group
   is implemented but off by default. T805 identity is 10–19; wrapper identity
   exposure and device-specific `fptesterr` semantics are required.
4. Extract exact ACWG/T805 FP semantics before RTL: typed three-entry stack,
   rounding/FP_Error, memory order, synchronisation and internal preemption
   save. ACWG PDF is scanned; use page inspection/OCR, not empty text extracts.
   Reconcile selector-table uncertainties. Add an exact numerical oracle and
   FP observation/completion contract alongside the unchanged T425 trace.
   Then stage FP state/load/store/control, conversions/comparisons and
   arithmetic with concurrency/preemption/reset tests and synthesis/area gates.
5. Audit T805 interrupted-MOVE word-boundary/rewrite rules and system/memory/
   link timing separately. Keep CWORD negative-bound and channel/C011
   qualification questions explicit; do not alter their semantics in this pass.

Published the verified T425 sections 3.8/3.9 Error-reset wording discrepancy
in `docs/reference-errata.md`, with the conditional reading and tracked model/
RTL evidence. This audit adds no silicon evidence or full-regression result.
Documentation gates: strict MkDocs and diff/link/citation/tracked-evidence
review required. Preserve pre-existing local PLAN addenda and `.opencode/`.

### T425 source organisation and debug qualification — done (2026-10-14)

User authorised executing source migration and all T425 debugger qualification
work in docs/design/t425-t805-gap-analysis.md. Tracked todo list is
`docs/design/t425-structure-debug-todo.md`. Mechanical migration is isolated from
behavioral repairs; preserve module/API/FSM/trace/native-bus contracts. Root
reviews agent proposals and runs mandatory smoke/full/synthesis before commits.
Three independent tasks: root source migration, isolated breakpoint/timing
qualification, isolated due-timer/link-halt/snapshot qualification. Root owns
integration, documentation, PLAN, gates and commits. Pre-existing local PLAN
addenda and .opencode remain untouched and excluded from staged changes.

User clarified TVS2 is available as the FPU oracle. Future FP preparation must
inventory its coverage before adding supplementary vectors/models; FPU/T805
implementation is outside the current source/debug task. Do not vendor external
TVS suites or publish private source locations. Record discriminating red/green
evidence for any repairs; qualify unresolved source interpretations explicitly.

Source migration implemented and frozen for root gates: all 31 Verilog files
moved, both headers retained, only core/stub source-path comments changed.
`scripts/rtl_sources.py` supplies explicit inventories; Makefile/FuseSoC/test
paths and quick old/new rename selection are updated. TVS/release hashes cover
moved adaptor/simulation sources and the inventory helper. Root reviewed HDL
content diffs. The 75 focused checks, strict lint and strict MkDocs passed;
FuseSoC lint, memory-attached-lint and root `make hdl-check` lint/synthesis
passed. Root smoke (165 tests) and synthesis passed; full `make test` is still
running. No debug changes were installed in root during these gates.

Isolated debug proposals qualify 512 breakpoint round trips including native
external-ready stalls; accurate BREAK is 9/11 and enabled J0 is 11/13 clocks;
`testj0break` takes two and timer enables six execution clocks. Root due-timer
RTL tests arm real H/L TIN queues, advance 1024 external ticks (hi 1024/lo 16),
then wake a controller through Event to enable only one queue. The other stays
pending. Native and accurate modes pass, including primary EQC124/125 namespace
protection; removing the disable instructions fails the independent scoreboard.
The halt proposal fixes missing IN as an Analyse point, inhibits new output
DMA reads, services links autonomously after CPU halt, retains error I/W
snapshots and separates golden architectural stop from scheduler idle.
End-to-end error-halt input/output tests qualify three DMA transfers/ACKs,
ordered stable bytes and no CPU trace. Branch/scheduler Analyse snapshots are
tested as the existing policy after instruction control flow, with silicon
sampling-order ambiguity explicitly published; prefixed error I uses a final
opcode plus two convention. Root integration, review, gates and commit remain
pending.

Source migration qualification complete: root smoke 165 tests passed; full
`make test` passed all 518 tests without skips in 1928.825s; `make synth-check`
passed. Root actual FuseSoC `make hdl-check` lint/synthesis and focused
memory-attached-lint passed. Strict MkDocs and diff checks passed; source
inventory/rename/hash evidence and all live references reviewed. This milestone
contains no RTL execution change. Commit it with its own PLAN update while
preserving the 549 pre-existing local PLAN additions.

Next debug stage is already assembled and reviewed in an isolated qualification
checkout. Parent-run focused 50 tests passed in 136.764s, smoke 169 passed,
lint/synthesis/FuseSoC passed, and full regression is running against a frozen
362-file executable/test/build input snapshot. Install the exact qualified
changes after this source commit and verify the snapshot and path set before
committing. Update the checklist and handoff with final cumulative results.

### T425 debugger implementation and qualification — done (2026-10-14)

Source migration committed as `804a9ad`. Reviewed debugger proposals are now
installed in root, with all 362 executable/test/build inputs and source path
sets matching the frozen qualification checkout exactly. Parent focused 50,
smoke 169, lint, synthesis, FuseSoC lint/synthesis and strict MkDocs passed.
Full cumulative regression passed all 535 tests without skips. Root installation
sanity checks cover the golden stop lifecycle and source inventory; all qualified
inputs match the installed tree exactly.

Implemented and tested:

- Breakpoint bank/priority/stack/Iptr ownership: 512 independently scored
  round trips, all opcode/target byte offsets, disabled J0 versus forced BREAK,
  internal stalls and genuine native external ready delays. Stock clean
  internal BREAK occupies 9/11 clocks and enabled J0 11/13. Accurate writes use
  the existing direct RAM port; external banks and native mode stay routed.
- Accurate `testj0break` takes two and timer enables six execution clocks.
  Timer-enable side effects occur at retirement and require OPR function,
  avoiding EQC124/125 aliasing in the shared padding state.
- `tests/test_debug_timers.py` arms genuine TIN H/L waiters, advances 1024
  external ticks and uses Event to enable one overdue queue while the other
  remains pending for 512 further ticks. Native and accurate modes pass.
- Analyse now includes IN and inhibits new output DMA reads without cancelling
  issued requests or offered bytes. `link_engine.analyse_i` is connected in
  every instance; top supplies autonomous steps after CPU halt. Error-halt
  input/output fixtures prove three exact DMA transfers/ACKs, stable ordered
  data and no post-halt CPU trace. Root explicitly initialises the new fixture
  input. Golden debug stop remains distinct from idle and drains transport
  without CPU scheduling/fetch; reset/start clear it.
- Error I/W snapshots survive Analyse reset; single-byte ADC uses opcode+2.
  Prefixed final-opcode+2 and seven Analyse branch/scheduler cases are tested
  compatibility policies, with unresolved silicon sampling explicitly recorded
  in `docs/reference-errata.md`. No new silicon result is claimed.

All checklist work and cumulative gates are complete. Keep the original 549
local PLAN additions and .opencode uncommitted. Subsequent work is T805 device/opcode
profiles and TVS2 coverage inventory before FP modelling/RTL; physical board
qualification and unresolved silicon snapshot timing remain separate scope.
No merge or push is part of this task.

Final debugger qualification complete: parent-run cumulative full regression
passed all 535 tests without skips in 1796.133s. Smoke passed 169 tests; focused
50 passed; generic synthesis, actual FuseSoC lint/synthesis and strict MkDocs
passed. Root installation sanity checks passed 17 tests. All 362 executable,
test and build inputs remained frozen and match the installed root tree exactly;
source path sets match too. Documentation changes after that snapshot do not
alter executable inputs. Diff, citations, heading anchors and tracked evidence
review passed. No required gate remains pending for this source/debug scope.

Checklist complete: `docs/design/t425-structure-debug-todo.md`. Source migration
is its own commit `804a9ad`; final debugger commit contains code, independently
specified tests, architecture/verification/maintenance updates, qualified source
interpretations and this handoff. Preserve the original 549 local PLAN additions
and .opencode. No merge or push performed.

Next separately scoped work:

- Use `docs/design/t425-t805-gap-analysis.md` for T805 device/opcode profiles and
  an exact FP dispatch/state/concurrency specification. Inventory available
  TVS2 oracle coverage before adding supplementary vectors or a numerical model.
- Resolve branch/scheduler Analyse sampling and prefixed Error I against
  independent silicon/microsequence evidence before replacing the published
  compatibility policy. Incidental silicon D/E contents and debug timing under
  asynchronous interference remain unqualified.
- Continue physical board clock/pad/device-fit/timing qualification independently.
  CWORD negative-bound and channel/C011 interpretation/coverage questions remain
  explicit separate repairs; this task has not changed those semantics.

### T805 FPU assessment and implementation plan — assessment done (2026-10-14)

Published assessment: `docs/design/t805-fpu-plan.md`. Implementation has not
started. Preserve existing T425 defaults; proposed `INCLUDE_T805_FPU=0` is a
separate gate from `INCLUDE_T800_OPS`. Add an explicit device profile and expose
`DEVICE_ID` through public wrappers/FuseSoC/runners. Strict T805 availability
must exclude the five T400/T425 software-floating helpers and replace opcode
0x9c with the T805 FP error test-and-clear semantics.

Correction to earlier TVS2-oracle handoff: the available `/workspace/brustle-tvs`
TVS2 contains no FP tests. TVS1 `one/ref/t805g.cmd` supplies 432 FP-related
programs (392 fp-prefixed + 40 high-level conversions); inspected files exist
and reference sizes match. TVS2 supplies 690 T805G memory snapshots and should
be used for integer memory/state compatibility. No TVS execution or new hardware
qualification is claimed by this assessment.

Next implementation steps:
1. Extract reviewed ACWG per-opcode/selector stack, rounding, error and sequence
   semantics; scanned pages need visual reading/OCR. Reconcile clear-error
   selector (T805 table 12.26 prints 0x9c) before code or published erratum.
2. Generalise `scripts/run_tvs1.py` reference selection and replace integer-only
   packet/result assumptions with reviewed FP schemas; stamp profile/FPU gates.
   Retain the implemented TVS2 ordered Poke/reset/load/START/Peek harness,
   low-page register handling and ordinary-reset halt recovery. Continue to
   report the external command-file path mismatch and keep the corpus untracked.
3. Add exact bit-pattern `tools/fpu.py`, tagged FP state and separate versioned
   FP issue/completion observations without changing default T425 JSONL records.
4. Implement gated stack/data movement/errors, conversions/comparisons, arithmetic
   and iterative remainder/sqrt under proposed `rtl/t805/fpu/`. Preserve module
   names/core FSM and CPU ownership of FP memory accesses.
5. Integrate overlap/interlocks and high-priority save/restore; ordinary
   rescheduling does not automatically save FP state. Add independent fixtures
   for concurrency, intermediate sequences, memory stalls and reset/Analyse.
6. Run complete FP TVS1 T805G and applicable TVS2 qualification, plus required
   code gates; audit interrupted MOVE word-boundary/rewrite, breakpoint mappings,
   service/link/memory and device timing differences before full T805 claims.

Assessment validation: strict MkDocs and diff/link/tracked-evidence review;
implementation gates and external acceptance remain future work. Preserve
pre-existing local PLAN notes and `.opencode/` changes.


### TVS2 first — integration and qualification done (2026-10-14)

User prioritised TVS2 integration and corrections before FPU implementation.
All implementation work is on `work/tvs2-qualification`, created from local main;
no master/main implementation edits or merge/push are authorised here.
Build `scripts/run_tvs2.py`, `tb/tb_tvs2.cpp` and original harness/runner tests.
Use authentic bootstrap poke, raw external boot programs and peek snapshots;
ordinary programs issue START back to bootstrap. Follow the audited published
loader lifecycle: each subsequent load pulses ordinary Reset, with Analyse only
for the command-file `-a` option. HaltOnError recovery loads reset normally after
the specified wait. Preserve memory across these resets and compare all 512 bytes
without masks. This supersedes the initial no-extra-reset harness assumption.
Qualify T425C first; classify T805G separately. Full code gates, source/reference
hashes and durable discrepancy evidence are required before completion.
FPU remains deferred until the memory/state baseline is qualified.


TVS2 implementation milestone: `scripts/run_tvs2.py`, `tb/tb_tvs2.cpp`, `make tvs2`
and original fixtures are implemented on the dedicated branch. Public wrappers
and FuseSoC expose `DEVICE_ID` with unchanged default zero; qualification selects
T425C identity 2 and T805G identity 16 explicitly. The two reference sets contain
347 named tests / 690 variants each and differ only in LDDEVID results.

Historical investigation notes below preserve the intermediate 678/690 baseline
and isolated experiments. The final production milestone at the end of this
section supersedes their implementation-next-step and open-failure status.

Initial full T425C run 406/690; corrected full T425C and T805G integer comparison
both 678/690. All outputs remain 512 bytes, unmasked. Corrected observed register
policies: scalar MOVE pointer tails (payload already correct), SB/STNL tails,
ready ALTWT retention, XWORD noncanonical fill and TESTLDS J0 representation.
START captures caller context and appendix-preserved flags; external reset takes
priority over a coincident soft reset, checked by `tb/tb_start_reset.cpp` and
`tests/test_tvs2_start.py`. Optional predecessor replay uses actual hardware
transactions for diagnostics; it does not seed expected registers or change
normal runner acceptance. Paths that alias suite inputs are rejected before
opening output/trace files. Invalid metadata/nonfinite deadlines fail.

Tracked evidence and remaining work: `docs/investigations/tvs2-qualification.md`
and `.json` record exact source/reference/executable hashes and all 12 failures.
Ten START0–4 snapshots capture initial link-boot A/B context; SHR3 ends at
Iptr 0x80000080 matching start0_0, subsequent STARTs end 0x80000076 matching later
captures. CLRHALTERR0/1 recovery B differs: references 0x80000071 versus caller
0x800000AD / 0x800000B1. Original host loader/reset/probe sequence remains unknown;
do not replace these with masks or fixture-specific constants. Reconstruct the
historical lifecycle, then rerun all 690 snapshots before accepting the baseline.
Raw TESTSTS/J0 restoration and decoded START flag/bootstrap-held Wdesc details
also need reference reconciliation. FPU modelling/RTL remains deferred.

Validation: root smoke 169 pass; focused tests, complete TVS1 XWORD 40,960 records,
strict MkDocs/diff checks and FuseSoC 2.4.7 / Edalize 0.6.8 lint with DEVICE_ID=2 pass.
Final full regression and synthesis gates are recorded below after completion.
No merge or push; pre-existing local PLAN notes and `.opencode/` stay unstaged.

Available reference material is limited to the supplied Brüstle TVS directory;
no original host-tool sources or capture logs are available. Next work must use
bounded predecessor replay (`tb/tb_tvs2.cpp` diagnostic options), the command-file
ordering, T425 section 3 and Harriman section 6, with decoded Rev C BC/87/2C1
and START flag branches as cross-checks. Bootstrap-held Wdesc and repeated
entry into bootstrap need explicit observation before changing the B policy.
Keep all 12 raw mismatches and FPU deferral visible until independently resolved.

Independent cold-boot audit requested by the user: START0–4 execute the same
six-byte `stl 1; stl 2; stl 3; start` sequence; padding makes images 6–10 bytes
and first-free Wptr 0x80000078 / 0x8000007C. CLRHALTERR0/1 payload checks pass (slot 2 = 4);
only the helper's recovered B differs. T425 sections 3.5/3.7 specify cold link
entry/workspace/priority but no A/B constants; Table 3.3 is after Analyse only.
A predecessor-PC correlation does not prove absence of per-load cold reset or
explain B. Treat historical-context explanation as provisional. START->Peek/Poke
already uses the genuine receiver with no extra reset and has direct tests.

START bootstrap trace completed (2026-10-14): the decoded BC -> 87 -> 2C1
sequence captures caller Wdesc into B before setting live Wdesc to 0x80000071.
Peek/Poke completion returns through 87, restoring A but skipping BC; count
completion changes Iptr/Wdesc and retains B. Full paths and symbolic transfers
are tracked in docs/investigations/tvs2-qualification.md. Independent raw-ROM
cross-check found no additional explicit B write in the reachable bootstrap
graph. Actual SHR3/FF -> START0/zero and START0/zero -> START0/FF replay matches
511 of 512 reference bytes, with one byte of caller B versus 0x80000071 different.
The service path itself does not re-enter BC. All 12 failures remain.

Correction from primary appendix section 2 (2026-10-14): Reset explicitly
injects START into the microcode ROM; the reset entry point is established.
Ordinary Reset during bootstrap therefore provides a sourced route back through
BC/87. The remaining unknown is whether historical tboldr asserts Reset before
each load, and any separate hardware effects on live Iptr/Wdesc. Sequential
retained context explains START A values; implicit ordinary loader Reset is the
strongest B hypothesis and also explains the stopped SETHALTERR versus waiting
CLRHALTERR recovery split. TESTPRANAL's explicit -a/default results favour ordinary
Reset over assuming default Analyse. Next compare uninterrupted load, ordinary
Reset and Analyse/reset, varying caller workspace; first reconcile RTL's
ordinary-reset A/B clearing and bootstrap-held Iptr/Wdesc policies with the
reference. The diagnosis and ranked alternatives are in the qualification report.

Leading-hypothesis investigation complete (2026-10-14): isolated retained-context
RTL plus quiescent ordinary Reset before the next load matches ALL 12 startup
snapshots byte-for-byte. Analyse/reset also matches all 12; uninterrupted loading
leaves exactly one differing B byte per case. Root ran 36 prototype plus 36
unmodified-control comparisons; all produced complete 512-byte responses. The
same prototype outputs have identical T805G comparisons. Six original two-workspace
probes checked live context copying, first instruction at MemStart, flags and
TESTPRANAL (ordinary Reset clears flags/result0, Analyse retains/result1).
Tracked docs/investigations/tvs2-reset-experiment.json includes hashes, temporary
patches and reproducer sources; the production core is unchanged by this experiment.
The final prototype uses actual held fetch cursor/Wdesc as reset A/B sources,
not reference constants. Its zero-initialised context marker and simulation-entry
handling are NOT production-ready; it covers only Reset while waiting after START.

Next implementation: rtl/t425/core/t425_core.v must distinguish real link boot
from simulation entry (existing boot_en_i in wrappers/t425_top.v), retain live
Iptr during bootstrap and Wdesc=MemStart|1, and capture context once after external
Reset's first-microword hold. Define cold-state/ordinary/Analyse/pending-START
priority and general stopped/running/ROM cases; keep flag rules qualified where
sources disagree. Count-load adoption must precede first fetch (the prototype
exposed a skipped-first-instruction hazard). tb/tb_tvs2.cpp must drain final Poke
before resetting: ACK precedes its RAM write; 32 clocks sufficed for the tested
internal-RAM profile. scripts/run_tvs2.py needs a documented sequential loader
profile, preserving explicit inference about tboldr's unavailable pin behaviour.
Update golden reset/START lifecycle and original reset/collision/transport tests,
then run all 690 snapshots and smoke/test/synth gates before acceptance or commit.
Existing final-regression fixture failures were corrected by agents and focused
ROM/scheduler tests passed; the full make test gate still needs a fresh successful
run. Do not merge prototype patches or claim current 678/690 production baseline
has passed. Original host reset behaviour remains unverified; FPU stays deferred.

Alternate-hypothesis review (2026-10-14): late B capture at count-load completion
could also produce all reference triples without loader Reset. Appendix section 6
places A/B capture after input; decoded T425C BC captures before polling and the
recovered graph has no late B write. The bootstrap workspace assignment is explicit
in decoded 2C1 but omitted from the appendix's abstract link routines, so late
capture is a reconciliation hypothesis, not a complete literal appendix execution.
Other candidates are omitted latch/channel effects or Peek/Poke-specific recapture;
a simple injected START helper is weakened by the preserved predecessor Iptr values.
Do not promote the inferred loader Reset profile to accepted default solely on the
prototype's 12/12 pass. Next source audit/discriminator: direct count-load after START
with Reset/Analyse inactive versus one Peek/one Poke before loading, using a
distinctive caller Wdesc.
Only independent silicon evidence or a resolved ROM/datapath interpretation can
choose early/late capture; a prototype configured for either transfer is not proof.

START lifecycle resolved (2026-10-14): found the author's public bin2/bin.zip
archive and inspected tboldr 1.1.0.0, build 26 September 2022. Root independently
ran it against authored mock linkio: default calls ResetLink before WriteLink;
-a substitutes AnalyseLink. Normal Peek/Poke do not call either; the manifest's
peek -r 0 -n 0 calls ResetLink with no memory traffic. Original LINKUSB ResetLink
was executed against a mocked libusb provider and produced B3 values 1/F/E/0,
matching the author's external Reset versus interface-init control definitions.
No hardware was accessed. Exact original capture executable/backend still absent;
published-tool profile now verified, with release hashes pinned in metadata.

The late B=MemStart|1 alternative was an invalid mix of abstraction levels, not a
source contradiction. Appendix link boot leaves caller Wdesc until B:=Wdesc,
then changes workspace; recovered ROM saves B before polling scratch reuse.
Raw-header BFS of T425C AND T805G (36 microinstructions each, both boot branches)
audited ALL direct/slave/shift B controls, finding only early BC/DC capture.
Corrected a previous bit-label inference: B from A slave is 64, A from B slave 67.
Both source descriptions preserve caller B without a new START entry. Loader
Reset supplies that entry and captures live bootstrap Wdesc 0x80000071.
docs/investigations/tvs2-start-resolution.json holds five root-asserted tool traces,
four backend USB controls, source/tool hashes and graph audits; transport mock
implementations and accompanying runner notes are maintained separately.
The qualification report and source errata reconcile the readings.

Next implementation remains the production reset/boot-context repair described
above, plus sequential runner integration. Use the verified published loader
profile rather than a guessed reset by selected case name. Ordinary Reset must
capture running/stopped/polling I/W consistently; initial power-on values remain
unspecified. Update the cold/warm collision and golden-model contracts deliberately,
preserve count-load first-fetch ordering, and keep flag-path differences qualified.
Then run all 690 snapshots for both reference IDs and smoke/test/synth checks
before acceptance and commit. Current production baseline is still 678/690;
the isolated prototype is not a substitute for full production qualification.


Production TVS2 lifecycle implemented and externally validated (2026-10-14):
`rtl/t425/core/t425_core.v` retains actual Link bootstrap Iptr/Wdesc during
external Reset, captures A/B once on release, polls with Wdesc MemStart|1,
and delays fetch until count-load adoption. An explicit halt-snapshot-valid
latch distinguishes Analyse/Error halt from STOPP scheduler idle; STOPP reset
uses its live successor and idle descriptor, not an old service snapshot.
Legacy file-image and ROM constructor policies remain separate. The internal
core `link_boot_i` is wired from the existing top-level `boot_en_i`.
`tools/golden.py` has opt-in bootstrap polling and held/reset-release APIs;
its real bootstrap API is Link-only, with ROM reset modelling separately scoped.

`scripts/run_tvs2.py` and `tb/tb_tvs2.cpp` execute a persistent ordered session,
perform every normal loader Reset and the explicit TESTPRANAL0 Analyse,
wait for the final Poke write to retire before resetting, and use ordinary Reset
for all four halt-recovery loads after 0.2 simulated seconds. Case filters replay
the genuine ordered prefix and record preparation; one effective worker preserves
context. All outputs and metadata are preflighted against corpus path/inode aliases.
Transport failure stops the session; following cases are unexecuted. Cache manifests
reject source changes during compilation and pin runner, RTL and harness inputs.

Full production T425C identity 2 and T805G integer identity 16 comparisons both
pass 690/690, all 512 bytes unmasked, with valid metadata and 18,096,781 clocks
per session. `docs/investigations/tvs2-qualification.json` records both runs,
all program/reference hashes, frozen source/executable hashes and the qualified
published-loader profile. Original running/Analyse-stopped/polling/STOPP held-reset
fixtures and START/reset collision pass. Final `make smoke` passes 169 tests;
`make test` passes all 580 tests; `make synth-check` passes all required profiles.
Strict MkDocs and diff checks pass. Warm-ROM and partial-bootstrap fixtures in
`tb/tb_rom_entry.sv`, `tb/tb_memory_startup_hold.sv`, `tb/tb_native_memory.sv`,
`tb/tb_native_store_order.sv` and `tb/tb_memory_boot_boundary.sv` now verify actual
retained context while preserving their bus, memory-hold and write-order assertions.
No FPU implementation is included in this milestone.

Next steps after this qualified TVS2 branch milestone:
- Start the gated FPU plan at `docs/design/t805-fpu-plan.md`: review ACWG selector,
  stack, rounding/error and sequence semantics, then generalise TVS1 T805G FP
  packet schemas and build an exact numerical model before synthesizable RTL.
- Preserve TVS2 integer acceptance and existing T425 defaults. `DEVICE_ID=16`
  alone does not establish T805 hardware support; `INCLUDE_T805_FPU=0` remains
  a proposal separate from `INCLUDE_T800_OPS`.
- Independently qualify raw TESTSTS J0 restoration and decoded START flag paths;
  TVS2 passes do not settle unexercised microcode differences, physical reset
  timing or the unavailable historical capture executable's exact identity.

### TVS2 landing review — fixes done (2026-10-14)

Landing review of `6e2ffbc` found three P2 defects and a P3 cache issue.
`scripts/run_tvs2.py` now unions actual inventory paths into corpus protection
so directory symlinks cannot hide program/reference/recovery inputs; all
generated destinations are also checked against the simulator executable and
its resolved companion manifest before any write or unlink. Non-object JSON
cache manifests raise ValueError and rebuild through the existing cache path.
Regressions in `tests/test_tvs2_runner.py` prove original bytes survive CLI,
session and diagnostic alias rejection and exercise a real mocked cache rebuild.

`tools/golden.py` now tracks `_halt_snapshot_valid` independently of the sticky
TESTPRANAL `analysed` report. Only genuine Analyse/Error halt snapshots set it;
reset, START and scheduler-empty idle invalidate it. Regressions in
`tests/test_tvs2_start.py` cover Analyse boot followed by STOPP, stale earlier
halts and Error halt without an Analyse report. Production RTL is unchanged.

Focused regressions and smoke pass. Fresh T425C and T805G integer external
sessions both pass 690/690 with valid unmasked 512-byte dumps and 18,096,781
clocks. Final `make smoke` passes 169 tests, `make test` passes all 588 tests,
and `make synth-check` passes all required profiles. Strict MkDocs and diff
checks pass. Updated qualification metadata records both fresh runs and source
fingerprints, with unchanged corpus hashes referenced to the earlier production
runs. Independent read-only review confirmed all four findings closed. Keep the
standalone transport mock sources/notes outside the public repository. Preserve
all 550 pre-existing local PLAN additions and `.opencode/`; do not merge or push
as part of these review fixes.

Next step: landing review of the corrected branch. Production RTL is unchanged
by these fixes; retain the qualified integer baseline when starting the separate
gated FPU plan.


### Device identity and FTEST scope — preparation done (2026-10-14)

User prioritised LDDEVID before FPU implementation. Work is on
`work/device-identity`, based on landed main `4950ead` (user confirmed its
external push). Hardware/model identity was already parameterised; this phase
adds `rtl/t425/t425_device_ids.vh` and `tools/device_ids.py` as shared symbolic
values, propagates selection through simulation/golden/TVS runners and the
multicore/serial harness tops, and isolates non-default build caches. Preserve
core/model default 0 and TVS2 default 2. Identity changes never select a silicon
stepping's behaviour or enable additional instructions/FPU.

Tracked handoff: `docs/design/device-identity.md`; original hash/count/difference
metadata: `docs/investigations/device-stepping-rom-audit.json`. The inspected
T425B/C and T805D/G CPU ROMs differ only at LDDEVID; T805D/G FPU ROMs match.
T800C/D have three FPU ROM changes and an architectural remainder discriminator.
Identical ROMs do not establish identical hardware. An Inmos March 1987 customer
update documents T800A errata; manufacturer T425B/C and T805D/G change logs were
not located. T425A/B relocation and semantic differences remain unaudited.

Original FTEST source genuinely steps internal microwords and exposes hidden
FP datapath state. The present FSM has no such interface; do not fake STEP or
claim full unmodified FTEST acceptance. Review architectural subsets separately.
No downloaded source/ROM contents are committed. New identity/serial tests and
existing CLI, routing-stub and manifest fixtures retain exact assertions.

Validation: 169 smoke, 96 focused tests including 9 identity tests, required
synthesis profiles, strict MkDocs and diff checks pass. Real ISPY reports
T425c-20 with identity 2 and exact single-node map. Targeted TVS2 LDDEVID zero/FF
snapshots pass against both T425C(identity 2) and T805G(identity 16), with valid
ordered preparation and frozen sources. This is not full TVS requalification.
Root full regression passed all 597 tests in 1631.334 seconds with no skips.
The final 26 changed code/test fingerprints remained frozen through acceptance.
Qualification metadata:docs/investigations/device-identity-qualification.json.

Next session: review this branch before landing, then begin the gated FPU plan
in docs/design/t805-fpu-plan.md. Start with primary selector/stack/rounding/error
semantics and TVS1 FP packet schemas. Reconcile clear-error selector and audit
T800C/D edge cases against the chosen T805G oracle before locking behaviour.
Keep stepping-dependent timing/physical claims separate and preserve the
qualified integer baseline, existing local PLAN notes and .opencode/.

## Device identity recommendation — policy recorded (2026-10-14)

Documentation preparation is done; generic-default adoption and FPU/toolset
qualification remain deferred until FPU bring-up. The preferred identity is
raw generic T32 `0xFFFFFFC4` (-60). The user selected highest allocated family
fallbacks 9/19 for no-FPU/FPU hardware, rather than evidenced revisions 2/16.
Those maxima do not assert manufactured J steppings. Retain IDs 2/16 for
T425C/T805G TVS reference comparisons; no implementation default changes here.

`docs/design/device-identity.md` explains ISPY discovery, `class(x)` and the
FTEST 3.0 dispatcher: generic T32 skips all functional routines, not just STEP
tests, and remains untested. Historical DOS FTEST binaries were not run.
`docs/investigations/generic-t32-identity.json` pins source hashes and focused
checks: actual ISPY 3.25 single-node discovery succeeds with generic identity;
serial count-load boot matches a five-record RTL/golden trace. These checks
cover current integer boot paths; they do not qualify future FP software.

Next session: follow `docs/design/t805-fpu-plan.md`. Add the proposed
`DEVICE_ID_GENERIC_T32` constant in `rtl/t425/t425_device_ids.vh`, check its
exposure through `tools/device_ids.py` and runner aliases, and implement gated
FPU/profile support. Keep FPU capability explicit rather than inferring it
from generic identity. Before switching defaults, run representative integer
and FP payloads through intended loaders/tools and verify FP target selection
or capability discovery. Use 9/19 if family recognition is required. MAX
constants already exist for RTL/Python; runner CLI currently takes numeric
9/19, not MAX aliases. Run the full code-change gates for those future changes.


## Device identity landing — complete (2026-10-14)

Land `work/device-identity` on `main` with the symbolic constants, runner
plumbing, qualification evidence and conditional identity policy. Code gates
for implementation commit `10e36d5` passed: smoke 169, regression 597 (no
skips), synthesis profiles. Subsequent changes are documentation only, checked
with strict MkDocs and `git diff --check`; no executable changes since those
code gates. Preserve existing defaults and local uncommitted PLAN notes.

Open compatibility question: dynamic configuration software may choose FPU or
non-FPU images from processor identity. Before adopting generic T32 defaults,
identify the intended configurator, determine its generic-ID handling and any
explicit capability override, and verify image selection, loading and payload
execution with FPU absent/present. Qualify family fallbacks 9/19 if required.
Current ISPY discovery and serial boot checks do not resolve this question.
Track this in `docs/design/device-identity.md` and phase 1 of
`docs/design/t805-fpu-plan.md`; do not block landing the configurable ID plumbing.

### T805 FPU bring-up — initial control milestone done (2026-10-15)

Branch: `work/t805-fpu`. Phase 6 FPU implementation is in progress. The first
milestone adds `INCLUDE_T805_FPU=0` through the core, public wrappers, simulation
tops, FuseSoC and ordinary/TVS runners. Enabling the FPU requires
`INCLUDE_T800_OPS=1`; there is no `DEVICE_PROFILE` parameter. `DEVICE_ID`
remains independently configurable. Model/CLI setup and RTL elaboration reject
the unsupported FPU-without-integer-extensions combination.

Implemented in `tools/tp_isa.py`, `tools/golden.py` and
`rtl/t425/core/t425_core.v`: shared Python instruction inventory, T805 exclusion
of `unpacksn`, `postnormsn`, `roundsn`, `ldinf` and `cflerr`, separate FP_Error,
`fptesterr`, `fpchkerror`, and `fpentry` set/clear-error selectors. Default T425
semantics are preserved. FP stack, rounding controls, numerical operations,
FP observations and CPU/FPU concurrency remain unimplemented; unsupported
FP opcodes/selectors fail explicitly. Build caches and TVS replay manifests
include the FPU gate. Existing T425 release/FPGA profiles explicitly select zero.

Reference decisions: ACWG appendix G pp.150/157 confirms `fpentry` stack pop
and selectors `0x23` (set error), `0x9c` (clear error); the previously questioned
clear selector agrees with the T805 table and TVS1 boot bytes. No selector
discrepancy is established by this evidence. ACWG 9.2 p.73 leaves the FPU uninitialised on reset:
RTL does not reset FP_Error. Software must initialise it; warm reset, Analyse
and START preserve its value. Golden's initial false is a deterministic model
convention, not a silicon guarantee. C after `fpentry` is architecturally
undefined; retain old C as the initial implementation policy. Error-control
rounding-to-nearest effects must be connected when rounding state is added.

Validation: smoke 185 PASS; full regression 623 PASS with no skips (1664.307 s);
`make synth-check` PASS including the new enabled-control branch; strict MkDocs
and diff/tracked-reference review PASS. Original control regressions live in
`tests/test_t805_fpu.py`, `tests/test_t805_fpu_rtl.py` and
`tests/test_t805_plumbing.py`. An end-to-end CLI check matched all six RTL/golden
control-program records. RTL elaboration rejects FPU without integer extensions.
Yosys process/optimisation inspection removes FP_Error entirely with the gate
disabled and retains one driven flip-flop when enabled. The first regression
attempt exposed a runner None-versus-empty-list convention, repaired before the
passing run; a stale ISPY ring3 precompiled-header cache was moved aside and all
five topology models rebuilt cleanly. No external numerical FP qualification
is claimed.

Next implementation steps:

1. Complete the per-operation numerical/stack/tag/rounding/exception and
   iterative-sequence contracts from ACWG appendix G and its errata. The verified
   error-control table is in `docs/design/t805-fpu-plan.md`; use the scanned
   pages directly. Keep unknown breakpoint/MOVE/timing differences separate.
2. Extend `scripts/run_tvs1.py` with explicit T805G selection and reviewed FP
   packet/result schemas before using numerical cases. Inspect all 14 input
   geometries; preserve default T425A selection, byte-exact comparison and
   fail-closed replay provenance. TVS2 has no FP numerical references.
3. Implement exact-bit-pattern `tools/fpu.py`, tagged three-entry FP state,
   rounding state and separate versioned FP issue/completion observations.
   Connect the verified controls' nearest-rounding effect. Preserve one integer
   JSONL record per committed instruction and no scheduler-only records.
4. Add gated `rtl/t805/fpu/` stack/data movement before arithmetic, using CPU
   memory ownership. Qualify each numerical family against complete relevant
   TVS1 T805G cases; add overlap/preemption only after blocking bring-up passes.
   Retest gate-off removal and preserve the core FSM/module names.

Preserve the pre-existing local PLAN notes and `.opencode/` directory. Commit
only this milestone's PLAN changes with its implementation.

### T805 FPU raw stack/data movement — done (2026-10-15)

Branch: `work/t805-fpu`; phase 6 remains in progress. Implemented the blocking
raw-state milestone in `tools/fpu.py`, `tools/golden.py`,
`rtl/t805/fpu/t805_fp_stack.v` and `rtl/t425/core/t425_core.v`: three tagged raw
binary32/binary64 values, direct/indexed loads, stores, zero loads, duplication,
reversal, four rounding selectors and rounding effects of the existing error
controls. The CPU owns all memory transfers; double operations reuse StRead /
StWrite, capture the first word and commit only after the second response. The
core FSM width and integer JSONL commit contract are unchanged.

Version 1 FP post-commit observations contain CPU commit index, PC/op, issue
process descriptor, all three raw values/tags, rounding and FP_Error.
`tb/tb_t425.cpp` and `tools/golden_trace.py` accept `--fp-trace-out`;
`scripts/run_sim.py` automatically compares both streams for single-core
FPU-enabled golden runs. Missing/malformed/stale streams fail. Boot/multicore
runners still compare CPU state only; asynchronous events remain future work.

`scripts/tvs1_schemas.py` reviews all 14 FP input geometries and validates boot
IN/OUT lengths. `scripts/run_tvs1.py --reference t805g` selects T805G explicitly;
default T425A remains unchanged. Replay records schema/configuration/source and
external file hashes and rejects changed inventory files. All 140 supported
stack/control cases pass in full: 180,480 packets, 7,280,640 output bytes,
byte-exact and unmasked. The tracked metadata-only record is
`docs/investigations/t805-fpu-state-qualification.json`; no external bytes are
vendored. This is not numerical arithmetic or complete T805 qualification.

Locked state decisions: raw IEEE bits plus precision tags are an implementation
representation, not a claim about physical Inmos registers. Constructor zeros,
nearest rounding and false FP_Error are deterministic model conventions; RTL
retains architectural FP state through reset/Analyse/START and has no FP reset
initialisation. Ordinary descheduling leaves FP registers architecturally
undefined; priority save/restore is not implemented. Undefined stack tails hold
the old FC/integer C. Mismatched store precision and unaligned operands fail
explicitly as scoped policies, not silicon exceptions. Doubles require only
word alignment; low word precedes high word. Raw moves preserve FP_Error even
for NaNs/infinity. Integer operations preserve rounding; FP moves/controls reset
to nearest except explicit rounding selectors.

Published source correction: ACWG 7.3 p.52 defines `fpldnldbi` as
`wsubdb;fpldnldb` (A+8B); appendix G p.152 uses the word-scaled Index expression.
Implement A+8B, supported by T805G TVS1 fpumidb packet 3 and original model/RTL
discriminating fixtures. Details are in `docs/reference-errata.md` and
`docs/design/t805-fpu-state.md`.

Validation: 201 smoke tests and all 665 full regression tests pass without
skips (1278.313 s); `make synth-check`, strict MkDocs and diff/tracked-reference
review pass. All 140 complete external cases pass. A real single-core runner
check matches CPU and FP streams across ten instructions. Yosys process/opt
inspection removes FP stack/error/rounding/partial-transfer state with the gate
disabled and retains it when enabled. Native-memory fixtures check delayed
ready stability, exact word order, no premature FP/int commit and cancellation
during the second read/write with retained FP state. Completed physical writes
are not rolled back.

Integration gotchas: TVS CLI mocks must supply the verified parameter stamp now
used in replay provenance. Pin-only harness runs must remain cycle-controlled;
FP-only capture counts commits independently of a CPU trace file. The first full
run exposed five stale mocks and a pin-only instruction-limit regression; both
were repaired and the complete required gate rerun passed.

Next numerical/concurrency implementation steps:

1. Implement exact-bit numerical helpers in `tools/fpu.py` from ACWG appendix G
   (scanned original), beginning conversions/comparisons. Define tags, rounding,
   exceptional inputs, FP_Error and undefined outcomes per operation before RTL.
   Do not use host floating-point as a bit-exact oracle.
2. Extend `tools/tp_isa.py`, model and gated RTL family by family. The 292 other
   FP-related TVS1 cases remain unqualified. Use explicit T805G selection, full
   packets, byte-exact comparison and existing schema/provenance checks.
3. Add add/subtract, multiply/divide, scaling, remainder and square-root
   sequences, measuring binary64 synthesis area before multicore commitments.
4. Define issue/completion ordering and extend FP observation to async events
   before overlap, priority auxiliary save/restore and ordinary rescheduling
   integration. Test queue/timer/link/Event activation, stalls and reset/Analyse.
5. Continue separate breakpoint/MOVE/timing/physical-interface and generic-ID
   bootloader qualification from `docs/design/t805-fpu-plan.md`.

Preserve the pre-existing 550 local PLAN lines and `.opencode/`. Stage only this
milestone's appended handoff with its final implementation commit.

### Complete T805 FPU — done (2026-10-15)

Active goal: complete the FPU, tests and documentation on `work/t805-fpu` from
`6710619`. Preserve the earlier 550 local PLAN lines and `.opencode/`; stage
only this appended handoff and new locked decisions.

All 34 secondary FP operations and 19 FPENTRY selectors are integrated in
`tools/golden.py` and `rtl/t425/core/t425_core.v`. Exact integer-only numerical
primitives live in `tools/fp_ieee.py` / `tools/fp_ops.py`; synthesizable arithmetic,
conversion and special-value modules live under `rtl/t805/fpu/`. Core state is
now eight bits with `StFpuExec=128`; existing state values remain unchanged.
Pure FP numerical work releases the CPU after issue, with an interlock on the
next FP instruction. Completion is independent of CPU memory stalls. Remainder
control results synchronise. Priority activation/restoration conservatively
waits for pending work, then preserves stack/tags/error/rounding, hidden precision
and sqrt/remainder continuations in an internal auxiliary bank. High-to-high
switches preserve the saved low context. This is instruction-accurate functional
scheduling; cycle-exact FPU/scheduler timing remains outside qualification.

Reference findings and policies are recorded in
`docs/design/t805-fpu-numerics.md` and `docs/reference-errata.md`: comparisons
use signed magnitude even for NaNs; invalid/overflow/nonfinite input sets
FP_Error, underflow/inexact alone does not; generated NaN payload/sign matches
TVS1 T805G. ACWG published errata already corrects indexed-double scaling.
Integer stores floor negative fractions independently of rounding (all 1280
supplied records checked). NOROUND retains the unrounded 53-bit significand
under its SN tag, using a hidden DB shadow across stack/auxiliary/sequence state;
version 1 observations retain visible stored-format bits/tags. Fused memory
arithmetic's undefined FC follows observed old-FB retention. Undefined-domain
extensions and remainder iteration policy remain explicitly qualified.

Qualification is complete: all 432 FP-related T805G cases pass in full,
unmasked: 1,819,648 packets and 74,821,120 output bytes. The tracked metadata
summary is `docs/investigations/t805-fpu-qualification.json`; its source and
simulator hashes match the accepted RTL/build. `make smoke` passes 232 tests;
`make test` passes 744 tests without skips (2306.054 s); `make synth-check`
passes all profiles. The expanded focused suite passes 74 tests. Strict MkDocs
and staged/unstaged diff checks pass. The documented full-acceptance command's
shell/Python syntax and exact 432-case inventory selection are checked. Yosys
process lowering/optimisation confirms no FP modules or FP architectural,
job, sequence or auxiliary state flip-flops in the disabled core.

The first full run found five CHKI32 DB failures solely at packet 80
(`0x41dfffffffffffff`, just below 2**31), which the 16-packet pilot missed.
The architectural precondition is integral input. The adopted nonintegral
compatibility extension now uses MinINT <= x < 2**(n-1), matching all 2560 CHKI
scalar reference records. New standalone and CPU fixtures discriminate both
boundaries in every rounding mode, including hidden precision. The corrected
full run passes every previously failing case. Original fixtures also cover
software-run, timer, Event and Link0 priority activation, Analyse/reset/START
lifecycle and ACWG Figure 7.3 two-division interrupt ordering. The asynchronous
observer preserves v1 fields and issuing commit ownership, drains at record
caps, and discards jobs cancelled by START while retaining valid same-edge
completions. These are implemented policies and original progress/state tests;
physical in-flight Reset/Analyse guarantees remain reference-limited.

Next steps are outside this completed functional FPU goal:

1. Preserve all FP acceptance and original regressions. Use the reproduction
   command in `docs/verification.md#t805-fpu-numerical-execution-and-overlap`;
   keep complete packets, explicit T805G identity 16 and byte-exact comparison.
2. Continue the separate T805 device audit in `docs/design/t805-fpu-plan.md`:
   interrupted MOVE word checkpoints/repeated writes, services, breakpoints,
   memory configuration, links and cycle tables. Current scheduler waits are
   conservative; no cycle-exact FPU or physical-board compatibility is claimed.
3. Qualify generic-ID/FPU-aware toolset and bootloader image selection before
   changing identity defaults. DEVICE_ID remains independent of both gates.
4. Measure complete binary64 area, FPGA fit and timing before promising the
   existing multicore capacity; structural synthesis establishes synthesisability.

The phase commit intentionally leaves the earlier 550 local PLAN lines and
`.opencode/` outside the commit. All implementation, authored tests, contracts,
reference interpretations and current qualification metadata ship together.


### T805 FPU adversarial landing review — done (2026-10-15)

Independent numeric, concurrency and verification-gate reviews covered the
branch from `aa5e1c5`. Three findings were fixed and qualified:

- Remainder incorrectly used directed rounding when a NOROUND operand retained
  extra precision behind an SN tag. For raw DB `0x3ff0000010400000` modulo SN
  four, RZ stored `0x3f800000` instead of `0x3f800001`. Ordinary SN/DB
  remainder operands are exact; this finding concerns the documented retained
  precision extension. `rtl/t805/fpu/t805_fp_arith.v` now captures nearest for
  remainder. `tests/test_fp_arith.py` extends hidden-precision square-root and
  remainder vectors across all modes; `tests/test_fp_sequences_rtl.py` adds
  sixteen whole-core signed/divisor-sign/mode regressions. An independent
  48,000-vector review found no other numeric defects (40,000 ordinary finite
  vectors passed before the fix).
- FPU-only source changes previously selected no FP execution tests in PR CI.
  `scripts/run_quick_checks.py` now selects relevant FP unit suites and enabled
  numerical/overlap integration tests, with priority save/restore checks for
  stack changes. Shared-core and memory-wrapper changes retain enabled-FPU
  coverage. `tests/test_quick_checks.py` checks these selections.
- Existing Verilator latch warnings were nonfatal; Yosys `check -assert`
  accepts legal latches. `Makefile` now uses `-Werror-LATCH` for lint and
  rejects generic/mapped latch cells in every synthesis profile.
  `tests/test_latch_gates.py` injects a latch through both real Makefile targets
  and verifies rejection. A separate process-level structural audit found zero
  latches in all four FP modules and the complete enabled FPU core.

Public runner and HDL-package help now describes complete FP execution rather
than earlier partial bring-up. The concurrency review found no functional
blocker in captured inputs/rounding, FP interlocks, priority drain/save/restore,
reset/START cancellation or delayed observer ownership. Reset with a valid low
auxiliary bank remains covered directly by the model; a dedicated RTL witness
for that exact state is optional follow-up, not a reproduced defect.

Validation: root `make smoke` passed 232 tests; `make test` passed 750 tests
with no skips in 2460.457 seconds; all 18 `make synth-check` profiles passed
with the explicit latch assertion. Strict MkDocs and both diff checks passed.
All six changed runner help commands executed successfully. The refreshed
`docs/investigations/t805-fpu-qualification.json` records all 432 full unmasked
T805G cases passing: 1,819,648 input packets and 74,821,120 matching output
bytes. Its source hashes match the final implementation. Generated replay
results are in `sim/build/tvs1-fpu-review/results.json`; tracked metadata is
the durable evidence and contains no reference bytes.

No remaining functional landing blocker was found. Observe the actual PR job:
its prospective selection is 40 suites plus 53 assembly programs, and cold
hosted runtime against the eight-minute quick-job limit remains unmeasured.
Existing focused/local timings do not prove an overrun. Continue the separate
cycle timing, physical-device and FPGA-fit qualification in the preceding
phase; this review does not expand the functional compatibility claim.

The fixes and this handoff ship together. The earlier 550 local PLAN lines
and `.opencode/` remain outside the commit.


### Consolidate generated model directories — done (2026-10-15)

User requested a clean repository root with Verilator builds under top-level
`obj/`. `scripts/run_sim.py`, `scripts/run_tvs1.py` and `scripts/run_tvs2.py`
now use `obj/<old suffix>` (for example, `obj/t425_top` and
`obj/tvs1_t805_fpu_devid_00000010`). Top, topology, arithmetic, timing, identity
and FPU suffixes remain distinct. The simulation runner creates the parent
before invoking Verilator; TVS runners already create parents recursively.
`tests/test_event_alt.py` and fixed executable paths in eight other test files
follow the layout. `tests/test_arithmetic_cli.py` verifies the parent exists
on an empty checkout and checks all processor harnesses use `obj/`.

`/obj/` is ignored, legacy ignores remain, and `make clean` removes the new
object tree plus legacy `obj_dir*` and existing `sim/build` output. Current
workspace migration moved all 129 root build directories under `obj/`; two
old caches whose replacements had already been rebuilt were preserved under
`obj/legacy/`. No generated cache is staged. Existing checkouts can remove
legacy root builds with `make clean`; this layout does not require a runtime
migration mechanism. Historical qualification JSON/PLAN paths remain unchanged
because they describe the runs that produced those records.

Independent test/doc updates passed 53 focused path, timing, FPU plumbing and
identity tests, including two actual RTL builds. An isolated dummy workspace
confirmed `make clean` removes both layouts and preserves source files. Docs
and agent instructions describe the new layout; no RTL or trace contract
changed.

Root validation passed: `make smoke` 232 tests; `make test` 751 tests with
no skips in 1896.796 seconds; all 18 `make synth-check` profiles; strict MkDocs
and both diff checks. The actual stub executable under `obj/tb_stub` matched
five trace records and the three-word memory image. After the full regression,
`obj/` is the only root object-build directory; no legacy folder was recreated.
An independent read-only audit found no remaining executable old-path consumers
or new cache collisions. Normal runners regenerate moved makefiles before
building; timestamp-only event fixtures can safely reuse the unchanged binary.

Implementation is complete on `work/build-output-layout`. This phase changes
only generated paths and their consumers, tests, cleanup and documentation.
The earlier 550 local PLAN additions and `.opencode/` remain uncommitted.

### Test harness performance implementation — done (2026-10-15)

Branch: `work/test-harness-improvements`, based on `757f81e`. The approved
handover is implemented and locally qualified.
The prior local PLAN additions and `.opencode/` remain outside this change.

- `scripts/verilator_cache.py` shares immutable completed executables under
  `obj/test-cache/`. Keys cover source/header/testbench contents, effective
  parameters, compiler flags, environment, Verilator binary/runtime and compiler
  identity. Numeric selector defaults can share omitted defaults. Per-key flock,
  input checks after waiting and compilation, atomic publication and executable
  checksums prevent partial/stale reuse. Generated makefiles are discarded.
  `tests/test_verilator_cache.py` covers invalidation, build failure, corruption,
  permissions, relative inputs, source mutation and concurrent builders.
- All eight arithmetic core fixture modules and five FP fixture modules use
  the helper. `.github/workflows/ci.yml` restores only this executable cache in
  quick/manual regression jobs, using unique snapshot keys and a shared restore
  prefix. Every selected test still executes; helper edits select provenance,
  instruction/NORM sharing and FP-overlap execution witnesses. Smoke includes
  the pure-Python cache tests.
- `tb/tb_t425_instruction_timing.cpp` and `tb/tb_t425_mul_core.cpp` accept batches
  while preserving standalone use. Each record constructs a fresh DUT; original
  reset/load, arithmetic, timing, alignment, flags, halt and cancellation checks
  remain intact. DIV retains 2,856 original cases in 12 processes (7.898 to
  1.487 seconds); MUL retains 1,228 in 18 (3.401 to 0.650 seconds). Protocol
  regressions check quoted paths, completion counts and later-record failures.
- `tests/test_fp_arith.py` removes complete duplicate tuples after generation:
  79,192 to 65,160, with identical distinct inputs and first-occurrence order.
  Busy/input-mutation and handshake assertions remain; sampled warm execution
  falls from 2.078 to 1.701 seconds. Unary cross-products and all timing-mode
  numerical matrices are retained.
- Fresh official Actions evidence confirms main quick run 38736665955 passed
  in 183 seconds with 9 selected suites/53 trace programs; preceding run
  38729422856 selected 45/53 and hit the eight-minute timeout. Those workloads
  differ. Older failed regressions and the separate qualification pilot are
  recorded as context, not before/after speedup evidence. The durable report is
  `docs/investigations/test-harness-performance.md` plus its JSON; temporary logs
  are not required to inspect published runtime/selection/toolchain evidence.

Validation: Docker `make smoke` passed 246 tests; `make test` passed 768 tests
with no skips in 1375.322 seconds; all 18 `make synth-check` profiles passed.
Strict MkDocs, workflow YAML parsing and diff checks passed. Two warm runs of
all 13 migrated classes passed 25 tests each, 36 hits/zero builds per run,
with compiler requests forbidden; setup took 6.282/6.334 seconds. The full
gate's 32 real fixture builds totalled 381.117 seconds (mocked events excluded).
There are 36 requests but 32 unique executables: instruction timing shares with
serial NORM, and serial DIV shares with serial longshift, in each timing mode.
A real isolated combinational model also passed cold-build and warm-hit execution.
These are scoped measurements, not a whole-suite or hosted speedup claim.
Hosted post-change cold/warm runtime remains unmeasured.

Next work after local completion: observe the branch's first Actions run, then
compare the same revision/selected workload cold and warm, including archive
restore/save cost and the eight-minute limit. Use
`scripts/report_actions_runtime.py` and job logs, distinguishing workflow span
from aggregate occupancy. Do not infer warm results from unrelated successful
runs or relax coverage based solely on equal arithmetic latency. Parallel test
workers require isolation of remaining legacy caches/output files first.
Profile remaining temporary SystemVerilog memory builds, starting with
`tests/test_mem_t425_wait.py`, before extending the helper or enabling workers.

### Whole-suite warm performance review — done (2026-10-15)

Profiled unchanged executable/test sources at `dfe88ad`: serial unittest
discovery passed all 768 tests with no skips in 994.608 seconds (16m35s).
The earlier new-cache-cold gate took 1375.322 seconds (22m55s), an observed
380.714-second difference. Both exclude lint; the earlier gate had concurrent
validation and the new run has timing instrumentation, so this single pair is
not a controlled causal speedup ratio. The migrated 13 classes made 36 hits,
zero real builds, using 32 distinct executables.

The duplicate FP vectors removed in that implementation were generated by
`tests/test_fp_arith.py`; the repeated operand pair inside the seven-value
plain loop is one source. All 65,160 distinct complete tuples remain. No TVS
reference vectors, files or runners were changed.

Tracked evidence and full inventory:
`docs/investigations/test-harness-performance.md` and
`docs/investigations/test-harness-warm-profile.json`. New ranking:

1. Reuse the remaining 34 static temporary SV builds in 20 modules: their
   build commands total 515.709 seconds (about 52% of this warm run).
   Start `tests/test_mem_t425_wait.py` (104.883 s build, 0.017 s simulation),
   then `test_mem_t425_zero.py` (52.808 s), `test_mem_t425_dma.py` (44.506 s),
   `test_mem_t425_bridge.py` (eight configurations, 43.682 s),
   `test_native_store_order.py` (three configurations, 35.499 s), `test_rom_entry_bytes.py`
   (33.053 s), then the inventory's remaining static fixtures. The existing
   helper hashes all RTL/tb sources conservatively. Introduce an audited
   explicit dependency scope for standalone builds to retain reuse after
   unrelated edits; dependency/header/parameter/toolchain mutation must still
   invalidate. Do not weaken source-change-during-build checks.
2. Batch remaining arithmetic cases via existing
   `tb/tb_t425_instruction_timing.cpp --batch`: longshift 5,442 processes,
   NORM 2,080, BITCNT 720; total 8,242 / 24.251 s of simulator process time. Preserve
   each case and create distinct image files until its batch completes.
3. Measure the branch's identical Actions selection cold and restored,
   recording archive overhead and whether the eight-minute limit is met.
   No Actions run for this implementation exists yet; current historical
   runs remain baseline evidence only.
4. Handle generated source identities separately: current-word coherence,
   engine-wake and FP activation use changing tempfile paths. Stable logical
   names must retain source content, include resolution and override variants.
   General workers remain after isolation of legacy shared caches/outputs.

ISPY topology bodies consume 162.916 s and exercise separate integration
contracts; preserve their assertions. No further implementation or coverage
reduction was performed in this review. Documentation-only publication uses
strict MkDocs and diff/link/JSON checks; no new synthesis is required.

### Static fixture reuse and remaining arithmetic batches — done (2026-10-15)

Implemented the next two measured targets on `work/test-harness-improvements`:

- `scripts/verilator_cache.py` now has a checked explicit dependency scope for
  audited HDL-only `--binary` fixtures. It hashes source/include contents and
  possible literal include shadows, retains environment/toolchain/parameter
  identity and pre/post-build mutation checks, and validates Verilator's
  `__ver.d` consumed-input list before publishing. Unsupported options, macro
  includes, symlink lookup and native flag injection fail closed. Existing
  C++/core fixtures retain conservative repository scope.
- Migrated all 34 static configurations in the warm-profile inventory's
  20 modules. All simulator assertions, sources, parameters, timeouts and
  negative lint/synthesis controls remain. Simulator working directories and
  runtime images are private. Generated-source fixtures remain separate work.
- Longshift, NORM and BITCNT preserve 8,240 ordered core records in 14 batches;
  the two standalone longshift unit tests remain. Unique images survive until
  their batch completes. HEAD-versus-working-tree command/image capture proves
  exact case preservation, including reset, flags, alignment and timing modes.
- Cache-helper CI selection includes a real explicit-scope refresh execution
  witness alongside provenance tests and existing core/FP reuse witnesses.

Validation and measurements:

- `make smoke`: 260 tests pass. `make test`: syntax/lint plus 782 tests pass
  without skips in 1459.682 seconds (24m20s) with all 66 new-version cache
  entries cold; legacy model directories retained. Earlier concurrent
  synthesis makes this a cold-entry gate, not a controlled historical ratio.
- `make synth-check`: all 18 profiles pass.
- Unchanged warm discovery: 782 tests pass without skips in 457.964 seconds
  (7m38s), compared with the previous 994.608 seconds (16m35s). Observed local
  reduction: 536.644 seconds, about 54%; both profiled without concurrent
  validation. Fourteen new cache unit tests are the test-count difference.
- All 70 warm requests hit 66 executables (36 requests/32 repository entries,
  34 requests/34 explicit entries). The 34 static builds do not recompile;
  complete explicit lookup time totals 4.991 seconds. MemWait's whole warm
  test takes 0.150 seconds after its 114.318-second cold cache build.
- Same executables and 8240 records: standalone 23.027 seconds versus 14
  batches 3.770 seconds, excluding setup/image generation. All scoreboards pass.
- Evidence: `docs/investigations/test-harness-performance.md` and
  `docs/investigations/test-harness-static-cache-profile.json`, including
  measured source hashes, cache inventory and remaining costs. Raw logs stay
  ignored under `sim/build/harness-performance-phase2/`.

Next steps, in order:

1. Measure the identical hosted Actions selection cold and restored, including
   archive overhead and the eight-minute bound. No branch Actions result yet.
   Inspect `.github/workflows/ci.yml`, `scripts/run_quick_checks.py` and
   `scripts/report_actions_runtime.py`. A default manual quick dispatch has no
   PR base and does not reproduce the PR's selected test modules; preserve an
   explicit base or saved selection for both runs. Do not infer hosted results
   from local Docker timings.
2. Migrate remaining static C++ builds using the existing repository scope:
   `tests/test_start_buffer.py` (18.609s warm setup),
   `tests/test_core_link_commands.py` (12.187s) and
   `tests/test_postnormsn_edges.py::TestPostnormsnStall` (12.103s). Their tracked
   harnesses are listed in the performance report. Preserve runtime isolation,
   images and assertions; no new dependency-scope extension is needed.
3. Handle generated-source identities separately for
   `tests/test_current_word_coherence.py` (19.301s setup),
   `tests/test_fp_activation_rtl.py` (12.399s) and
   `tests/test_engine_wake_pc.py` (10.333s). Retain source contents, include
   resolution and override variants; do not merely strip tempfile paths.
4. ISPY topology bodies now total 160.623s and remain required integration
   coverage. Profile transport/execution before changing them. Keep general
   workers deferred until the remaining legacy build/run paths are isolated.

### Static C++ reuse and hosted measurement runner — done (2026-10-16)

Continue on `work/test-harness-improvements` after `c5f17f1`:

- Migrated `tests/test_start_buffer.py`, `tests/test_core_link_commands.py` and
  `tests/test_postnormsn_edges.py::TestPostnormsnStall` to existing conservative
  `build_model` reuse. Build flags, source lists, simulator arguments and
  assertions remain; run files/cwd are private. Exact HEAD-versus-working-tree
  capture proves unchanged 44 simulator cases/image contents and assertions.
- Focused five-method cold/warm pair passes: 52.535s with three builds, then
  0.628s with three hits. Concurrent synthesis was active in both samples;
  these are focused fixture timings, not whole-suite or hosted results.
  Tracked record: `docs/investigations/test-harness-cpp-cache-profile.json`.
- Added manual `performance` validation to `.github/workflows/ci.yml`, calling
  `.github/workflows/harness-performance.yml` sequentially for cold/restored.
  Both jobs use one head/base and exact run-specific archive key; warm requires
  the cold archive. The key uses the existing helper-hash cache prefix to seed
  compatible regular quick checks after successful diagnostics. The diagnostic ceiling is 35 minutes; production quick
  remains eight minutes. Neither archive restoration nor successful longer
  diagnostics proves the production bound.
- `scripts/run_quick_checks.py --require-base --profile` rejects missing/invalid
  comparison bases, writes `selection.json` before loading/executing tests,
  and streams timing through `scripts/quick_profile.py`. Compare head/base and
  selection digest. Cache events distinguish present executables from actual
  hits/rebuilds, and include full fingerprint time. Nested durations overlap;
  direct Popen/child-driver work is outside interception. Exclude temporary
  fake cache roots from real reuse counts. Production artifacts now retain
  early selections if final results are absent.
- New tests exercise a real temporary Git repository comparison, strict-base
  failures, early artifact retention and observational profiling. In review,
  misplaced changed_paths code was caught and corrected before gates; the
  real-Git boundary regression covers that failure. actionlint passes.

Validation: `make smoke` passes 260 tests; `make test` passes syntax/lint and
788 tests without skips in 503.180 seconds with concurrent synthesis. All 18
`make synth-check` profiles pass. Focused cache/selection tests (49), command/
image equivalence, actionlint 1.7.7, strict MkDocs and diff checks pass.

### Hosted cold/restored measurement — done (2026-10-16)

Implementation commit `0786aa31eac41f01421b541514473bc215e05b66` is pushed.
Hosted comparison run: https://github.com/philpem/veriputer/actions/runs/38826676621
against base `757f81e68275fac168293d785682fb5a17008cc8`. Expected selection:
38 suites, 53 trace programs, digest
`13cba787d6b42353fa3bd522f488ddbeecc761c3eb055ff7c5b67c2a6300f398`. Retain identical selection/head/base,
runner toolchains, archive restore/save overhead, real cache hit/build counts,
selected check time and API job/step times.

The first cold job failed after 1848 seconds: all 34 explicit HDL builds
compiled but rejected Verilator's own `verilated_std.sv` dependency. Ubuntu
Verilator 5.020 prints an empty environment `VERILATOR_ROOT` before a
`Supported features` heading; the old newline-permitting regex captured
`Supported`, overriding the valid compiled-in root. The fix in
`scripts/verilator_cache.py` parses within lines and validates `verilated.h`;
strict runtime hashing and changed-dependency rejection remain. Regression
tests cover the observed layout, overrides, invalid roots and mutation.
Actual Ubuntu 24.04/Verilator 5.020 refresh fixture cold and warm checks pass.
The failed run saved no archive and skipped restored validation; it is not a
successful performance comparison. Correction gates pass: 263 smoke tests,
791 regression tests without skips in 1548.937 seconds (cold new-helper entries
with concurrent synthesis), all 18 synthesis profiles and strict MkDocs.
Final Ubuntu checks pass 31 cache tests and two real refresh-cache hits without
altering the process platform identity. Correction `8c4056c` is pushed; rerun
https://github.com/philpem/veriputer/actions/runs/38838874946 uses the same base
and verified selection digest. Both jobs pass with the same 121 tests and 53
trace programs: cold job 1776 seconds, restored 149 seconds; smoke/lint/check
steps 1748/123 seconds; selected runners 1737.807/113.566 seconds. Cold makes
69 builds and four within-job hits; restored makes 73 hits and zero cache
builds. All 69 complete executable manifests match, including source inputs,
build environment/toolchain and executable hashes. Exact archive: 9956390
bytes; save two seconds, restore subsecond (API timestamps report zero seconds
at one-second resolution). Twenty-one fake cache-test events are excluded.
Tracked evidence: `docs/investigations/test-harness-hosted-profile.json` and
`docs/investigations/test-harness-performance.md`. First failure remains a
separate tracked diagnostic record. The restored diagnostic fits eight minutes
for this workload; cold does not. Production quick remains eight minutes and
was not run by this diagnostic dispatch.

Next hosted work: decide how broad cold selections reach required coverage
(separate cold path or jobs with isolated workspaces); caching alone cannot
make this cold workload fit eight minutes. Then evaluate the one remaining
legacy `QuickCorpus` trace-model build in `scripts/run_sim.py`: restored still
spends 27.565 seconds compiling `obj/t425_top` with `tb/tb_t425.cpp`. Preserve
wrapper/parameter identity and private runtime images/traces; do not equate
an archive restore with an executable hit. The existing diagnostic archive
shares the production helper-hash prefix; verify the target event's actual
restore and hit counts rather than assuming cache availability.

The remaining static audit in
`docs/investigations/test-harness-cpp-cache-profile.json` identifies 20
configurations in 12 files consuming 72.281 seconds of fresh build calls in
the earlier warm profile. Prioritise existing conservative-scope migrations
before generated-source extensions: arithmetic unit fixtures (14 configs),
retained ACK/boot handover/boot-wire/memory reset (four), link engine/port
(two). Preserve parameter/macro pairs, DIV timeouts, memory-reset x-initial
and distinct C++ drivers. These are potential costs to remove, not measured
savings. Preserve generated-source identity and ISPY follow-up above.

### Current complete warm profile — done (2026-10-16)

At `8c4056c`, unchanged unittest discovery passes all 791 tests without skips
in 441.340 seconds (7m21s), excluding preceding lint, with no concurrent local
validation. All 73 real requests hit 69 existing executables (39 requests/35
repository entries, 34 requests/34 explicit entries); helper stdout and profile
agree, with fake cache-test builds excluded. Three migrated fixture setups
total 0.729 seconds versus historical 42.899 seconds. The 457.964-second
previous whole-suite sample had nine fewer harness unit tests; the observed
16.624-second difference is not an isolated causal speedup ratio.

Tracked evidence: `docs/investigations/test-harness-current-warm-profile.json`.
ISPY's three topology bodies total 167.722 seconds. Remaining Verilator build
requests total 144.182 seconds including incremental no-ops; direct native
compiler requests total 28.654 seconds. Do not treat these overlapping request,
fixture and test timings as additive wall-time accounting. Preserve the static
configuration priorities above and defer general test workers until legacy
build/run paths are isolated.


### Cold CI routing and remaining static reuse — implementation done (2026-10-16)

Continue from `118add2` on `work/test-harness-improvements`:

- `scripts/verilator_cache.py` adds validated cache-only lookup and typed
  `CacheMiss`, without compiling or deleting invalid entries on a miss. The
  inherited `T425_CACHE_ONLY=1` policy applies only to real repository roots;
  deliberate fake cache builds in temporary unit-test roots still execute.
  Policy does not change build identity.
- `scripts/run_quick_checks.py --defer-cold` stops on a cache miss and records
  `passed: false`, `deferred: true`, exit 75. Failures, other errors, skips and
  unexpected successes fail instead. Corpus preflight validates both selected
  T425/T800 executable variants before child execution. `--selection` rejects
  saved head/base/workload drift, including when input/output paths coincide.
- `.github/workflows/ci.yml` uses `quick-warm` (eight minutes), conditional
  `quick-cold` (45 minutes) and required `quick` aggregation. Only validated
  route evidence in `scripts/quick_ci.py` can choose cold execution or pass.
  The cold tier reruns the full saved selection; cancellation and incomplete
  coverage cannot pass. Manual quick accepts a strict `comparison_base` for
  reproducible hosted validation. Both tiers retain identical MAKEFLAGS/tool
  identity, and only completed coverage saves cache entries.
- All built-in `scripts/run_sim.py` models now use conservative cache reuse.
  Atomic relative executable symlinks preserve named legacy paths and CLI return
  values across host/container mount paths.
  Builds selecting the same named alias still require serialisation; this does
  not enable general parallel test workers. Source/flag/path capture matches
  HEAD across 410 profiles, including waves, device identity and FPU selectors.
- Twelve remaining static C++ fixture files use conservative reuse for all 20
  configurations. The independent old/new capture preserves 34 simulator
  launches across 26 tests, ordered flags/source lists, parameter/macro pairs,
  DIV build/run timeouts and memory-reset x-initial. Runtime assertions remain;
  simulators use private temporary cwd. Compile status checks are delegated to
  the shared helper's failure handling.
- Existing CLI/source/plumbing/release tests now inspect the cache request
  boundary rather than intercepting toolchain fingerprint subprocesses. Named
  executable replacement tests preserve an already-open old image and retain
  the previous alias on build failure.

Validation: 103 focused cache/runner/router/CLI/source/plumbing/release tests
pass. All 269 smoke tests and 18 synthesis profiles pass. The first full
regression passes 802 tests in 1682.909s with mixed cache state and concurrent
synthesis. A final frozen-source warm `T425_CACHE_ONLY=1 make test` passes all
802 tests in 370.545s (6m11s), with no concurrent local validation. Managed
repository builds are forbidden in this final run; fake-root unit builds and
direct generated/native builders remain allowed. This is not a controlled
cold/warm whole-suite pair. The preceding warm sample had 11 fewer harness
tests; do not infer an isolated causal speedup ratio.

The isolated 20-configuration static fixture measurement passes all 26 methods
and retains 34 launches: 76.407s cold (20 builds), 4.783s warm (20 hits, no
builds). Timed helper requests total 74.541s / 2.908s; whole-pass measurements
include an extra fingerprint per request. Tracked evidence and source hashes:
`docs/investigations/test-harness-cold-routing-profile.json`. Real three-trace
routing witness: empty cache defers in 0.342s, cold execution passes in 13.559s,
warm execution passes in 1.128s. This witness preceded the relative-alias fix;
the final full regression covers the corrected alias implementation.
Actionlint 1.7.7, strict MkDocs and diff checks pass before commit.

### Hosted cold routing validation — done (2026-10-16)

At `631ad5b`, run `38874049423` defers its fast attempt in 0.306s,
completes all 237 selected tests in 1501.238s (cold job 1557s), and passes
required `quick`. Run `38877428824` restores its exact 11,350,873-byte archive
and passes the identical 58-suite/53-program selection in 80.176s (fast job
118s, cold skipped, required quick passes). Base remains
`757f81e68275fac168293d785682fb5a17008cc8`; digest
`bcae29f2772ef5948f6ae72f1532d6e206ead077047e00375382eea49e79795c`.
Tracked evidence: `docs/investigations/test-harness-cold-ci-profile.json`.
Visible non-unit markers are 90 builds/four hits cold, zero builds/96 hits
restored. Child diagnostics are captured and warm corpus preflight adds
parent-side requests: these are not complete inventory counts. No full
manifest equivalence or eight-minute guarantee for all PR workloads is
claimed; this validates manual quick dispatch at an explicit base.
The cold job downloads the original warm job's immutable selection artifact
name, including its run attempt; retrying only cold must retain that name.
Keep generated-source support deferred; uncached direct builders can still
compile in the fast tier. Preserve ISPY coverage and the remaining
generated-source identity precautions above.

### Child-process cold routing correction — implementation done (2026-10-16)

Review during hosted run `38874049423` found that selected fixtures such as
`tests/test_boot.py`, `tests/test_soc2.py` and `tests/test_sim_stub.py` convert
a child `run_sim.py` cache miss into an ordinary failure. The trace preflight
did not cover these callers. `scripts/run_sim.py::cli` now carries only typed
misses through reserved stderr JSON and exit 75. During `--defer-cold`,
`scripts/run_quick_checks.py::child_cache_misses` restores a typed miss only
for the exact repository script/current interpreter, reserved status and one
valid key/root record. Malformed reports and semantic failures stay failures;
commands and capture settings remain unchanged. No helper or build identity
changes.

Independent 88-test focused gate passes. Real child witness preserves the
stub trace/memory assertions plus three trace programs: miss defers in 0.369s,
cold passes in 18.383s, warm passes in 1.367s. The full regression passes 805
tests in 388.400s with managed compilation
forbidden and concurrent synthesis; treat this as a correctness gate rather
than an isolated warm timing. All 269 smoke tests and 18 synthesis profiles
pass. Strict MkDocs and diff
checks pass before commit. The four executable/test files stayed frozen
through these final gates.
Corrected revision `720fde0` passes hosted run `38877551692` at the same
base and selection digest: 240 tests in 70.810s, fast job 120s, cold skipped,
required quick passes. Three extra harness tests distinguish this from the
237-test cold/restored pair at `631ad5b`; do not compare them as one revision.

Next reuse phase: start generated-source support with
`tests/test_engine_wake_pc.py`, then `tests/test_current_word_coherence.py`,
then `tests/test_fp_activation_rtl.py`. Freeze a logical POSIX path-to-bytes
mapping before fingerprinting; keep staged inputs outside the compiler-output
subtree exempted by dependency validation. Preserve include ordering and
current-word fast/slow wrappers outside their flattened `rtl/` clone; FP peer
requires `--prefix Vt425_top`. Reject invalid paths and undeclared
dependencies; invalidate on
include-shadow changes; test changed override contents at the same path,
relocation, mutation during builds and typed cache-only misses. Qualify or
reject path-sensitive `__FILE__`. Generated C++ support remains separate.
For ISPY profiling, measure build/setup, spawn-to-LISTEN, actual client lifetime,
post-client shutdown, read-deadline simulation cycles and trace volume. Three
cyclic topologies already overlap: collection wait durations are not individual
lifetimes. Measure per-record trace flushing before proposing changes; preserve
all traces, discovery maps, node-boot assertions and timing policies.

### ISPY runtime profile and overlap probe — done; adoption deferred (2026-10-16)

Tracked evidence: `docs/investigations/test-harness-ispy-runtime-profile.json`.
Unchanged three methods/five topology cases pass in 161.396s: setup 1.712s,
line 46.958s, concurrent cyclic group 97.254s, single 15.468s. Five model hits;
post-client simulator waits total 0.004s. One local probe overlaps those same
three TestCase instances after one class setup and before one teardown, with
private sockets/results/cleanup. All original assertions/maps pass in
109.297s (52.100s less), with peak five simulator/client pairs. Ring3 lifetime
rises from 97.246s to 107.452s under contention. No production schedule change
or general parallel-worker support was implemented.

The all topology's node-zero trace has three fewer records (5554 -> 5551,
310 fewer bytes); other fourteen files have matching counts/bytes but no
content-equivalence proof. Raw traces were not retained. Next priority before
adoption: repeat serial/concurrent runs with raw traces retained, localise
this delta against host-command arrival, read deadlines and Q/disconnect
termination in `tb/tb_ispy_net.cpp`, and characterise baseline variation.
Preserve all maps, active-node trace assertions, clock/timeouts and coverage.
Only adopt overlap after explaining the trace difference and measuring under
intended CPU limits. Generated-source reuse and native relinking remain
separate follow-ups with the implementation constraints above. The normal
profile briefly overlapped strict documentation validation; neither sample
had concurrent local hardware validation. No causal trace-I/O claim is made.

All implementation commits are pushed on `work/test-harness-improvements`.
This publication is documentation-only: strict MkDocs and diff/link/JSON
checks apply; do not replay hardware gates solely for these results.

### ISPY retained-trace investigation and bounded overlap — done (2026-10-16)

Continue after `91108cd`. Four alternating normal/concurrent samples retained
all raw JSONL before cleanup, with the original three methods/five cases,
flags, clock/read-timeout policy and assertions. All 20 topology cases pass:
normal 164.045s / 165.467s; concurrent 103.324s / 110.390s. All six comparisons
preserve every field/type in all fifteen files: 68/90 files byte-identical;
common PC/fn/op/Wptr sequences match. Differences are timer propagation,
channel wake-write attribution, a conditional run-queue-link write and
terminal work. Exact queue occupancy is inferred, not exposed in the trace.

All four all/node-zero traces have 5551 records, reproducing the lower count
under the normal schedule too. One concurrent single trace adds 29 terminal
records. A controlled final-close diagnostic uses one wrapped client binary
and two focused all cases (zero / 5000us delay), with unchanged simulator/read
deadlines. Both pass; the delay adds 45 records, whose first three occupy
310 bytes. This establishes an EOF termination-window mechanism; the lost
historical pair's exact three records cannot be reconstructed.

Implemented fixture-specific `_TopologyOverlap` and `load_tests` in
`tests/test_ispy_topologies.py`. Complete module selection overlaps five
process pairs, while standard unittest methods/results/class fixtures remain
serial. Direct/partial/skipped selections preserve their existing work.
Per-topology ExitStacks, worker barriers and class cleanup cover failure and
failfast; native clients are killed/reaped, and setup failures release their
directories. All 17 focused `tests/test_ispy_overlap_lifecycle.py` tests pass;
they are included in `make smoke`. Root AST checks preserve all original
subprocess calls, single/line methods, `_finish`, `_assert_full` and the
multi-link subtest assertion body. Shared cache helper/RTL/harness unchanged.

The actual production module-loader sample passes all three methods/five
cases in 111.850s with five cache hits and ten successful process exits,
31.8–32.4% below the two normal samples. Trace retention is included; no
concurrent hardware/docs validation ran during that sample. Full-gate timings
alongside synthesis are validation only, not isolated performance evidence.
Smoke passes 286 tests; full regression passes 822 tests in 334.943s
(alongside synthesis); all 18 synthesis profiles, strict documentation build,
source/evidence checks and diff checks pass.

Published self-contained comparisons/source pointers in
`docs/investigations/test-harness-ispy-trace-investigation.json`; prose in the
performance investigation, verification and maintenance guides. This phase
is complete. Generated-source reuse in `tests/test_engine_wake_pc.py`,
`tests/test_current_word_coherence.py` and `tests/test_fp_activation_rtl.py`,
then native relinking, remain separate measured follow-ups. Do not introduce
general parallel test workers before isolating all legacy output directories.

Next implementation breakdown (read-only audit; not started):

1. Extend `scripts/verilator_cache.py` with immutable logical identities and
   private materialisation for generated HDL. Current `describe` hashes real
   temporary paths, so simply wrapping these commands will miss each session.
   Retain repository dependency scope: explicit scope is HDL `--binary` only
   and cannot serve these C++ fixtures. Preserve ordered operands, flattened
   source layout and existing include search; do not add override-file sibling
   directories as includes or strip arbitrary temporary prefixes. Cover content
   changes, includes, path collisions/traversal and snapshot mutation.
2. Migrate `tests/test_engine_wake_pc.py` first (one model, sixteen RTL runs):
   preserve `T425_ENGINE_WAKE_CORE`, sorted cloned sources, `-GSELF_TICK=0`
   and `tb/tb_engine_wake_pc.cpp`.
3. Migrate `tests/test_current_word_coherence.py` next (fast/slow models):
   preserve `T425_CURRENT_CORE`, distinct engine-busy connection in slow top,
   source order, variant selection and `TB_TIMING=1` runtime setting.
4. Migrate only the generated peer in `tests/test_fp_activation_rtl.py`;
   its ordinary FPU model already uses cached `run_sim.build`. Preserve mixed
   tracked/generated inputs, `--prefix Vt425_top`, `-O2 -std=c++17`, embedded
   FPU parameters and public-port rewiring.

Keep compilation `timeout=None` for these currently unbounded builds; the
helper's 300-second default would change behaviour. Preserve runtime argv,
private images/traces, cwd and assertion bodies. A helper change invalidates
existing helper-hashed keys, so plan fresh cold/warm evidence and required
code gates; do not infer savings from historical build times alone.

### Generated-HDL snapshot reuse — done (2026-10-16)

Continue after `de6cf20`. Implemented `GeneratedSources.capture(directory)` and
`generated_sources=` in `scripts/verilator_cache.py`. The frozen logical HDL
tree is fingerprinted independently of temporary roots; source/include
operands relocate into private staged inputs, retaining original hierarchy,
source order and tracked include lookup. Conservative repository scope stays
in force. Original/private mutation, unsafe paths, unsupported path-sensitive
HDL and undeclared compiler dependencies prevent publication. Per-key locks,
cache-only routing, executable verification and atomic publication remain.

Migrated `tests/test_engine_wake_pc.py`, `tests/test_current_word_coherence.py`
and only the generated peer in `tests/test_fp_activation_rtl.py`. Current-word
generates both fast/slow variants before one capture. All runtime helpers and
test ASTs remain unchanged; original build argv/order/source bytes match after
normalising private paths. Both core override hooks exclude sibling headers;
all migrated calls preserve unbounded compilation with `timeout=None`.

Twelve new unit tests bring the cache suite to 46. The real mixed-source
`tests/test_generated_source_cache.py` witness passes relocation reuse and
observable invalidation for generated HDL, generated/tracked includes and a
native header. Helper changes select this witness and all three migrated
fixtures in `scripts/run_quick_checks.py`; routing assertions pass.

Isolated ten-CPU Docker samples, unchanged source hashes throughout:

- Original fixtures: 7 tests in 44.777s, four uncached generated builds and an
  already-cached ordinary FPU model.
- Migrated fresh isolated cache: 7 tests / 64 simulator launches in 60.152s,
  five builds including the ordinary FPU model; this is a broader cold build
  than the original baseline, not a direct cold-time comparison.
- Warm: same 7 tests / 64 launches in 2.079s, five hits.
- Identical override bytes at another path: same coverage in 2.070s, same five
  keys/executable hashes; deliberately invalid sibling header not included.
- Changed core bytes at the same override path: 5 tests / 62 launches pass,
  three distinct affected model keys/builds. This check ran alongside gates;
  its runtime is validation only.

All required gates pass: smoke 298 tests, full regression 835 tests in
1765.592s after fresh managed-key builds (partly alongside synthesis), and all
18 synthesis profiles. Strict docs/source/evidence/diff checks pass. A separate
isolated warm discovery passes all 835 tests in 279.918s (4m40s), with 152
observed managed requests reusing 117 existing executables, no managed misses
and unchanged source hashes. This excludes preceding lint; child cache calls
and direct legacy compilers are outside the managed observer. The dedicated
small provenance witness deliberately compiles five fresh models.

Self-contained evidence ships in
`docs/investigations/test-harness-generated-cache-profile.json` and
`docs/investigations/test-harness-warm-generated-profile.json`, with the wider
build inventory below. Verification, maintenance and performance guides cover
the new interface and its limits. This phase is complete; all runtime/assertion
checks and core override policies are preserved. User's existing 664 PLAN
additions and `.opencode/` remain outside this phase's commit.

The next phase should target measured setup/compiler cost below. Do not add
a native cache without source/header/toolchain provenance and a cold/warm
comparison.
General worker parallelism still requires all fixture/run paths to be isolated.

Scope correction from the wider call-site audit: these three named migrations
are not a complete cache conversion. Nineteen direct Verilator build sites
remain across eighteen test files, plus two TVS runner build functions and
separate native links. Some already use incremental or mtime/manifest reuse;
site/configuration counts do not establish fresh compiler work or runtime cost.
`T425_CACHE_ONLY` governs managed calls only. The published inventory and
warm profile distinguish static, generated-native and mixed candidates for the
next phase; the present generated snapshot API is HDL-only.

The tracked inventory is
`docs/investigations/test-harness-remaining-build-audit.json` (33 source hashes,
AST callable locations and caller relationships verified). Fifteen direct
Verilator sites use tracked inputs; four generate native/mixed sources:
`test_fp_convert`, `test_ispy_pacing`, `test_move_words` and the routing method
in `test_ispy_topologies`. Ordinary `build_model` candidates include the
control-record/shared branch/debug setups, event/ALT helper, MOVE2D, scheduler
matrices/timing and transport fixtures. Preserve existing named executable and
archive paths or explicitly redesign their native relinks. TVS builders keep
separate provenance and require their own cache/manifest compatibility review.

Next phase, ranked by the isolated warm sample's compiler-request wall time
(requests can be incremental; do not call these fresh compilation counts):

1. `tests/test_control_records.py`, `tests/test_branch_timing.py` and
   `tests/test_debug_break_rtl.py`: 35 combined requests / 23.353s. Design
   executable/native-link reuse for their shared model/archive dependencies.
   Ordinary `build_model` publishes only one executable and discards generated
   makefiles/archives, so a mechanical substitution would break downstream
   relinks. Compare immutable output bundles with consolidating tracked
   harnesses; preserve configurations, trace assertions and caller ownership.
2. `tests/test_ispy_topologies.py::TestIspyLinkRouting`: three requests / 7.833s.
   It generates both a Verilog stub and C++; current snapshots support HDL
   only. Prefer stable tracked C++ harness inputs where practical, or design
   native snapshots with source/header/path provenance. Preserve every routing
   topology and asymmetric acknowledgement assertion.
3. `tests/test_move_words.py`: four requests / 3.774s, generated native probe
   plus links; `tests/test_link_throughput.py`: one request / 3.460s (tracked
   inputs); `tests/test_fp_convert.py`: one request / 2.673s, generated native
   input; `tests/test_ispy_pacing.py`: one request / 2.589s. Keep all timing,
   state-reset, numeric and transport checks. The static link-throughput model
   is a small independent candidate if the shared native-link design needs
   more investigation.

ISPY's first topology method accounts for 104.563s of warm wall time including
all five overlapping pairs, not line-only cost. Corpus execution is 16.157s.
The new provenance witness takes 14.330s including 13.113s of intentional real
compiler calls; keep that correctness workload distinct from optimisation
candidates. Do not introduce broad parallel test workers without fixture/run
isolation or trim coverage to improve timing figures.


## Test harness improvement phase 7: control-family build reuse (complete)

Branch: `work/test-harness-improvements`; baseline `e68d61e`. The measured
control-record/branch/debug setup now uses fixed final-executable
bundles in `scripts/control_build_cache.py`. Three mode bundles publish sixteen
executables; the debug native-memory model uses ordinary `build_model` as a
seventeenth executable. Generated archives and headers remain private. The
existing shared cache helper and RTL/testbench sources remain unchanged.

The fifteen public tests and three runtime helpers in
`tests/test_control_records.py`, `tests/test_branch_timing.py` and
`tests/test_debug_break_rtl.py` retain identical ASTs outside fixture setup.
The unchanged baseline passes fifteen tests and 1,186 simulator launches in
27.471s, with existing build objects already warm. An empty isolated cache
passes the same workload in 73.589s with seventeen build/link requests; warm
reuse with builds disabled passes in 7.467s with zero compiler requests and
identical keys/executable hashes. The warm group saves 20.004s (about 3.7x).
The cold conditions differ, so no cold-time improvement is claimed.

Twelve pure bundle tests pass; the dedicated tiny real-model witness passes
in 13.670s and adds correctness workload to full discovery. Direct warm
selections preserve control 5 tests/197 launches, branch 7/467, debug 3/522,
and a single control method 1/96, with compilation forbidden. These checks
use private runtime artifact directories alongside gates; timings are
validation only. Normal fixture runtime paths remain shared.

All required gates pass: smoke 310 tests (1.345s), full regression 849 tests
(357.279s, no skips, fresh default-cache bundles/native-debug builds alongside
synthesis), all eighteen synthesis profiles, strict MkDocs and diff checks.
The full timing excludes preceding lint and is not an isolated warm profile.
Self-contained source/toolchain/recipe/AST/key/hash and workload evidence is
published in `docs/investigations/test-harness-control-cache-profile.json`;
verification, maintenance and performance guides are updated. Baseline
observer ownership and environment-query classification corrections are
recorded explicitly. The shared cache helper and RTL/testbench inputs stayed
unchanged. This phase is complete; existing user PLAN additions and
`.opencode/` remain outside the phase commit.

Direct cold class selection eagerly links the whole shared family, adding
seven links for control-only, four for branch-only and three for debug-only
selection compared with their previous setups. Test execution stays selected;
shared runtime BUILD paths still require serial execution.

Next implementation: migrate
`tests/test_ispy_topologies.py::TestIspyLinkRouting.test_asymmetric_link_ack`
(previous warm compiler requests: three / 7.833s). It generates both HDL and
C++; the current GeneratedSources API accepts HDL only, and its bounded
CFLAGS reject `-DNET_TOPOLOGY`. Prefer extracting the unchanged native body
to tracked `tests/fixtures/ispy-routing/routing.hpp`, with three tiny tracked
`.cpp` wrappers defining NET_TOPOLOGY 2/3/4 before including it. Direct native
operands and sibling headers are already fingerprinted; keeping them outside
`tb/` avoids invalidating unrelated repository-scope entries. Capture only
the generated boundary HDL in a separate `inputs/` directory, keep outputs
outside it, and use existing `build_model(..., generated_sources=snapshot,
timeout=None)` with accepted `-CFLAGS '-std=c++17'`. Verify that the interface
extractor and loader-width assertion remain, and preserve real `ispy_net.v`,
ring/ring3/all configurations (nodes 2/3/2), both edge directions, four data
patterns and four acknowledgement phases: all 256 data/valid/ACK checks.
Measure unchanged/cold/warm coverage before claiming a gain. This proposal
is read-only preparation; no routing implementation has landed in phase 7.

Diagnostics follow-up: existing `scripts/quick_profile.py` observes ordinary
`build_model` requests, while `.github/workflows/harness-performance.yml`
inventories `obj/test-cache/*/manifest.json`. Those observers omit nested
bundles even though the recursive CI archive saves/restores them correctly.
Add explicit bundle request/key/hash events and nested manifest inventory/
artifact upload before interpreting hosted diagnostics as complete cache
inventories. The phase-7 local observer includes both cache types explicitly.


## Test harness improvement phase 8: routing reuse and hosted checkpoint (complete)

Branch: `work/test-harness-improvements`; baseline `18ce011`. The earlier
GitHub comparison at `8c4056c` (run 38838874946) passed identical 38-suite /
53-program coverage: 29m36s cold, 2m29s restored, all 69 executable hashes
matching, 73 restored hits and zero managed builds. GitHub run history checked
again this phase confirms no later performance pair through `18ce011`;
subsequent quick-routing validations are separate from performance benchmarks.

Implement routing reuse with tracked native C++/topology wrappers outside
`tb/`, existing generated-HDL snapshots and unchanged three topology runs /
256 routing checks. Preserve the full network class and release-only policy.
Add focused quick selection for the new routing fixture files. Extend
`scripts/quick_profile.py` to observe bundle requests and complete role hashes,
and `.github/workflows/harness-performance.yml` to inventory/upload nested
manifests. Keep shared cache helpers byte-identical, avoid fingerprint churn
and preserve ordinary event schemas and failure semantics.

Local implementation is complete. Routing measurements pass one test / three
simulator launches / 256 checks per pass: original 8.317s, empty isolated cache
8.969s (three builds), warm 0.509s (three hits, compilation forbidden). Original
2,358-byte C++ checker and generated stub bytes are preserved; nonrouting
classes/functions retain source bytes and ASTs, and all three cold/warm keys
and executable hashes match. Source/toolchain/recipe/manifest and preservation
evidence is published in
`docs/investigations/test-harness-routing-cache-profile.json`.

New profiler validation passes 31 focused tests and all fifteen real
control/branch/debug methods: nine production bundle hits with all sixteen
role hashes, plus one native-debug model hit. Private runtime artifacts avoid
collisions with the full gate; no extra tool/build requests are introduced.
An initial observer attempt omitted MAKEFLAGS= and correctly rejected
incompatible keys; the corrected check is recorded separately.

Root gates pass: smoke 310 (1.399s), full regression 852 (314.919s, no skips,
with concurrent synthesis and preceding lint excluded from unittest time),
all eighteen synthesis profiles, actionlint1.7.7, strict MkDocs and diff checks.
Shared cache-helper hashes remain unchanged. Implementation `37c492f` and
correction `b1669e6` are committed and pushed. The paired hosted checkpoint and
normal restored quick route are verified below.
The new selected workload is broader; raise only the diagnostic ceiling from
35 to 45 minutes, matching the existing cold tier. The routine quick ceiling
remains eight minutes. Compare exact head/base/selection identities, genuine
production cache requests, model/bundle manifest hashes and archive transfer
costs after completion. Keep failed or partial runs distinct; do not compare
the old 38-suite timings as an equal-workload before/after speedup.


### Phase 8 interim results and diagnostic correction (complete)

Implementation `37c492f9fd2d98e3863f82cef6920f823bb0aabc` is pushed.
Paired GitHub run https://github.com/philpem/veriputer/actions/runs/38911464815
passed at original base `757f81e68275fac168293d785682fb5a17008cc8`:
70 suites / 305 tests / 53 trace programs, selection digest
`0c919ee90f5fe988f3fa20972492131fd0373df8202ce3e9c319a995012b7505`.
Cold job: 1,665 s (27m45s), selected runner 1,625.256 s. Restored job:
511 s (8m31s), including 388 s tool installation and 110 s smoke/lint/checks.
All 103 observed ordinary requests and nine bundle requests hit on restore,
with zero build requests. The archive contains 102 ordinary models and three
bundles / sixteen roles, 14,202,890 bytes; three ordinary entries belong to
child drivers outside the parent observer. Compare exact manifests and hashes
before publishing. The earlier 38-suite benchmark has different coverage.

A separate normal quick run, https://github.com/philpem/veriputer/actions/runs/38916353820,
deferred in 0.341 s on its first cache miss and entered the cold tier. The
paired diagnostic used `make quick-check QUICK_ARGS="..."`, which exports
that command-line override through MAKEFLAGS. Normal quick forces MAKEFLAGS
empty. Changing only this manifest field reconstructs the exact missing key
`802b227b7d8e80accadfeb246b4e25e4c1e182a3c3946db0d9dc140ab5e774ef`.
The pair is valid within its recorded environment; its archive cannot seed
normal quick. Preserve conservative fingerprints and existing manifests.
The normal cold tier subsequently passed in 36m24s, selected runner
2,135.445 s: the same 305 tests and 53 programs, no skips. The required quick
gate passed and the normal archive was saved (27,174,254 bytes, cache ID
9055201315). The corrected-head warm repeat passes, as recorded below.

The diagnostic now uses the environment assignment
`QUICK_ARGS="--base $COMPARISON_BASE --require-base --profile" make quick-check`.
A regression executes the actual workflow command through GNU make, checks all
runner arguments and empty MAKEFLAGS, and demonstrates the old contamination.
The first full gate attempted all 853 tests in 478.605 s but hit the existing
180 s multi-link ISPY watchdog while synthesis and unrelated host builds ran.
The other 852 tests completed without errors. Preserve that failed log; rerun
the complete regression after synthesis, without changing the watchdog.
The initial synthesis process exited 143 before completing the alternate
profiles; twelve profiles had passed. A detached Docker container now runs the
full regression and then the entire synthesis gate sequentially, preserving
both initial logs and all existing watchdogs.
Sequential retry passes all 853 tests without skips in 303.420 s (314.186 s
including preceding lint). All eighteen synthesis profiles pass in 1,011.494 s.
Smoke 310, actionlint 1.7.7 and strict documentation checks pass.
Correction `b1669e6` is pushed; the normal restored quick result below completes
phase 8 within the unchanged eight-minute tier.

The isolated whole-suite warm checkpoint at `37c492f` passed all 852 tests in
269.519 s (4m29.5s), with no skips and unchanged source hashes. All 156 observed
ordinary requests reused 121 pre-existing models; nine bundle requests reused
three families / sixteen executables, for 137 completed entries. Production
managed misses were forbidden; child Python cache calls and direct Popen work
remain outside this observer. Two tiny correctness witnesses intentionally
made seventeen compiler/link requests (26.667 s combined), separate from
production reuse. Evidence:
`docs/investigations/test-harness-warm-routing-profile.json`. The older
835-test checkpoint took 279.918 s; seventeen additional tests, new compiler
witnesses and single-run conditions prevent a causal whole-suite speedup claim.

### Phase 8 completed normal warm validation

GitHub run https://github.com/philpem/veriputer/actions/runs/38923511180 at
`b1669e626dab2e68aae2daa2cf2a98ef6aab69e7`, original base
`757f81e68275fac168293d785682fb5a17008cc8`, passes
all 306 tests / 53 trace programs in 89.793 s, with no skips, deferral or cache
misses. The same seventy suites include the new GNU Make regression. Warm job
134 s (2m14s): tools 22 s, archive restore 2 s, smoke/lint 10 s, selected step
90 s. It restores the normal cold archive from run 38916353820, skips the cold
tier and passes required `quick`. Full selection/result/job evidence is tracked
in `docs/investigations/test-harness-hosted-interim-profile.json`.
This verifies routine reuse of the normal cold archive. A corrected diagnostic
pair and diagnostic-to-production archive transfer remain unmeasured; do not
claim them from the earlier MAKEFLAGS-contaminated pair.

## Test harness improvement phase 9: remaining fixtures and hosted setup (done)

Hosted setup is now the largest observed restored-job cost: tool installation
varied from 18 s to 388 s on otherwise matching runner images. The restored
log pins 372 s to downloading 29.9 MB of package archives at 80.5 kB/s; it
does not prove the cause of that transfer rate. Investigate a smaller package
closure (`apt-get -s` with/without `--no-install-recommends` first), archive
caching or a pinned toolchain environment separately
before widening the routine eight-minute limit. Keep tool identity and cache
compatibility checks intact; one slow setup sample does not establish a trend.

Fresh remaining compiler-request ranking (incremental requests included):
MOVE words: four / 3.843s; link throughput: one / 3.620s; FP conversion: one /
2.722s; pacing: one / 2.698s.
Prefer the small independent throughput/FP-convert/pacing migrations next,
without shared-helper or `tb/` fingerprint churn:

- `tests/test_link_throughput.py::TestLinkThroughput.setUpClass`: ordinary
  `build_model(..., timeout=None)`, retain private `Vlink_engine_dut` alias,
  sorted link HDL operands, LINK_DMA_CAPTURE/LINK_BYTE_ENABLE and all eight
  transfer modes, 256-byte transfers, receive gaps, backpressure and reset.
- `tests/test_fp_convert.py::TestFpConvert.setUpClass`: extract the exact
  evaluated native C++ to tracked `tests/fixtures/fp-convert/convert.cpp`,
  ordinary build with existing timeout=120, keep cls.exe as str. Preserve all
  eight tests/check_vectors, runtime timeout=30, Fraction/rounding/nonfinite/
  extended/NOROUND policies.
- `tests/test_ispy_pacing.py::TestIspyPacing.test_age_reset_backpressure_and_zero_delay`:
  extract native bytes AFTER its initializer_list replacement to tracked
  `tests/fixtures/ispy-pacing/check.cpp`, ordinary build timeout=None; keep
  real ispy_net.v and delays 0/14/28/56 and reset/age/backpressure checks. Leave
  the separate host-transport test byte/AST-identical, including both timer
  policies and all socket/process timeouts. Add focused quick rules for both
  new fixture directories. Measure original/cold/warm per candidate.

MOVE words needs a dedicated final-executable bundle: generated instrumented
tb_t425 native source, real/virtual models and real archive-linked wake/reset
drivers. Ordinary build_model discards that archive. Prefer three real-mode
executables plus one virtual, retaining the generation dependency on production
tb_t425.cpp. Four independent model builds add cold work and require an
explicit tradeoff. Preserve four tests, 56 trace/timing launches, seven wake and four reset
launches, physical word strobes, resumable journal, complete golden records
and reset phases 113–116. Its shared runtime BUILD still requires serial work.


### Phase 9 implementation scope (2026-10-16)

Continue from `6a18b36` on `work/test-harness-improvements`. User prioritised
reusing runner/tool setup to avoid slow package downloads. Standard hosted
jobs use fresh VMs; implement shared provisioning that caches only private
APT package archives, keyed by runner image/architecture, implementation and
refresh generation. Retain authenticated index refreshes and existing full
package recommendations, validate restored package bytes against indexed
hashes, and leave ordinary APT resolution/installation failures visible.
Cache misses or newly selected versions may still download. Save completed
`.deb` files only, excluding locks and partial downloads. Keep the eight-minute
quick ceiling and actual installed-tool cache fingerprints unchanged.

In parallel migrate the three small fixture builds listed above. Preserve
native bytes, HDL recipes, runtime cases/assertions and existing timeouts;
measure original / empty cache / build-forbidden warm execution. Root owns
quick selection and workflow integration, reviews delegated diffs and runs
all required gates. Publish hosted setup cold/restored evidence independently
of selected test/cache timings. Preserve the 664 user-added PLAN lines and
`.opencode/`; do not stage this entire file.

Phase-9 implementation checkpoint: throughput, FP-conversion and pacing now
reuse final executables. Original/cold/warm samples preserve seventeen tests
and simulator runs; summed times 9.595/9.943/0.807 s, compiler requests 3/3/0.
All three cold/warm keys and executable hashes match; FP retains 39,842 rows.
Proof and scope: `docs/investigations/test-harness-phase9-fixtures-profile.json`.

Shared action `.github/actions/setup-hdl-tools/action.yml` invokes
`scripts/setup_hdl_tools.py`; APT archives are checked in one metadata batch.
Actual Ubuntu 24.04 probes reject same-size corruption and wrong version names,
and a fresh-container warm rehearsal retains all 173 archive/tool/package
identities with zero package archive bytes downloaded. Indexes still refresh.
Normal cache generation is UTC ISO week; setup-only diagnostic uses run/attempt
and an expected cold-key guard. Dispatch via existing `ci.yml` choice
`toolchain` to call `.github/workflows/toolchain-cache.yml` on this branch.
This avoids requiring a new dispatch workflow on the default branch.

Executable source is frozen. Thirteen provisioning tests and 34 quick-selection
tests pass; actionlint passes all three changed workflows. All eighteen
synthesis profiles pass in 901.086 s with unchanged RTL/Makefile hashes. Smoke
passes all 323 tests in 1.709 s. Full regression passes all 868 tests without skips in 270.021 s, after
synthesis and with all implementation source hashes unchanged. Keep phase 9 in progress until local gates and
hosted package cold/restored plus normal quick validation are recorded.


Phase-9 hosted checkpoint: setup-only run `38932437847` at `6f1ebdb` passes
cold and restored on fresh Ubuntu 24.04 runners. All 32 archive hashes,
installed package/tool identities and the exact cache key match; no archives
are evicted. Cold/restored provisioning takes 16.508/14.456 s. The restored
install downloads 0 B of 29.9 MB of archives; both jobs still fetch 12.4 MB
of indexes. This single pair establishes reuse, not a timing distribution.
Normal quick run `38932438882` passes 338 tests across 74 suites and 53 trace
programs: warm defers on the new FP-conversion executable, then cold completes
the identical selection in 153.991 s. Its explicit artifact lists omitted the
new setup report. Add `hdl-tools.json` to both quick artifact uploads, rerun
all mandatory code gates, then dispatch a normal warm follow-up at the fixed
head. Require complete coverage, skipped cold tier and an uploaded setup
report proving the ordinary weekly package cache hit before closing phase 9.

MOVE-word handoff refinement: `tests/test_move_words.py::setUpClass` currently
performs three unchecked literal substitutions in `tb/tb_t425.cpp`. A bundle
migration should require exactly one occurrence of each anchor and fingerprint
both the production source and evaluated instrumented bytes. The native driver
includes `Vt425_top_t425_top.h`; preserve `--public-flat-rw` and the matching
model-header/archive ABI for wake/reset links. Retain both original `-j 1`
model recipes, sorted `all_sources` inventory and default parameters rather
than copying the control bundle's `-j 2` recipe. Runtime workload totals 67
launches (56 trace/timing, seven wake, four reset), across four test methods.

A dedicated `scripts/move_build_cache.py` can publish four final executables
and a manifest under `obj/test-cache/move-bundles/`, building both models
privately and linking wake/reset against the real archive before publication.
Reuse existing provenance, compiler identity, locking and cache-only conventions
without changing shared helpers or production `tb/` bytes. Preserve each
driver's tick policy (probe/wake drive ticks; reset leaves them low), original
absence of Python subprocess timeouts, all 67 runtime argv sequences and
assertion bodies. Keep the shared runtime BUILD serial.

Artifact-upload correction gates pass: 323 smoke tests (1.698 s), 868 full
regression tests without skips (261.404 s), all eighteen synthesis profiles
(918.026 s), actionlint and strict MkDocs. Source/hardware hashes remain
unchanged during their gates. Commit the two explicit upload additions and
hosted evidence, then verify a normal warm run before phase-9 closure.


Phase 9 complete (2026-10-16): upload fix `a4bb7cf` is pushed. Final normal
quick run `38935837255` passes required quick with cold skipped: the identical
338 tests / 74 suites / 53 trace programs complete warm in 131.447 s, with no
skips, misses or deferral; warm job totals 173 s. The uploaded setup report
proves ordinary weekly exact-key reuse, 32 unchanged archive hashes and tools/
packages matching the setup diagnostic. Provisioning takes 14.107 s and needs
0 B/29.9 MB of archive downloads; index traffic remains 12.4 MB. This is one
sample, not a timing distribution or a cross-phase speedup. Evidence is in
`docs/investigations/test-harness-package-cache-profile.json` and prose in
`docs/investigations/test-harness-performance.md`.

The three small fixture migrations listed at phase-9 entry are done. Next
implementation work is the dedicated MOVE-word final-executable bundle detailed
above; no MOVE migration is implemented yet. Preserve the eight-minute quick
limit, package recommendations, shared-helper fingerprints and serial MOVE
runtime. The smaller APT dependency closure is deferred pending simulated
package-plan evidence. All mandatory code gates passed before `a4bb7cf`;
this final closure changes documentation/evidence only.


## Test harness improvement phase 10: MOVE-word bundle (done)

Continue from `0608c26` on `work/test-harness-improvements`. Implement the
phase-9 MOVE handoff with `scripts/move_build_cache.py`, focused pure-Python
cache tests, and `tests/test_move_words.py` setup-only migration. Preserve
production source and generated bytes, original two-model/native-link recipes,
private matching archive/header ABI, all four test bodies and 67 runtime
launches. Keep general/control cache helpers and production RTL/testbench bytes
unchanged. Root measures original incremental / empty bundle / build-forbidden
warm runs, verifies runtime bytes/argv/assertions, extends quick selection and
profiling, and runs smoke/full/synthesis plus strict documentation gates.
Publish evidence and exact remaining work before closure. Preserve the 664
uncommitted user PLAN lines and `.opencode/`.

Phase-10 measurement checkpoint: original incremental 5.124745 s, empty bundle
53.405997 s, warm with compilation forbidden 1.531228 s; four test methods and
67 launches in each, compiler/link requests 4/4/0. All runtime argv, input/output
hashes and 211 runtime-file hashes agree. Cold/warm key and four executable
hashes match. The cold sample builds both models from scratch, unlike the
original incremental sample; no cold improvement is claimed. Generated native
bytes (17,626) and all runtime method bytes/ASTs are unchanged. Initial relative
cache paths exposed broken aliases after compilation; resolving the explicit
cache directory fixes it, with a dedicated regression and real warm lookup.
Twelve cache tests and 38 quick tests pass; live profiling records one MOVE
hit, 67 simulator calls and zero compiler calls. The live profiling check ran
alongside synthesis and is excluded from performance samples. Proof/evidence:
`docs/investigations/test-harness-move-cache-profile.json`.

Mandatory synthesis/full gates are running. After they pass, publish the gated
implementation and validate normal hosted quick cold-to-warm reuse using phase
base `0608c265ae2701ec5181653c37368dba5b7c9137`; qualify this smaller selection
separately from phase 9's broad original-base workload. Keep phase 10 in progress
until that result and final next steps are recorded.

Next-candidate audit: twelve unchanged direct Verilator sites remain across
eleven test files, plus TVS1/TVS2 builders; static counts do not prove savings.
Historical warm requests mostly cost 0.05–0.06 s, potentially less than hashing.
The smallest measured native candidate is
`tests/test_verilatorlink_read_timeout.py::TestSimulatorReadProtocol.test_cycle_deadlines_and_buffer_ownership`:
tracked `tb/tb_ispy_read_protocol.cpp` plus `tb/ispy_read_protocol.h`, exact
`g++ -std=c++17 -O2 -pthread -Itb` recipe and unbounded Python subprocesses.
Its earlier compiler request cost 0.494 s. Benchmark complete method time and
fingerprint/dependency lookup before adopting a separate fixture-specific
native cache; keep all assertions and its three 10 ms runtime sleeps.

Two tracked hashes plus compiler version are insufficient: `-Itb` permits a
new `tb/algorithm` or other standard-header shadow, and include/linker/sysroot
environment can change dependencies. A fresh dependency-only probe using the
actual ordered recipe is a candidate bounded check; include system headers,
actual resolved compiler/effective toolchain and relevant environment. Preserve
that current CXXFLAGS are not passed by this recipe. Unsupported configurations
must stay explicit. Any cache would need executable hash/type/mode validation,
private locked/atomic publication, input rechecks, failure cleanup and typed
cache-only misses. Keep direct selection and compiler-unavailable skipping.
This native-cache design is not implemented; require measured benefit before
adopting the extra machinery. TVS provenance policies remain separate.

Phase-10 local gates pass: 335 smoke tests (3.591 s), all 884 full tests without
skips (344.584 s), eighteen synthesis profiles (895.288 s), actionlint and strict
MkDocs. Implementation/hardware hashes remain unchanged during the respective
gates; shared helpers and production RTL/testbench inputs still match baseline.
Commit/push the reviewed implementation and evidence, then dispatch normal
quick at phase base `0608c265ae2701ec5181653c37368dba5b7c9137`. Preview selection
is six suites and three smoke trace programs. Verify the typed MOVE miss routes
to completed cold coverage, then a follow-up reuses the same key with cold
skipped. Record uploaded setup reports separately from model-reuse evidence.


Phase 10 complete (2026-10-16): implementation `239397d` is pushed. Normal
quick `38940446652` defers the typed MOVE key after 7.101 s, then completes
77 tests / six suites / three programs cold in 59.879 s. Follow-up
`38940838132`, same head and phase base `0608c26`, completes the identical saved
selection warm in 7.738 s, without skips/misses/deferral; required quick passes
and cold is skipped. Warm job totals 56 s. Full typed key and logged cold-build/
warm-hit prefix agree. Normal artifacts do not upload MOVE manifests/binaries;
the helper validates executable hashes internally, while local samples provide
independently checked four-executable hashes. All three uploaded package reports
match tools/packages and 32 archive hashes; archives download 0 B, final setup
20.752 s, indexes still fetch 12.4 MB. This phase-specific pair is not a speedup
comparison against phase 9's broader selection. Evidence is in
`docs/investigations/test-harness-move-cache-profile.json`.

Next step is the native protocol-test fingerprint/dependency benchmark detailed
above, before choosing whether its roughly half-second build merits a separate
cache. No native cache or further direct-Verilator migration is implemented.
Keep shared helpers, testbench/RTL inputs, package closure, eight-minute quick
limit, TVS provenance and serial runtime paths unchanged. The closure updates
only documentation/evidence; all code gates passed before `239397d`.


## Test harness improvement phase 11: native-cache assessment (done)

From `ddd5263`, benchmarked the unchanged native protocol test before adopting
a cache. Seven sequential isolated Docker samples: complete-method median
0.513137 s (range 0.493994–0.560119), compiler 0.479716 s, runtime 0.033033 s,
retaining every assertion and three 10 ms sleeps. Fresh `g++ -M` discovery finds
185 files / 2,421,008 bytes in 0.037413 s median; hashing them 0.005944 s. Selected
47,419,795 bytes of compiler/link inputs hash in 0.041736 s; seventeen direct
queries take 0.017615 s. These are incomplete probe costs, not safe-cache hit
latency or a demonstrated end-to-end saving.

Temporary-copy discriminators preserve both repository inputs and previous
dependency hashes while a new `thread` search shadow changes dependency
resolution and binary identity, with all runtime assertions passing. An error
shadow fails fresh discovery. Actual linker traces and canonical-path rehashes
show inputs such as libc.so.6/libgcc_s.so.1 absent from the candidate queries.
Raw lexical aliases are qualified separately; they are not all missing files.
Compiler subprogram/loader/specs/search configuration remains unbounded.

Decision: standalone native-cache implementation is deferred. A roughly
half-second compile does not currently justify a new complete native ownership
framework; reconsider with an immutable toolchain boundary or a larger measured
native workload and a complete-method benefit. No production/test/build/CI/RTL
code changes in this phase; focused native probes resolve adoption uncertainty.
Evidence: `docs/investigations/test-harness-native-cache-assessment.json`;
prose: `docs/investigations/test-harness-performance.md`. Preserve the 664 user-added
uncommitted PLAN lines and `.opencode/`; stage only this phase's own changes.

Next: refresh runtime attribution at `ddd5263` or the documentation closure
head before another optimisation. Historical checkpoints put ISPY topology
shared work (~105.472 s), corpus (~16.588 s), ISPY2 (~11.139 s), and four backend
elaborations (~8.997 s) above these small compiler calls; those are old profile
samples, not current isolated timings. Inspect `scripts/quick_profile.py`,
`tests/test_ispy_topologies.py`, `tests/test_ispy2_network.py`,
`tests/test_sim_t425.py` and `tests/test_native_memory.py`. Separate native/setup,
simulator/client lifetime, shared-worker wait and Python/comparison overhead;
preserve topology maps/boot/deadlines, full corpus and two successful plus two
rejected backend outcomes. Do not cache test outcomes. Retain shared helper
fingerprints, package closure, eight-minute quick limit, serial runtime paths
and TVS provenance. Native-cache and further direct-Verilator migrations are
not implemented. This documentation/evidence phase uses strict MkDocs/diff
checks and the focused native probes; no full hardware suite is needed.

Attribution gotcha: `scripts/quick_profile.py` observes subprocess.run, not
Popen lifetimes. Topology methods can include shared-worker completion; do not
sum their intervals as independent topology cost. Observe process lifetimes
and shared waits explicitly, preserving current scheduling and all three public
test methods. Keep analysis instrumentation outside production code until a
specific improvement is justified.

## Test harness improvement phase 12: refreshed runtime attribution (done)

At `e549ad2`, the original topology module, ISPY2 discovery, all 53 corpus cases
and four backend elaborations pass: seven tests, no skips, 142.792 s focused
observer wall time. Suite times are 107.242 / 10.797 / 15.473 / 9.257 s respectively.
The topology module retains its five original workers and three public methods;
ring3 is the critical worker (104.261 s), with sampled simulator CPU lower
bounds of 97.11 s user / 6.88 s system. The first public method includes shared
worker draining. These are overlapping local observer intervals, not a hosted
benchmark or independent per-method costs.

Across 53 corpus cases, inclusive model lookup takes 9.611 s, including 106
`verilator -V` calls totalling 4.560 s. Assembler subprocesses take 1.108 s,
golden subprocesses 1.994 s, native simulator subprocesses 0.286 s, and trace
comparison 0.008 s. No compiler invocation occurs in those corpus child reports.
Do not sum nested intervals or treat the remaining lookup time as measured
hashing alone. Process sampling is every 250 ms; final CPU intervals can be
missing. Bootstrap and observer overhead qualify comparisons with older runs.

Self-contained evidence: `docs/investigations/test-harness-runtime-attribution.json`;
prose: `docs/investigations/test-harness-performance.md`. Evidence retains suite,
method, process, corpus and trace identities, observer source and tracked input
hashes; raw ignored outputs are not publication dependencies. No production
code or shared helper changes have been made. The matched isolated ring3
compiler-flag experiment and its adoption decision are recorded below.


Compiler probe complete: original isolated ring3 assertions pass in both run
orders. Existing/O3 times: 98.638/105.138 s, then 96.067/95.778 s; two-sample
medians 97.353/100.458 s. Combined `-CFLAGS '-O3 -std=c++17'` plus
`-MAKEFLAGS OPT_FAST=-O3` provides no repeatable benefit and is not adopted.
Actual 32 compile commands end with effective `-O3`; manifests differ only in
arguments, and binaries have distinct validated hashes. Cold candidate build
22.328 s is separate from corrected warm lookups. Initial runtime comparison
is excluded because inherited class setup selected baseline; corrected probes
override setup/teardown and run immutable paths directly. All four valid runs
retain full map, boot/trace-presence and client/server status checks. Matching
maps do not establish cross-run instruction-trace identity. No hosted result or
full-suite speedup is claimed. This phase changes documentation/evidence only;
strict MkDocs and diff checks apply, alongside the focused factual probes.


Next: investigate corpus lookup cost in `scripts/verilator_cache.py::toolchain`,
`describe` and `build_model`, with callers in `scripts/run_sim.py::build` and
`tests/test_sim_t425.py::TestT425Golden`. The two identity queries per hit are
before and after the per-key lock; do not remove the input-change check or
memoise by pathname/version/previous dependencies alone. Attribute the remaining
4.796 s of lookup work before designing an immutable toolchain boundary. Any
proposal must preserve PATH/environment changes, tool replacement, runtime-file
changes, lock-wait mutation, typed cache-only misses and executable hashes.
Changing the shared helper changes repository-scope keys; account for cold
rebuild/hosted closure cost before adopting it. No query cache is implemented.

An alternative smaller change is extracting the existing assembler file/listing
operation in `tools/tpasm.py` into an importable API, keeping the CLI as a caller
and using it from the corpus. Its measured ceiling is only 1.108 s across 53
cases; preserve `.bin`/`.lst` bytes, ordering, diagnostics, failures and every
corpus option. Do not claim that this removes the 9.611 s lookup cost. Preserve
all five topology maps/boot/deadlines, original serial direct selections, all
53 corpus cases, both backend successes/rejections, package closure, TVS
provenance and the eight-minute quick limit. No outcome caching or simulator
clock/trace changes are part of this phase.


Validation: strict MkDocs build and `git diff --check` pass. Embedded observer
source parses and all published test, sample and effective-flag assertions pass.

## Test harness improvement phase 13: progression and corpus assembly (done)

Requested progression is published in `docs/investigations/test-harness-progression.md`
with separate complete warm checkpoints, matched focused results, hosted
selected-runner/job scopes and package setup. It links saved tracked evidence;
counts, concurrency, cache conditions and cross-head phase-9 qualification
remain explicit. MkDocs navigation and performance-report links expose it.

Continued lookup attribution at `7269518`: original 53-case corpus passes in
16.574 s with timing observers; lookup 10.060 s, toolchain 7.142 s including
106 Verilator version queries at 4.732 s, digest calls 1.937 s. Nested intervals
overlap. Do not memoise identities across calls or remove either description
around the cache lock. Tiny helper optimisations would also rotate model keys.
The shared helper files remain byte-identical; query optimisation is deferred.

Implemented the smaller alternative in `tools/tpasm.py::assemble_file` and
`tests/test_sim_t425.py`: CLI and corpus share the original file/listing
operation, eliminating 53 assembler interpreter launches. All other corpus
options, order, golden/native runs and assertions stay unchanged. Three tests
in `tests/test_tpasm_golden.py` cover CLI/API bytes/messages, optional listing,
address ordering including tied labels, and malformed/missing-input failures.
All fifteen assembler/golden unit methods pass locally. Original assembler
algorithms/file operations and remaining corpus methods have matching ASTs.

Root matched full corpus runs in original/API/API/original order pass all
53 cases each, with identical runtime argv, assembly messages and 265 captured
binary/listing/trace/memory hashes per pass. Median assembly 1.161638 to
0.020394 s; corpus 16.285750 to 15.324183 s. Both run alongside synthesis, so
these are focused samples, not isolated full-suite or hosted speedups.
Evidence: `docs/investigations/test-harness-assembler-profile.json`; observer
and original comparison source is embedded, independent of ignored logs.

Required gates pass: 338 smoke tests (2.184 s unittest), all 887 regression
tests without skips (325.960 s unittest; 333.787 s including lint), and all
eighteen synthesis profiles (850.278 s). Synthesis completes before normal
smoke/regression. Input/source hashes stay unchanged, shared helper hashes
still match phase12, and strict MkDocs/diff checks pass. Current 887-test gate
is shown separately from historical warm profiles; do not hide its longer time
or attribute it to one change without matched evidence. Preserve user664 PLAN
lines and `.opencode/`; stage only the phase changes before commit.

Next validation after the reviewed implementation is pushed: dispatch normal
`ci.yml` quick on this branch with `comparison_base` fixed to phase base
`7269518` (resolve its full SHA). Preview selects `tests.test_sim_t425` and
`tests.test_tpasm_golden` plus all 53 trace programs. Existing selection includes
both the corpus module and explicit trace programs; preserve that saved scope.
This is hosted correctness/reuse validation, not a matched performance claim
against earlier different selections. Verify required quick completion and any
cold deferral before publishing a hosted result. No shared-helper key rotation
is expected. Keep the eight-minute fast tier and existing package closure.

Further optimisation needs an explicit measured adoption case. Within a fresh
`describe`, duplicate directory enumeration or byte reads could be reduced
without cross-call memoisation, but the measured path costs are small and a
helper edit invalidates repository-scope keys. A future proposal must balance
that cold cost, keep pre/post-lock and post-build mutation checks, and test
PATH/environment/runtime/header changes. ISPY remains the larger runtime
cost; preserve timers, all maps, boot, trace and deadline assertions. Native
cache, combined-O3 and general parallel test workers remain deferred.


## Test harness improvement phase 14: hosted closure and review preparation (done)

Normal quick `38963848719` at implementation `ed76cc1`, phase base full SHA
`72695189070d355f9c3e7f1002cad5b320370796`, passes 17 selected tests across two
modules plus 53 explicit trace programs in 35.177 s; warm job 82 s, required
quick PASS, cold skipped, no misses/skips/deferral. Saved selection and result
head/base/workload digest match. Package cache hits the exact key, verifies
32 matching archive hashes, downloads 0 B, setup 14.093 s; indexes fetch12.4 MB.
Evidence: `docs/investigations/test-harness-final-validation.json`.

Historical raw data matches published 852-test 269.518875 s and retains all
method IDs/timings. Current887 retains all852 in identical relative order;
35 additions are MOVE cache12, quickselection7, setup13, assembler3. Matched
current852 passes273.584105 s, then current887 passes250.985775 s, both no
skips, same source/observer/Docker/cache-only policy and no concurrent validation.
Filtering preserves TestCase objects, suite wrappers and the shared ISPY
coordinator for all three methods/five workers. All production managed cache
requests use entries present at start; intentional compiler witnesses remain.

Added35 serial test intervals total1.054175 s. Shared-worker test_line wait is
125.053727 s in the matched run vs102.247176 s in full; all35 added methods
occur after ISPY. Historical wait105.472082 s; its +19.581645 s matched change
is offset by MOVE/throughput/FPconvert setup reductions3.519/3.463/2.576 s,
pacing−2.549 s and corpus−1.287 s. Keep test, fixture and nested timings separate.
Earlier325.960 s unprofiled gate remains recorded; no per-test data exists to
assign its56.441 s difference retrospectively. The matched profiles do not
reproduce it or establish a timing distribution. No production change was made.

Independent branch review finds no blocking issue. P3 follow-up, reproduced
with real warm hash/manifest validation and mocked identity only: explicit
relative cache_dir in `scripts/verilator_cache.py::build_model` and
`scripts/control_build_cache.py::build_mode` returns paths that fail from private
runtime CWD. Absolute production defaults pass. Resolve or reject relative paths
in a separate change; test cold/warm use with root/caller/runtime CWD distinct.
Do not silently weaken cache identity. Helper changes rotate fingerprints;
account for cold rebuilds and run smoke/full/synthesis gates for that future fix.
The current finalization is documentation/evidence only and uses strict MkDocs,
whitespace and focused factual probes. User664 PLAN lines/.opencode stay intact.

Review handoff: [draft PR #1](https://github.com/philpem/veriputer/pull/1) is
open from `work/test-harness-improvements` to `main`. It links closure commit
`9d19e20`, progression/evidence and the passing phase-specific hosted run.
Automatic PR CI is running; inspect the required quick check on the current
PR head before review/merge. No merge is performed by this phase. No further
micro-optimisation is required to review this branch. Native caching, combined O3 and general parallel workers remain
deferred; P3 custom-relative-path handling is the concrete follow-up above.


## Test harness improvement phase 15: review fixes and CI runtime updates (done)

CI workflow run #26 (`38966424330`) passed at reviewed head `4297195`,
including cold continuation and required quick. The PR merge revision
`114ea552449cca5bb08f55f923b1bab986041ba2` passed 374 tests across 78 selection
entries and 53 trace programs in 1487.768 s, with no failures/errors/skips.
This closes the old head's pending check; it does not validate these new edits.

The review fixes resolve relative paths in `scripts/verilator_cache.py` and
`scripts/control_build_cache.py`, and replace invalid file/symlink cache entries
without following outside targets. Three new bounded regression methods cover
cold/warm private-runtime launches, cache-only preservation, all damaged shapes
and staging cleanup. `scripts/batch_args.py` and `tb/batch_args.h` align quoting
and logical-record framing for all five arithmetic batch writers. Existing MUL
and DIV compatibility checks exercise tabs/newlines/CR/quotes/backslashes/Unicode
through standalone and batch execution, and reject malformed later records.
The shared helper/header select all five native consumer suites in quick CI.

CI #26 also reported deprecated Node20 GitHub Actions. All 35 action references
now pin verified Node24 releases; existing job permissions, cache inputs,
artifact paths/names, selected workloads and routing remain intact. Upstream
metadata confirms every supplied input is supported; actionlint passes.

Docker synthesis passes all 18 profiles in 812.180 s with unchanged inputs.
The real Verilator relative-cache witness passes cold/warm builds and private
runtime launches in 4.838 s. Smoke passes all 341 tests (2.243 s unittest).
The full regression passes all 891 tests without skips (1731.335 s unittest,
1740.980 s including lint); executable source hashes are unchanged. These are
cold-rebuild correctness gates, not a matched performance comparison. The
self-contained witness/pins/gate evidence is
`docs/investigations/test-harness-review-fixes.json`.

Strict MkDocs and diff checks pass; local implementation and gates are complete.
Implementation `ce783a5` passes hosted CI #27 (`38995228286`): all 378 selected
tests across 78 selection entries and 53 programs, no failures/errors/skips,
2285.896 s selected time, completed cold continuation and required quick.
Warm/cold/result head/base/workload digests match. Node20, punycode and url.parse
warnings are gone; the completed warm log has no warning matches. One DEP0005
Buffer warning remains in the latest download-artifact ZIP extractor; phase 16
below addresses it without suppressing warnings. Keep the pre-existing 664 PLAN
lines and `.opencode/` outside these commits. Do not merge as part of this repair.


## Test harness improvement phase 16: artifact extractor deprecation (done)

The supported `skip-decompress: true` input in download-artifact v8.0.2 keeps
upstream artifact transport/digest verification but bypasses its deprecated
Buffer-using ZIP extractor. Both `.github/workflows/ci.yml` and
`.github/workflows/toolchain-cache.yml` download to private raw directories,
require exactly one raw file and extract with `python3 -m zipfile` into the
original destinations, then remove raw archives/directories after success.
Existing selection and package-identity checks remain.
This handles JSON/report artifacts only; executable caching is unchanged.

The real CI #27 selection ZIP has SHA256
`21eee3205546bfe6fbbf46d3be573ff95a6f8015f27a6d00c284f9a8441c2960`;
Python extraction matches all four original files byte for byte. Eight checks
run the exact two workflow snippets against valid, missing, extra and corrupt
archives; only valid archives pass. Actionlint and independent review pass.

All 18 synthesis profiles pass (784.309 s, same RTL/Makefile inputs), as do
341 smoke tests and all 891 regression tests without skips (263.000 s unittest,
272.513 s including lint). Executable source hashes are unchanged during gates;
actionlint, strict MkDocs and diff checks pass.

Implementation `3a4027d` passes normal PR CI #29 (`39020178953`): all 378 tests
across 78 selection entries and 53 programs warm in 159.957 s, no misses,
failures/errors/skips, cold skipped and required quick PASS. Selection/result
head/base/digest match; full logs have zero warning/deprecation matches.
Manual toolchain CI #28 (`39020176149`) passes both cold and restored jobs with
zero warning/deprecation matches. The actual raw download/extraction runs,
32 archive hashes match before/after, installed packages/tool binaries/toolchain
identities match, and the exact archive cache hits. Restored evidence contains
only `cold/cold.json` and `restored.json`; raw archives are cleaned up.

All three review findings and CI #26 deprecation warnings are addressed.
Evidence: `docs/investigations/test-harness-review-fixes.json`. Next: final PR #1
review and draft-to-ready transition; no further harness implementation is
required for these findings. Keep helper fingerprints stable and preserve
user664/.opencode. Native caching, combined O3 and general parallel workers
remain deferred pending measured adoption cases. Do not merge as part of this
repair; inspect the automatic check on the documentation closure head.


## Direct C012 parallel host adaptor (done)

`rtl/adapters/c012_parallel.v` reuses the C011 Mode 2 register front end and
connects directly to a processor byte lane, without either serial engine.
Host TX stays valid until core acknowledgement. RX acknowledgement waits
for host chip-select release so the next byte cannot overwrite an active
read; an internal offer gap supports continuous-valid boot peek replies.

`tests/test_c012_parallel.py` supplies eight regressions, with standalone
backpressure/stream/reset checks and real-core poke, peek and executable
count-load through host register polling. Build registration is in
`scripts/run_sim.py`; source inventories, Make lint/synthesis and the
FuseSoC `c012-parallel-lint` target include the adaptor. Integration wiring,
register map and sampled host timing are in `docs/hdl-user-guide.md`.

Legacy generated build dependencies contain absolute paths: the existing
Docker checkout path is `/workspace/transputer`. Reuse that path or regenerate
the affected build directories before interpreting compiler failures.

Validation passes: 341 smoke tests; full lint/regression with 899 tests in
1440.473 s (eight optional Occam tests skipped because D7205A is unavailable);
all 19 synthesis profiles; strict MkDocs; FuseSoC adaptor lint; diff checks.
The eight new adaptor tests pass, including real-core boot/poke/peek. An
independent final RTL/test/documentation review found no blocking issues.

Next: review the feature PR from `feature/c012-parallel-host-link`. Future
board work needs address decoding, reset/analyse/error controls and physical
timing qualification; asynchronous hosts need a separate clock-domain bus
bridge. The integration starting point is the wiring example in
`docs/hdl-user-guide.md`, using the link and service ports of `t425_hw`.


## CPU harness boot paths and observation cleanup (in progress)

Approved sequence (one PR per row), starting from origin/main `7a63e44`:

| PR | Status | Scope |
| --- | --- | --- |
| 1 | Done | Shared ROM boot and preload-consumer inventory |
| 2 | Done | Shared parallel-link boot, software setup and larger-image loader |
| 3 | Done | Instruction and arithmetic CPU harness migrations |
| 4 | Done | Scheduler, timer and debugger CPU harness migrations |
| 5 | Done | FP CPU harness migrations |
| 6 | Done | Network/ISPY boot and software initialisation |
| 7 | Done | Remove obsolete CPU preload and test-entry plumbing |
| 8 | Done | Separate functional retirement/descheduling from trace outputs |
| 9 | Done | Isolate observation instrumentation without duplicating commit logic |

Initiative memory: `kp-5bbb7b156fe24dd2be40ef80011f1845`.
Detailed scope, acceptance and tracked consumer inventory:
`docs/design/cpu-harness-cleanup.md`.

PR1 introduces `tools/cpu_boot.py`, `tb/sim_rom.v`, `tb/cpu_boot.v`,
`tb/tb_rom_boot.cpp`, `tb/cpu_trace.h` and `scripts/run_rom.py`.
The ROM uses production native request/ready ports, genuine BootFromROM entry
at byte `0x7ffffffe`, and a software startup at `0x7fff0000`. Startup uses
GAJW and stores to establish workspace and timer heads, then clears A/B/C.
The complete startup/body trace is compared against the same image executed
from golden reset. The oracle's zeroed power-on bank matches `core_regs`;
its convenience constructor timer defaults are not an implicit CPU setup.
Source reading: `docs/architecture.md` boot section; T425 datasheet 3.5/3.6;
existing `tb/tb_rom_entry.sv` and `tb/tb_native_memory.sv`.

PR1 validation: 348 smoke tests PASS; full 915 tests PASS (694.155 s, eight
existing optional D7205A skips); all 19 synthesis profiles PASS; strict MkDocs,
tracked-source inventory checks, documented command and diff checks PASS.
Independent review found and corrected noncontiguous .org handling and typed
cold-cache routing. No production RTL changed. Preserve the pre-existing 664
local PLAN additions and `.opencode/`; they are outside the implementation PR.

Next after PR1 qualification: implement parallel link boot in the shared
`tb/cpu_boot.v` composition, reusing `link_boot`/`link_engine` and the existing
boot protocol in `tb/tb_boot.cpp`/`tools/boot.py`. Count-load has a one-byte
length; larger images need executed second-stage loading. Keep on-chip links
parallel. Setup must travel through the real incoming bootstrap route, since
the first control byte (including POKE) selects the boot link. Reserved-register
pokes bypass the RAM DMA observer, so mirrors need explicit observation.
Before PR3 migration, define/check entry A/B/C/Wptr, timer phase and initial
data; keep startup records rather than silently dropping mismatches. Do not
inject downstream timer heads through an arbitrary link or reset away state
under inspection. Retain module-level unit stimulus.


### PR2 shared parallel-link boot (done)

Branch `work/cpu-link-boot` is stacked on PR1 `work/cpu-rom-boot` (PR #3,
commit `0f3a95e`). Hosted quick and its cold continuation pass for PR1.

`tools/cpu_boot.py` now builds a real count-load primary and an executed
second stage. The primary captures C's incoming boot channel, uses temporary
workspace `0x80000fe0`, initialises timer heads through stores, and receives
stage two at `0x80000f00`. Stage two receives the payload at MemStart,
sets the requested workspace, clears A/B/C and jumps to the payload. It
reserves [F00,FC0) for code, [FC0,FE0) for context and [FE0,1000) for temporary
workspace; payload is bounded to 3728 bytes below F00. This is a bootstrap
reservation, not a change to hardware RAM size.

The shared composition `tb/cpu_boot.v` selects ROM or real link boot and
exposes all four native parallel lanes. `tb/tb_cpu_boot.cpp` replaces the
ROM-specific driver filename and handles both modes without CPU preload.
`cpu_link_boot` is the build alias; `link_boot` still names the standalone
receiver source inventory. `scripts/run_link.py` preserves full startup/body
traces and uses the original golden stream peer. Entry is the second visit to
MemStart, so partial streams cannot pass on the primary's first instruction.
ACK is sampled before the accepting clock edge; tests cover all incoming links,
idle gaps and byte-perfect 256/257/3728-byte payloads.

Confirmed timing gotcha: delayed boot can advance virtual timer quanta while
input waits. A payload LDTIMER observes that elapsed time (delay11 gives low
clock3 versus0 for a small probe). The existing golden peer pumps transfers
atomically, so arbitrary-delivery timer reads need a time-aware oracle before
PR4 migration. Do not reset clocks or discard mismatches to force equality.
A dedicated regression asserts preserved elapsed time without claiming the
atomic peer models it. Startup scratch/loader bytes also remain in RAM;
software must establish test data explicitly.

PR2 qualified: `make smoke` passes 352 tests; `make test` passes 927 tests
(8 optional D7205A toolchain skips); all 19 `make synth-check` profiles pass.
The 72 focused boot/cache/source checks, documented link command, strict MkDocs
build and diff checks pass. Executable gate inputs remained unchanged.

Next: migrate ordinary instruction
and arithmetic CPU harnesses through the raw-image link API, preserving existing
code addresses and assertions. The 53 assembly corpus payloads are at most958
bytes, within loader bounds. Sources using old relative label conventions should
retain assembled bytes; new source API uses signed MemStart origins consistently.
Timer/Analyse/event-sensitive corpus entries require their later scoped migration,
not silent bootstrap/timer-phase adjustment. Independent module tests stay direct.

### CPU harness cleanup PR3: ordinary instructions and arithmetic — done

Scope: migrate the explicit 17-file ordinary `tests/asm/` selection in
`tests/test_sim_t425.py` and eight arithmetic CPU suites
(`test_bitcnt_core`, `test_norm_core`, `test_div_core_algorithms`,
`test_mul_core`, `test_crc_core`, `test_instruction_timing`, `test_shift_core`,
`test_longshift_algorithms`): 29 CPU configurations; standalone units stay direct.
Keep raw payload bytes and MemStart addresses. `run_sim.py
--cpu-boot link` preserves device/T800/datapath configuration, full startup
traces and final memory assertions; unsupported pin/FP/loopback options fail
explicitly. Quick preflight must warm the selected boot route and T800 variant.

Also migrate 16 ordinary BaseCoreRtl edge classes (explicit opt-in including
T425 compatibility operations, fetch coherence and RTL TVS2 register tails),
ordinary CALL/RET/LEND and branch/prefetch control-bundle cases, throughput,
current-word coherence and the unsigned device-ID CPU test. The ordinary
MOVE word matrix also migrates: 28 cases across both timer profiles, retaining
full traces, accepted-decode latency, physical word strobes and word-path
eligibility/suppression assertions. Its wake/preemption/reset drivers remain PR4. Preserve the mixed
control suites' timer/Analyse/reset/engine subcases for PR4. General
`tb_t425.cpp --link-stream` uses real parallel Link0 with the loader disabled;
fixed executable bundles keep their existing model/probes.

`tb_cpu_boot.cpp` reports `test_cycles` over first through last payload
retirement, inclusively. Preserve throughput's two-window delta assertions;
do not compare full boot duration as instruction throughput. Full startup
streams remain on disk; explicit checked body views retain original assertions.

Arithmetic scoreboards retain independent accepted-decode latency, pending
state, retirement, error/halt and cancellation assertions. Common parallel
transport reads generated `.boot` sidecars and verifies entry state before
measurement. Count external ticks through startup and retain reset history.

PR3 qualified: `make smoke` passes 356 tests; `make test` passes 938 tests
(8 optional D7205A toolchain skips); all 19 `make synth-check` profiles pass.
Strict MkDocs, the documented relative-workdir command, diff checks and retained
artifact checks pass. The first full run found two test-infrastructure issues:
`cycles=` also matched new `test_cycles=`, and the throughput build-failure mock
still targeted its old subprocess build path. Focused checks and the complete
rerun pass after correcting those two Python tests; hardware inputs are unchanged.
Full logs are ignored outputs under `sim/build/cpu-cleanup/pr3-*`.

Next is PR4, scheduler/timer/event/debug/Analyse migration:

- Replace ordinary setup in the six `tb/tb_scheduler_*.cpp` drivers with executed
  stores, queue-pointer controls, GAJW/RUNP and genuine Event IN preparation.
  Preserve literal timing, alias, saved-context and write-order assertions.
  Distinguish deliberate internal fault injection from ordinary setup.
- Migrate `tb/tb_timer.cpp` and `tb/tb_debug_timers.cpp` with continuous external
  tick accounting. Derive timeslice windows from the offered tick calendar and
  public instruction/context events, without resetting clocks or copying
  observed timer values into an oracle.
- Migrate `tb/tb_event_move.cpp`, `tb/tb_engine_wake_pc.cpp` and
  `tb/tb_analyse_bootstrap.cpp`. Use Link3 where Link0 is under test. Preserve
  raw warm-reset boot for Analyse snapshots, retained heads and pending DMA.
- Use shared simulation ROM for `tb/tb_rom_entry.sv`; remove runtime ROM mutation.
  `tb_memory_startup_hold`, `tb_native_memory`, `tb_native_store_order`,
  `tb_start_reset` and `tb_start_buffer` already use genuine boot with preload off.
- Replace initial hierarchical memory/register setup in `tb/tb_timer_resume.sv`
  and `tb/tb_scheduler_resume.sv` with software ROM setup. Keep exact checkpoint,
  restore, reset and lost-write assertions; prepare timers/Event waiters normally.
- Migrate scheduler/timer corpora and remaining timer/ALT/register-byte edge
  classes. `sched_ldpri.asm` needs explicit termination: real boot leaves a
  nonzero primary tail. Default-delivery timer probes match; delayed delivery
  still requires an explicit time-aware oracle. Do not filter trace mismatches.
- Review sensitive asm cases individually. TESTPRANAL's live-pin OR in current
  RTL is not established by the latched-reset reading in `t414b.occ` 1921–1931;
  do not change the golden model simply to make delayed pin assertion match.

FP and network setup, global loader removal and observation cleanup remain
phases 5–9. Keep on-chip transport parallel throughout.


### CPU harness cleanup PR4: scheduler, timer and service controls — done

Branch `work/cpu-control-harnesses` follows qualified PR3. This section records
current PR4 work; the preceding PR3 next-step list is the phase's opening scope.
Complete cumulative qualification and commit are pending. Preserve the unrelated
664-line local PLAN additions and `.opencode/`; they remain outside these PRs.

Implemented working-tree scope:

- All six C++ scheduler fixtures use `tb/scheduler_image.h` and
  `tb/scheduler_boot.h` for real count-load/second-stage boot and executed
  workspace, ABC, status, queue and saved-bank preparation. High-priority entry
  uses RUNP; reserved workspace `0x80000060` uses RUNP/GAJW. Original literal
  context, alias, ordered-write, prefix and accepted-decode timing checks remain.
  `tests/test_scheduler_boot_image.py` compares C++ and canonical Python streams
  at boundary lengths, independently of a Verilated processor model.
- Real high Event IN preparation replaces ordinary event-arm/waiting/priority
  injections in scheduler and event fixtures. `tb/tb_debug_break.cpp` uses native
  external RAM responses for waits, including aligned word indexing of byte-DMA
  writes. Exact bank reads/writes, request stability and internal latency checks
  remain. Intentional internal reset collisions and unreachable stall probes in
  `tb/tb_scheduler_safety.cpp` remain explicitly labelled module fault stimuli.
- Genuine link boot makes a mid-execution reset return to StStart110 instead of
  legacy injected-entry StFetch0. Updated checks retain controller cancellation,
  suppressed writes and bootstrap ownership; no architectural RTL change follows
  from that test-entry difference.
- Timer harnesses count the offered external pulse calendar through startup.
  Slice bounds use public worker jumps/context saves and offered pulse counts;
  observed timer registers are checked separately. Do not copy an observed clock
  into the expected slice duration or reset elapsed time at payload entry.
- `tb/tb_analyse_bootstrap.cpp` initially boots Link3 with software-established
  stale heads. Its later raw warm count-load preserves Analyse A/B, retained
  heads and pending DMA before software touches them. TESTPRANAL's unresolved
  live-pin interpretation is not resolved by changing golden semantics.
- `scripts/run_sim.py --cpu-boot link` supports qualified service controls and
  debugger entry80; loader-exit qualification prevents primary/body address
  aliases consuming the body budget. Cold Analyse holds the pin through reset
  and uses a straight-line count-load with explicit raw-body relocation consent
  (`--relocatable-payload`). START sends and checks a second real stream after
  the START commit; retain inherited handoff registers and RAM, require complete
  transfers and final halt, and reject a truncated warm stream.
- Reviewed corpus selection adds five scheduler, nine timer and nine control
  assembly cases. `sched_ldpri.asm` terminates explicitly; `sec_testreg.asm`
  boots Link3 to leave tested Link0 channel registers untouched. Timer/ALT and
  register-byte edge classes opt in individually. `sec_t800_move2d` also opts in
  through the extension selection. The channel corpus and
  `four_link_concurrent` remain separate work.
- `tb/tb_t425_move_wake.cpp` and `tb/tb_t425_move_reset.cpp` now use genuine
  parallel boot and software source/bank setup. Existing partial-copy bounds,
  saved cursors, high-before-low ordering and reset-strobe checks remain.
  Incoming ACK is sampled before its accepting edge, and wake ticks include
  bootstrap. Focused three-method/11-case execution and 12 MOVE cache tests pass;
  cumulative phase gates remain pending.
- The dedicated MOVE2D word probe executes high-priority RUNP and a complete
  4 KiB fixture-copy MOVE from immutable ROM. This preserves literal guard-byte,
  physical write, exact timing and reset-restart checks without bootstrap scratch
  changing fixture memory. Each reset epoch retains its complete startup trace.
- Event pin cases retain body-relative pulse offsets 100/400 and complete startup
  trace comparison. Virtual-timer CALL/RET/LEND/CJ uses genuine ROM boot plus an
  independent global-retirement/64 oracle, including the original baseline and
  50-LDC prefix rollover; no clock is seeded. Transport fairness uses software
  setup, retaining explicitly labelled port/service-due arbitration fault stimuli.
- `tb/tb_rom_entry.sv` uses shared immutable ROM and executed writable setup.
  `tb/cpu_setup_rom.vh` also emits software ROM setup for
  `tb/tb_timer_resume.sv` and `tb/tb_scheduler_resume.sv`, preparing real timer
  alarms/Event waiters and retaining continuation, reset and Analyse checks.
  SV timer-walk fixtures deliberately withhold external ticks until their third
  unsuccessful comparison while the CPU clock runs normally, then offer ticks
  or EventReq to trigger genuine preemption. This replaces direct alarm injection;
  it does not preserve the old fixture's continuous-tick stimulus before that
  checkpoint or reset/assign hardware timer phase.

Qualification:

- `make smoke`: 363 tests passed. Final `make test`: 956 tests passed with eight
  optional D7205A toolchain skips in 460.573 seconds. The first cold run passed
  the same 956 tests in 1536.681 seconds. The final repeat includes the last
  quick-selection correction for `tests/control_boot_setup.py` and both of its
  consumers. No RTL or harness changed in that last selector refinement.
- `make synth-check`: all 19 profiles passed. Production RTL is unchanged;
  this phase claims no production resource savings. Strict MkDocs and diff
  checks pass, and all new helper references are tracked.
- Focused checks include the 1764 scheduler matrix/alias cases, exact scheduler
  timing/safety and MOVE restore checks, 29 interrupted timer-resume variants,
  debugger banks/native delays, real Event pins, two complete START bootstraps
  and truncated warm-stream rejection. The MOVE2D word suite retains all seven
  methods and 939 executions across four configurations. Virtual timer probes
  retain all six full-trace programs and independent 64-quantum rollover checks.
- Ignored logs: `sim/build/cpu-cleanup/pr4-{smoke,test,synth,docs}.log`, with the
  first full run retained as `pr4-test-initial.log`. The 493-file source/program
  freeze is `pr4-inputs.json`. Complete per-case images and traces remain under
  the documented `sim/build/` artifact roots.

Next steps:

1. Open the qualified phase PR from `work/cpu-control-harnesses`, based on
   `work/cpu-instruction-harnesses`; do not merge the stack without user direction.
2. Start PR5 on a new branch from this phase commit. Use the detailed FP task
   breakdown below. Preserve global completion ownership, asynchronous drains,
   retained architectural FP state and the separate integer/FP trace contracts.
3. Keep the live-pin TESTPRANAL interpretation explicitly unresolved; the cold
   reset-latched test is qualified, not a change to golden semantics. Keep the
   named fault fixtures separate from ordinary architectural setup.

Later phases remain PR5 FP CPU integration, PR6 network/ISPY boot routing,
PR7 obsolete loader/entry removal, PR8 functional retirement separation and
PR9 simulation observation isolation. Keep internal FPGA transport parallel.

PR5 preparation (read-only inventory; implementation has not started):

- Shared FP boot/observation support must retain `tb/tb_t425.cpp`'s existing
  asynchronous issue queue, completion drain and cancellation semantics. Add FP
  support to its real-link route rather than replacing it with the integer-only
  `cpu_boot` observer. Keep global CPU/FP commit indices across startup; limits
  still count payload commits. FP-only capture must drain the final completion
  without an extra CPU retirement even when no CPU trace file is requested.
- Migrate `test_fpu_stack_rtl`, `test_fp_numeric_rtl`, the RTL predicate class,
  `test_fp_sequences_rtl`, `test_fp_preemption_rtl` and `test_t805_fpu_rtl` using
  a shared booted golden machine with FP enabled. Preserve disabled-op failures
  with FP disabled, existing unknown-power-on-bank qualification and raw traces.
  Do not clear the FP bank merely to simplify startup comparisons.
- The four dedicated SV integrations (`tb_fp_overlap.sv`, `tb_fp_lifecycle.sv`,
  `tb_fp_interrupt.sv`, `tb_fpu_memory.sv`) need real boot and software data
  setup. Preserve ownership, exact relative divide timing, native transfer
  order/byte lanes, blocked successors and reset cancellation. Their padded
  4/8 KiB images must not be sent blindly to the 3728-byte link payload builder;
  actual code is small, but sparse data and required zeroes need explicit setup.
  Link boot avoids counting ROM transactions among native-memory FP assertions.
- `test_fp_activation_rtl`'s generated peer currently overlays the boot link;
  choose separate boot/runtime lanes while retaining Event/peer timing checks.
  `TestAsyncFpObservationRtl` must preserve cap-drain and START cancellation.
  Its retained START flag at RAM #700 must survive a genuine second bootstrap;
  reloading a padded image over that flag would restart indefinitely.
- Pure golden/schema/observer protocol tests and standalone FP arithmetic,
  conversion and special-function module tests remain unit coverage. Extend
  build/CLI contract tests for the new FP boot route. Network TVS transports
  remain PR6 work, with existing FP flags and replay identity preserved.


### CPU harness cleanup PR5: FP CPU integration — done

Phase branch: `work/cpu-fp-harnesses`, based on qualified PR4 commit `81eb6c7`
([PR #6](https://github.com/philpem/veriputer/pull/6)). Preserve the production
FPU implementation and version 1 observation schema; this phase changes CPU
entry, test setup and observation accounting.

Implementation tasks:

1. Extend the general `tb/tb_t425.cpp` real-link path to preserve its existing
   FP issue queue, asynchronous completion drain and START cancellation. Keep
   global commit indices across startup while instruction caps count payload
   commits. Support explicit boot-lane selection so runtime peers can use Link0.
   A booted golden-machine helper in `scripts/run_link.py` must retain complete
   integer/FP traces and support genuine warm handoff without clearing FP state.
2. Migrate the shared stack/numeric/predicate/sequence/preemption suites and
   `test_t805_fpu_rtl.py`, retaining ready-state qualification, literal results,
   disabled-op fatal behavior and CPU-trace-absent FP output. Add focused boot
   harness contracts; do not route FP tests through the integer-only observer.
3. Migrate the four dedicated SV fixtures (`tb_fp_overlap.sv`,
   `tb_fp_lifecycle.sv`, `tb_fp_interrupt.sv`, `tb_fpu_memory.sv`) and their
   Python consumers. Prepare sparse data through software, retain body PCs and
   all transfer, timing, exception, ownership and reset assertions. Use real
   link boot to keep native-memory FP transaction counts independent of ROM
   traffic. Do not send padded 4/8 KiB images through the bounded payload API.
4. Migrate `test_fp_activation_rtl.py` and `TestAsyncFpObservationRtl` in
   `test_fpu_observation.py`. Keep the runtime peer distinct from the boot lane;
   preserve full pin/CPU/FP artifacts, cap-drain and cancellation semantics.
   The RAM #700 START flag must survive the actual second bootstrap.
5. Review complete assertion/consumer coverage and quick selection. Freeze all
   native/HDL inputs before managed builds, whose conservative dependency scope
   includes the whole `tb/` tree. Run focused checks and the required full gates,
   update docs and initiative memory, then commit and open one phase PR based
   on `work/cpu-control-harnesses`.

The existing unit observer stubs and standalone arithmetic/conversion/special
FPU module tests remain independent unit coverage. FP-bank constructor values
are model conventions, not reset guarantees: software initialisation establishes
the comparison boundary, while complete raw startup streams remain available.
Do not change `tools/golden.py` semantics or reset timer/FP state to align tests.


PR5 implementation and cumulative qualification are complete:

- All six shared/simple FP families, activation and asynchronous observation
  checks pass in a combined 86-test focused run (4.563 seconds final warm run).
  Four dedicated SV suites pass eight methods / 11 scenarios in 49.823 seconds.
  Their canonical startup traces match the booted golden machine; DMA mirrors
  verify every payload byte, and warm bootstrap must preserve the FP bank.
- START cancellation checks known retained [3.0, 1.0, 0.0] single operands and
  each zero-load transition before exact golden comparison resumes. The atomic
  numerical model has already completed the cancelled division and cannot be
  the pre-initialisation bank oracle. All six warm FP frames remain captured
  and checked for ownership, controls and indices; no model or RTL state is
  seeded to conceal this timing distinction.
- The general driver rejects missing/malformed new boot options and a payload
  cap reached on START before any extra warm-body retirement. FP capture and
  completion draining work on all four boot lanes without a CPU trace file.
  The original mandatory `--golden` public CLI contract remains; an injected FP
  mismatch fails even when integer traces agree.
- Root quick-selection checks cover shared FP aliases, SV image/transport
  helpers and parameter-enabled CPU consumers. The documented FP command passes
  with 37 CPU records and checked FP observations. No production RTL or golden
  instruction semantics have changed.

Qualification: 365 smoke tests pass; full regression passes 964 tests with eight
optional toolchain skips in 1482.214 seconds. All 19 synthesis profiles and strict
MkDocs/diff checks pass. The 497 frozen tracked source/program inputs remain
unchanged. Independent review found no blockers. Logs are generated under
`sim/build/cpu-cleanup/pr5-{smoke,test,synth,docs}.log`.

Next is PR6, on a new branch based on this phase: remove private timer-head
preloads from `tb_boot.cpp`, `tb_boot_serial.cpp`, `tb_c012_parallel_boot.cpp`,
`tb_tvs1.cpp` and the three ISPY drivers. Preserve the real reset edges currently
supplied by preload loops, original diagnostic bytes, count-load workspace and
boot election. Verify reserved-head and RAM retention through real warm reset.
Migrate `rtl/simulation/soc2.v`, `tb/tb_soc2.cpp`, its golden tools and runner to
host Link0 boot while retaining the existing Link1/Link2 parallel network and
raw downstream count-load. Replace `test_hard_alt_wakeup.py` loopback with a real
peer core; relocate its F10/F20 buffers outside loader F00..FFF and initialise
them in software. Preserve complete per-core traces, DMA-before-CPU mirrors,
exact topology maps and all existing cycle/handshake assertions. Freeze native
authors before cache-managed builds. Qualify original external TVS programs
without adding bootstrap bytes or changing program hashes. PR7 then removes
obsolete ports; PR8/PR9 separate functional retirement and observation. Root owns
staging; preserve user's 664 unstaged plan additions and `.opencode/` files.


### CPU harness cleanup PR6: network and diagnostic harnesses — done

Branch `work/cpu-network-harnesses`, based on qualified FP commit `3e0f461`
([PR #7](https://github.com/philpem/veriputer/pull/7)). Production core RTL and
golden instruction semantics are unchanged.

- Boot/serial/C012/TVS and the three ISPY drivers no longer preload timer heads
  or manufacture mirror contents. Genuine reset edges remain; original external
  programs and byte streams are unchanged. Real protocol POKE/reset/PEEK tests
  verify reserved heads and ordinary RAM retention.
- `rtl/simulation/soc2.v` and `tb/tb_soc2.cpp` use host Link0 bootstrap, retaining
  the Link1/Link2 parallel connection and exact raw 37-byte downstream bootstrap.
  Full per-core startup/body traces and DMA-before-CPU mirrors remain. Guarded
  entry #80 and custom workspace work; 16 negative subcases fail closed.
- Eight soft-channel corpus programs use shared link boot and software data
  preparation outside loader F00..FFF. Hard ALT and three hard-channel corpus
  cases use real peer CPUs, preserving literal wake, DISC/RESETCH and payload
  assertions. No active corpus program uses the legacy CPU preload route.
- `tb/four_link_pair.v` reuses two ROM-boot wrappers and connects every parallel
  lane directly. All eight original workers and all 16 readbacks remain.
  Receivers post before senders0..3; the peer gathers lane3 first, then0/1/2,
  and consumes readback-complete tokens between echoes. Tests require all eight
  requests before the first completion, full unfiltered CPU/write parity and
  exact 17-byte outbound / 16-byte return streams per lane. This causal ordering
  avoids timing-dependent scheduler queue writes without observation filtering.
- `tb/ispy_reserved_observer.h` reads actual write edges through const pointers.
  `tb/ispy_observation.vlt` publishes only required existing signals read-only;
  the runner derives `ISPY_NODES` from elaborated `NODES`. Missing built-node
  observations fail. Reset-edge tests distinguish retained POKE/MOVE writes from
  a cancelled decoded store. Pending logical writes cancel while mirrors retain
  actual memory. Request-level RAM DMA acceptance at reset remains PR9 work.

Qualification: 368 smoke tests, 977 full regression tests with eight optional
occam-toolchain skips (2479.528 seconds), all 19 synthesis profiles, strict
MkDocs/diff and tracked-reference checks pass. The 506 frozen tracked source and
program inputs are unchanged. Independent SoC and final network reviews found
no blockers. All five exact ISPY maps pass in the full regression with original
concurrency/deadlines. Earlier loaded five-way runs hit the existing deadline;
controlled original ring3 baseline/final runs both pass, at 17,454,484 versus
17,454,613 clocks and 118.035 versus 109.980 wall seconds. These measurements do
not establish a speedup. Both full original TVS1 replays pass byte-exact without
masks: T425A 54 cases / 3,179,360 packets (687.14 seconds), T805G 481 cases /
4,680,928 packets (1960.381 seconds). External inputs and build outputs remain
ignored. Generated logs/reports are under `sim/build/cpu-cleanup/pr6-*`.


Hosted quick-selection correction: nested `tests/channels/soc2_boot/` and
`soc2_exchange/` fixtures select their owning paired suites, including removed
paths; unclassified nested fixtures broaden the top-level corpus without being
executed standalone. The initial hosted failure came from treating core0's
paired bootstrap as an independent CPU image. Qualification of the unchanged
31-insertion/one-deletion selector/test patch: 49 focused tests, 368 smoke,
979 full tests with eight established optional D7205A skips (2041.236 seconds),
all 19 synthesis profiles, strict MkDocs/diff and all original ISPY maps pass.
The exact hosted selection against `3e0f461` also passes: 31 suites and 53
standalone top-level programs, 243 tests in 257.171 seconds. Logs are generated
under `sim/build/cpu-cleanup/pr6-quick-*` in the isolated qualification checkout.

PR7 next steps:

1. Remove loader ports and priority branches in `t425_top.v`, `t425_core.v`,
   `core_regs.v`, `mem_core.v`, `mem_bram.v`, hardware/simulation wrappers and
   all tied-off consumers. Remove public injected `boot_iptr_i` and
   `ENTRY_WPTR`, plus manifests/control-builder/FPGA-wrapper expectations.
   Preserve functional engine handoff, boot hold/Wptr/C, START/Analyse retained
   context and `memory_init_hold_i`. Keep ROM entry FFE/W=MemStart and raw count
   workspace `align4(MemStart+N)`. Polling context follows qualified decoded-ROM
   evidence in `docs/investigations/tvs2-qualification.md`, not an unqualified
   interpretation of Harriman's ROM-only workspace assignment.
2. `core_link_commands_dut.v` / `tb_core_link_commands.cpp` and
   `postnormsn_stall_dut.v` / `tb_postnormsn_stall.cpp` still use injected reset
   entry with INT_RAM_WORDS=0. Execute their unchanged straight-line bodies from
   genuine immutable ROM after software workspace/guard setup; neither needs
   PC70. Preserve the same delayed memif, complete startup artifacts, checked
   body boundary and all exact command/stall/literal-result assertions.
3. Replace `tb/tb_memory_geometry_top.sv` public loading with real POKE/PEEK,
   then count-load a trampoline to End-4. Retain depth1537, low/high non-alias,
   exact last-byte/external decode, execution and warm retention. Check the low
   sentinel before count-load overwrites MemStart. Standalone memory units
   should initialise through ordinary CPU/engine ports when loaders disappear.
4. Delete unused legacy branches in `BaseCoreRtl` and control-record `run_case`;
   require real CPU boot in general runners. Preserve observer-unit assertions:
   extract shared FP issue/JSON/START/drain policy if needed so eight authored-pin
   unit methods still exercise production behavior without fake CPU execution.
   Keep malformed/orphan/owner/order/cap/hold/timeout coverage and real RTL tests.
5. Freeze all native authors before managed builds; run focused and required
   gates, update docs/memory and commit one PR. PR8 then separates authoritative
   functional retirement; PR9 isolates observation and measures hardware results.
   Preserve user's 664 unstaged plan additions and `.opencode/` files.

### CPU harness cleanup PR7: remove preload and injected entry — done

Obsolete interfaces are removed; all required qualification gates pass.

- Remove CPU/RAM/reserved-bank loader ports, loader-priority branches,
  `ENTRY_WPTR`, public `boot_iptr_i`/`boot_en_i` and the core's separate
  link-lifecycle selector. `BootFromROM` selects genuine ROM or link boot.
  Preserve engine hold/Wptr/C, startup memory-configuration hold, warm memory,
  START and Analyse context capture. External link Reset retains live Wdesc
  until the existing snapshot/release sequence installs polling Wdesc.
- Bare-core command and POSTNORMSN fixtures now execute immutable ROM with
  software workspace setup; their delayed memif, poisoned replies, exact
  command sequences, request stability and literal/stall assertions remain.
  `tests/protocol_rom.py` retains complete startup/body images and traces.
- Odd-depth top geometry uses real POKE/PEEK and count-loads a trampoline to
  the final internal word. Standalone memory units initialise through ordinary
  CPU ports, retaining reset/collision/non-alias and all geometry checks.
- General CPU execution requires real parallel-link boot. Remove dead Python
  direct-entry branches and unused BOOT_LINK flags. `tb/fp_observer.h` shares
  the unchanged issue/completion/START/drain policy with an explicit pin-frame
  unit driver; the unit no longer supplies a fake CPU model.
- Generated ISPY routing tests have explicit simulation-only stimulus ports.
  Update manifests, control builders, FPGA extraction and public interface docs.

PR7 qualified: `make smoke` passes 370 tests; `make test` passes 982 tests
in 925.604 seconds (eight optional D7205A toolchain skips). All 19 synthesis
profiles, strict MkDocs and diff checks pass. Frozen executable inputs remained
unchanged during the final gate. All five original ISPY maps pass with their
original limits. Focused checks include 60 native cases, 25 reset/Analyse/ROM
cases, 42 runner/CLI checks and an actual 17-test MOVE/cache rebuild.
Independent lifecycle, memory, FP extraction and interface-consumer reviews
found no remaining blockers.

Diagnostic runs caught deleted numbered pins in cold/warm SoC/ISPY drivers,
the legacy default entry below MemStart, build-only routing through execution
validation, and the generated MOVE driver's missing private observer header.
Those are corrected: all CPU/host routes default to MemStart; ordinary CPU
build-only requests remain valid; MOVE bundles snapshot, copy and verify their
shared observer header before compilation and publication. Failed diagnostic
logs are retained separately from the passing final gate under
`sim/build/cpu-cleanup/pr7-*`. No assertions or time limits were relaxed.

Next steps: publish PR7 stacked on `work/cpu-network-harnesses`.
Phase eight must rename the existing registered
retirement storage and deferred scheduler-retirement control without adding a
pipeline, decoder or second retirement detector. Preserve prior-edge reads,
nonblocking assignment precedence and deferred metadata from the old process.
Phase nine then gates observation-only state, proves public execution equivalence
with observations disabled and measures identical production synthesis profiles.

Conditional inventory: `tb_stub` has one active synthetic native test and
plumbing mocks, now superseded by genuine CPU trace/memory tests; retire it in
PR9 while retaining comparator and runner contracts. Keep `mem_ext`: ISPY
external discovery, explicit backend-selection tests, memory reset and boundary
fixtures still depend on its zero-read/acknowledge behaviour. Replacing that
compatibility backend requires a separate native-endpoint migration.

### CPU harness cleanup PR8: functional retirement storage — done

Separate architectural retirement from public observation naming without
changing execution behavior. In rtl/t425/core/t425_core.v, the existing registered
valid/function/opcode storage becomes retire_valid_r, retire_fn_r and retire_op_r.
Public trace_valid_o/trace_fn_o/trace_op_o remain continuous wire aliases with the
same values and cycle timing. Rename desched_trace to retire_deschedules,
sched_trace_r to sched_retire_pending_r, and scheduler helper tasks to
sched_defer_retirement/sched_emit_retirement. Other public metadata and CPU write
observations retain their original storage and timing.

The rename preserves prior-edge NBA reads used by virtual timer quanta, Analyse
latching, accepted decode/store guards and fetch inhibition. Scheduler deferral
still suppresses valid while retaining the original opcode metadata; delayed
emission does not create a second retirement or lose the original Analyse point.
MOVE/MOVE2D resume suppression and FP issue/completion metadata remain unchanged.
A mechanical inverse check reconstructs the pre-change source after removing
only intentional aliases/declarations/comments; this supplements hardware gates
and does not replace them.

PR8 qualified: 79 focused control/branch/Analyse/FP/scheduler/resume/MOVE tests
pass in 617.469 seconds. `make smoke` passes 370 tests; `make test` passes
982 tests in 2070.575 seconds (eight optional toolchain skips). All 19 synthesis
profiles, strict MkDocs and diff checks pass. Native builds were fresh for the
renamed core; this full wall time is not a CPU performance comparison with the
warm phase-seven run. Executable source hashes remained frozen throughout.
Independent inverse reconstruction matches phase seven byte for byte, confirming
no additional flop, predicate, assignment-order or state-transition change.
All five original ISPY maps pass with their original limits. Phase-seven PR #9
hosted warm and cold checks also pass.

Next PR9 tasks: implement optional observation storage separately.
The reviewed candidate captures one authoritative descheduling-class bit beside
each of 79 existing opcode/function producer pairs, including reset class true
for fn0/op0 even while valid0. Do not gate or clear this functional bit with
observation valid. FP observation still consumes fn/op, so metadata removal must
respect CPU and FP observation configuration together. PR9 may retire tb_stub and
its redundant synthetic gate while preserving runner/FP/memory mismatch tests.
Retain mem_ext compatibility until its ISPY discovery and native-endpoint
consumers receive a separate migration. Record disabled-observation execution
parity and synthesis comparisons only after actually qualifying them.

### CPU harness cleanup PR9: optional observation and accepted DMA — done

Phase eight is committed as `1a9c167` on `work/cpu-retirement-events`.
Phase nine adds constant `ENABLE_OBSERVATION` (core/top simulation defaults
enabled). `t425_hw` fixes it to zero; `t425_memory_top` defaults it to zero and
forwards the parameter so integration fixtures can enable observation. Capture
one authoritative registered descheduling class beside each existing metadata producer; retain
registered retirement, scheduler pending state, functional write masks and all
FP execution/job/auxiliary-context ownership. Gate only CPU/write/FP observation
metadata and output fanout. Preserve zero reset/default producers and NBA order.

Add paired, independent ROM/parallel-link CPUs with observations enabled/off.
Use public memory/link/Event/timer/error/halt outputs and software literal
transcripts for scheduling and termination; assert disabled observations zero
and the enabled class invariant, including reset and valid-low cycles. Cover
MOVE, all CPU byte lanes, scheduler/timers, Reset retention, START FP cancellation,
Event FP context and raw link/ROM Analyse snapshots. Keep existing independent
semantic, latency and ownership oracles unchanged.

Replace ISPY request-level RAM mirror writes with selective read-only pre-edge
`!rst && bram.b_acc_wr` capture and post-edge application. Retain reserved-bank
reset writes and physical CPU/engine precedence; external stub acknowledgements
are not internal RAM writes. Add actual-port acceptance/collision/reset/lane
and genuine POKE/PEEK integration witnesses. Retire `tb_stub` and its synthetic
native demo after preserving runner and FP/memory mismatch contracts. Keep
`mem_ext` compatibility consumers.

Production `t425_hw` measurements use identical Yosys0.52 profiles and options:
integer generic cells 263615 to 255328, sequential bits 38969 to 38709;
T800/FPU cells 314481 to 304893, sequential bits 42416 to 42058. Inferred
memory geometry is unchanged. Baseline/provenance and separate simulation-top
on/off results are tracked under `docs/investigations/cpu-observation-*.json`;
these are generic resources, not FPGA LUT counts or timing measurements.

The new low-OUT/Event/FP boundary reproducer fails identically on phase-eight
RTL, including byte-identical public calendar and stderr. Preserve its source
and evidence in `docs/investigations/cpu-observation-event-boundary.md` for a
separate investigation. The qualified Event witness uses a software announcer
and preserves the literal restoration result; existing preemption timing
oracles remain unchanged.

PR9 qualified: `make smoke` passes 370 tests in 3.653 seconds; `make test`
passes 1000 tests in 2442.256 seconds (eight optional toolchain skips). All
19 synthesis profiles, strict MkDocs and diff checks pass. All five original
ISPY maps retain their original limits. The ten paired public executions pass
across three timer/FPU/ROM-latency profiles. Independent reviews reconstruct the
original producer ordering/class predicates and recount all measured resources;
all measured source and helper hashes match the published provenance.

The diagnostic full run exposed three attached-memory fixtures depending on
internal trace observations and two CLI dependency-error ordering assertions.
The attached wrapper now defaults observation off but allows those fixtures to
select one; no assertion or deadline changed. Validate the FPU/T800 dependency
before implicit CPU entry-route validation. The final full gate above includes
both corrections; preserve failed diagnostic logs separately from passing gates.

Next steps: publish PR9 stacked on `work/cpu-retirement-events`, monitor hosted
checks, and leave all nine PRs unmerged for user review. Further work on the
recorded low-OUT/Event/FP boundary or replacement of `mem_ext` is separate from
this completed cleanup. Keep `HANDOVER.md` and local proposal assets untracked.

Hosted phase-nine correction: the first cold selection included the removed
`tests.test_sim_stub` through generic changed-test routing. Its execution tests
and corpus passed, but importing that deleted module failed. Map its historical
path explicitly to the retained runner/arithmetic/FP observation contracts;
retain every replacement target. A regression and independent loader audit
verify all 49 selected targets (325 cases) load without missing imports.
The corrected full gate passes 1001 tests in 549.452 seconds with eight optional
toolchain skips; smoke passes 370 tests. All 19 synthesis profiles, strict
MkDocs and diff checks pass after the selector correction.

### CPU harness landing review: BootFromROM selection correction — done

The landing review found one production regression in `t425_top`: coupling
its engine and CPU hold to the live BootFromROM pin could stall ROM execution
when the pin fell. T425 datasheet section 3.5 explicitly permits that change
after the first ROM access, and permits the opposite change after link loading.
Keep one functional mode latch at the wrapper boundary, shared by the CPU and
engine; sample reset/START consistently and retain the selection during normal
execution. Extend `tb/tb_rom_entry.sv` to prove both permitted pin transitions
preserve exact PC/W/C observations and that subsequent reset/START resamples.
Demonstrate the regression against the previous RTL before accepting the fix.

This correction is a separate follow-up to the nine reviewed cleanup phases.
The phase-nine resource tables retain their exact measured source snapshot;
do not rewrite historical manifests to imply this later latch was measured.
Correct stale maintenance prose about ISPY DMA acceptance as part of the review.
The old RTL fails the extended public-pin fixture deterministically. The fixed
fixture passes all four timing/algorithm profiles (three focused tests in
31.496 seconds). Final gates: 370 smoke tests in 2.520 seconds, 1001 full tests
in 2425.511 seconds with eight optional toolchain skips, all 19 synthesis
profiles, strict MkDocs and diff checks. Independent review found no further
material blocker. The correction changes one functional mode bit and preserves
all original test assertions and deadlines.

PRs #3–#11 were reviewed and landed in dependency order using merge commits;
`main` at `3504a85` has exactly the reviewed phase-nine tree. Each merge's
prospective and actual tree matched its qualified PR head. Publish this
qualified correction against main and land it after hosted checks pass, then
monitor final main CI. The recorded low-OUT/Event/FP investigation and eventual
`mem_ext` replacement remain separate follow-ups. Keep HANDOVER.md and local
assets uncommitted; preserve the 664 pre-existing unstaged PLAN lines and
`.opencode/`.

### Parallel link re-arm ACK feedback repair — done (2026-10-19)

The adversarial HDL review found a combinational feedback path when START
stops an output producer while a parallel bootstrap peer acknowledges its
offer. `link_engine` suppressed the normal valid path, then derived the saved
offer from `!out_ack`; `link_boot` derived ACK from that valid. The resulting
valid/ACK inversion prevented simulation convergence and supplied no stable
hardware handshake.

Separate the ACK-independent `wire_offer` from `wire_capture` in
`rtl/t425/links/link_engine.v`. Valid keeps the old offer visible during the
stopping cycle. An ACK on the stopping edge retires the old producer directly;
only an unacknowledged offer enters the saved-byte register. Keep the existing
ACK isolation and retirement gap for bytes already saved across handover.

`tb/link_rearm_ack_dut.v`, `tb/tb_link_rearm_ack.cpp` and
`tests/test_link_rearm_ack.py` use only public stimulus and observations. A
real `link_boot` peer checks all four physical output ports with ACK already
high, ACK rising during re-arm before the next clock, and ACK delayed until
the next producer has queued its byte. Each requires exactly the control byte
2 and payload bytes A5/5A, exactly two correctly addressed receiver writes,
boot completion and no replay. A ten-second host timeout bounds a hung model.
Against `origin/main` before this repair, the first two cases abort with
Verilator's input-combinational-region convergence error; the delayed case
passes. All three pass with the repair. Architecture and verification docs
record the ownership rule and regression scope.

Final validation: independent review found no blocking concern; 370 smoke
checks passed, and `make test` passed 1,004 tests in 3,170.279 seconds with
12 host-tool skips. Four skipped Yosys-dependent checks passed separately in
the project container; the remaining eight require the optional D7205A occam
toolchain. All 19 `make synth-check` profiles passed with Yosys 0.52 in that
container. Strict MkDocs and staged diff checks passed. The baseline for the
before/after regression is `e9d8ff4`. The repair also removes the combinational
loop warnings from the multi-core lint profiles.

Next steps: review the PR for `fix/link-rearm-valid` against `main`, inspect
hosted checks and land it independently. Keep the adjacent-serial-token repair
on `fix/serial-adjacent-ack` in its own PR; both patches apply together cleanly.

### Synthesis-safe observation defaults — done (2026-10-23)

The production `t425_core` and `t425_top` now default
`ENABLE_OBSERVATION` to zero. This supersedes the enabled core/top defaults
recorded in the historical PR9 section above. `t425_hw` remains fixed off and
`t425_memory_top` retains its existing disabled default. Functional retirement,
store byte enables, timer advancement and FP job/context state are unchanged.

Trace-consuming fixtures, direct Verilator builds, simulation compositions and
TVS runners explicitly opt in. The simulation-only `cpu_boot` wrapper retains
its enabled default and forwards it explicitly. Cache build commands and TVS
parameter manifests record the choice; explicit off-mode requests to
`scripts/run_sim.py` remain supported. FuseSoC exposes the observation switch
for `t425_top`, with default zero, without forwarding it to `t425_hw`.

`tb/observation_pair.v` compares an explicit enabled processor against a
`t425_top` instance that omits the parameter. The disabled observations must
remain zero, the enabled processor must emit CPU/write records and FP records
in FP profiles, and literal link transcripts plus continuous public-interface
comparison verify matching execution. Host inputs and completion do not depend
on trace records. `make synth-check` covers the implicit disabled default and
explicit enabled integer/FP profiles.

Final local validation: 370 smoke tests; 1,007 full regression tests in
811.133 seconds with eight optional D7205A toolchain skips; all 19 synthesis
profiles; FuseSoC lint and hardware synthesis exports; strict MkDocs and diff
checks. The focused paired suite covers ten execution scenarios across three
profiles. Independent review found no blocker. TVS provenance expectations
include the explicit observation setting. One earlier concurrent regression
hit the existing 180-second ISPY ring3 host deadline; the unchanged focused
multi-link test and final complete regression both pass that deadline.

PR #15 landed as `8b43bf6` after hosted quick-warm, quick-cold and aggregate
quick passed. The prospective and actual merged tree matched the qualified
head `3634e0c`. RAM-inference repair and measured area optimisation remain
separate; this change makes no vendor LUT-saving claim for already-pruned
observation outputs.

### Portable internal RAM inference — done (2026-10-23)

Quartus II 13.0sp1 maps the default 4 KB `mem_core` to 89,927 combinational
functions and 32,835 registers, with no memory bits, on the frozen `3dd6c74`
production snapshot. The complete default hardware wrapper exceeds even
EP2C70 capacity. ISE 14.7 maps the same RAM to one RAMB36E1, so this vendor
failure does not establish the cause of a separately reported Vivado result.

Use four generic byte-wide `mem_tdp_byte` banks with unconditional synchronous
WRITE_FIRST results. Preserve public last-read holding outside the banks,
without changing latency, arbitration, retries, byte masks, reset retention
or zero initial contents. Keep all production source inventories complete.
Migrate read-only Verilator word inspectors to a simulation-only
`peek_word(index)` function without introducing hardware read ports. An initial
whole-array mirror was rejected after a matched block benchmark showed about
10x simulation overhead; on-demand inspection avoids that depth-scaled work.
A matched one-million-cycle block benchmark measures 1.01x baseline runtime
with the same checksum. Geometry/protocol/observer/reset tests and a real
serial boot with final-memory inspection pass. This change is independent of
the observation-default PR.

Standalone repaired Quartus synthesis and fitting use 113 LEs, 69 registers
and 32,768 memory bits. ISE uses 110 LUTs, 69 registers and four RAMB18E1
blocks; this increases Xilinx physical RAM allocation from one RAMB36 to two
RAMB36 equivalents. The complete repaired `t425_hw` uses 37,148 LUTs and
5,521 registers in ISE, adding 102 LUTs and 65 registers over the frozen
baseline, with zero errors and 1,012 warnings. Yosys BRAM geometry checks pass at 29/257/1001/1024/1537
words. A frozen-baseline differential run matches 30,000 cycles over
0/1/3/29/257/1024 words and all final storage contents. Public-port tests cover
all byte masks, collisions, reset/read holding and consecutive reads.

Controlled 1,024-by-8 probes isolate both template factors: separate port
processes with WRITE_FIRST infer 8,192 RAM bits and no logic; separate
processes with NO_CHANGE infer 21,254 LEs and no RAM; a single process with
WRITE_FIRST infers 20,999 LEs and no RAM. The original held-output semantics
are NO_CHANGE, not READ_FIRST. The missing reset-test source dependency was
repaired and both standalone reset tests pass.

The optional `scripts/check_quartus_ram.py` gate retains source/tool evidence
and requires 32,768 inferred memory bits and at most 256 registers in the
standalone default RAM. This vendor-specific guard complements the Xilinx
geometry checks, which passed on the original failing Quartus template.

Complete repaired-core Quartus synthesis now uses 30,061 LEs, 29,018
combinational functions, 5,601 registers and 32,768 RAM bits on EP2C35.
FastFit completed successfully on EP2C35F484C8 with 29,493 / 33,216 LEs,
5,601 registers, 32,768 RAM bits and 262 / 322 pins; zero errors and four
warnings. Its combinational count exceeds EP2C20's 18,752 LE capacity,
so EP2C35 is the smallest fitting density for this mapped default profile.
TimeQuest reports 15.88 MHz slow-model internal-clock Fmax and −42.987 ns
setup slack against the 50 MHz test constraint, from phase_r[0] to
fetch_addr[28]. Hold slack is positive. Board I/O delays are unconstrained.
The resource fit therefore does not establish 50 MHz operation or board timing.

Final local qualification: 372 smoke checks; 1,012 full regression tests
in 627.336 seconds with eight optional D7205A skips; all 19 generic synthesis
profiles; FuseSoC lint and synthesis exports; strict documentation and diff
checks. Independent review found no blocker. Initialise the pinned ISPY
submodule in each worktree before full regression; a prior run omitted it
and failed a native transport fixture build. The final run includes the ISPY
network checks. Vendor synthesis, EP2C35 fitting and timing analysis are done.

PR #16 initially ran 174 selected tests without failures, but its required
quick gate correctly rejected five skips: the inspector docstring edit in
`tests/test_occam_btl.py` selected the optional D7205A end-to-end module.
Route that file to `tests.test_boot_serial`, which compiles and executes the
shared boot/dump path without the optional compiler. Full Occam memory
comparison remains a release/toolchain qualification. Keep strict no-skip
routing unchanged. A focused selector regression fails on the prior rule;
all 54 selector tests pass after correction, with independent review.
The final full regression above passes with this CI-only correction. RTL
and vendor-report inputs are unchanged; the existing synthesis qualification
remains applicable.

Next steps: push the selector correction to PR #16, inspect hosted checks
and land it independently of the already merged observation PR. The duplicate standard
fit was stopped after the user requested fewer synthesis runs. Reuse the
completed ISE and before/after RAM results; do not launch target, geometry,
feature or FSM sweeps. EP2C20 is already ruled out by mapped combinational
capacity, so no smaller-density fit is needed. All 19 generic synthesis
profiles and FuseSoC exports have passed; do not repeat those gates without
a relevant code change or failure.
Publish and review this repair independently. The compact-board target is
one T425 plus parallel C012 and a B008-style reset/Analyse/Error subsystem
interface, one host link, 4 KB internal RAM and no external memory. Its
XC7Z010CLG400 provides 17,600 LUTs; the 28K logic-cell label is not a LUT
budget. The first compatibility-profile XST measurement is 39,187 LUTs, so
further separately qualified logic optimisation is required.

### Explicit write-selection optimisation — locally qualified

The measured candidate keeps the existing binary FSM, instruction cycles and
feature defaults. It encodes write choices before the A/B/C, fetch and memory
address/data muxes, shares mutually exclusive secondary add/sub arithmetic,
and arbitrates link-bank writes independently per byte. The FP task captures
its indexed ternary before return; reset, hold and last-write priority remain
unchanged. No microcoded sequencer or narrower architectural values are part
of this change.

Fixed XC7Z010 XST Area2 measurements reduce the compact T425/C012/subsystem
profile from 34,107 to 26,552 LUTs, with 5,337 registers and four RAMB18 blocks.
The broader T800/accurate-timing profile uses 31,305 LUTs and 5,716 registers.
Both exceed the 17,600-LUT device limit; synthesis timing estimates and scoped
proofs do not establish routed timing, whole-core equivalence or silicon
qualification. PR17's RAM variant remains separate and unmerged.
Matched compact-profile Quartus mapping changes from 28,512 to 26,034 LEs,
retaining 32,768 RAM bits. No new fitting or timing result is claimed.

Local qualification passes 372 smoke checks, all 1,013 full tests in
606.727 seconds with eight optional D7205A skips, all 19 generic synthesis
profiles, strict documentation and diff checks. All 475 executable source
hashes remain unchanged during qualification. The initial simultaneous cold
full runs each hit the ring3 180-second wall-clock limit; the isolated topology
module and the subsequent serial full run pass with original deadlines,
assertions and topology concurrency. Preserve failed-run evidence; no RTL
failure or proven host-load cause follows from those timeouts alone.
Public bank regressions pass on both original and refactored RTL. Six new
Quartus 10199 warnings identify FP-only source arms pruned with the FPU off.
Publish for review without automatic merging; Vivado and physical timing
remain separate qualifications.

Next: continue bounded scheduler/workspace/MOVE pointer selection experiments
on a separate branch, and inspect FPU-enabled arithmetic/conversion hardware
for shared shifters, normalization and rounding paths. Preserve numerical
bits, FP_Error, completion/preemption ownership and latency in any future FPU
PR. Microcoding remains a separately reviewed architectural option.

### Pointer write-selection follow-up — locally qualified

Apply the same same-edge source selection to Wdesc, MOVE source/destination
and both priorities' queue heads/tails: 73 original writes across seven
registers. Inverse expansion recovers the preceding candidate's source
conditions, expressions and ordering exactly. No arithmetic, feature,
instruction cycle, reset or scheduling policy changes are included.

Compact XST falls from 26,552 to 23,769 LUTs (2,783 fewer, 10.48%), retaining
5,337 registers and four RAMB18 blocks. The estimated minimum period changes
from 23.533 to 23.880 ns. The broader T800/accurate-timing candidate uses
28,443 LUTs, 5,716 registers and an estimated 23.486 ns. These remain synthesis
estimates above the XC7Z010 resource limit.

Independent local qualification passes 372 smoke checks, all 1,013 full
regression tests with eight optional D7205A skips, all 19 generic synthesis
profiles, strict docs and independent inverse-source review. All 475 frozen
executable input hashes are unchanged after stacking on the qualified parent.
The initial concurrent cold gate hit the same ring3 180-second limit as the
parent; the serial full rerun passes without changed deadlines or topology
concurrency. Quartus adds 47 mapped LEs (26,034 to 26,081), so retain this small
vendor trade-off alongside the XST saving. Stack on PR18, keep the diff to
pointer selection/provenance and do not merge automatically. FPU converter range-check sharing remains a separately
measured future PR with its own numerical and timing qualification.

### Execution temporary selection — qualified for review

PR18 was merged at 694b59d6 after approval, with the merged tree identical to
its qualified head. PR19 remains open for review and now targets main.
This follow-up is based on PR19 and consolidates 186 writes across 13 whole-word
registers: Oreg, latched operand, Ereg, channel descriptor, instruction base,
three padding snapshots, MOVE length and four MOVE2D cursors. Partial status
writes are unchanged. Independent inverse expansion recovers the parent source
exactly; no arithmetic, feature or cycle changes are part of this phase.

Compact XST changes from 23,769 to 22,169 LUTs, retaining 5,337 registers and
four RAMB18s; estimated period improves from 23.880 to 23.811 ns. The broader
T800/accurate-timing profile changes from 28,443 to 25,481 LUTs, retaining
5,716 registers/four RAMB18s, with 23.580 ns estimated period. Matched Quartus
compact mapping changes from 26,081 to 25,784 LEs, with unchanged 5,403 registers
and 32,768 RAM bits. These remain synthesis-only measurements above the Z7010
limit; Vivado and physical timing remain unqualified.

Required qualification passes 372 smoke checks, all 1,013 full regression tests
(3,284.811 s; eight optional D7205A skips), all 19 generic synthesis profiles
and strict docs. All 475 frozen executable inputs are unchanged. Full regression
runs were serial, and other owned heavy compilers were paused during ISPY;
deadlines and topology concurrency were unchanged. Publish for review stacked
on PR19. The independent FPU range/sticky-helper gate is running separately;
no other PR is authorised to merge here.
### FPU range and sticky helpers — qualified for review

This independent PR is based on main after approved PR18 merge 694b59d6;
PR17 and PR19 remain open for review. It changes two combinational helpers:
integer-bound checking compares the significand with a bounded power of two,
and shift-jam uses fixed-distance stages which retain discarded bits in bit0.
Callers, FP stack/shadows, error/rounding policies and sequential state/cycles
are unchanged. Existing binary helper SAT proofs cover arbitrary operands and
control widths; the arithmetic fixture also matches results and completion
cycles across all 65,160 transactions.

Four-state review found that the optimized bodies alone can hide unknown
inputs. Simulation-only original helpers now handle any X/Z argument; both
SYNTHESIS and synthesis translate_off/on exclude those paths from hardware.
The tracked manual Icarus fixture compiles actual modules, passes 148,810
directed vectors and has non-vacuous synthesis-view negative controls. It
adds no CI dependency or unittest skip. This is directed coverage, not an
exhaustive four-state proof.

Standalone XST arithmetic changes from 6,656 to 5,943 LUTs with unchanged
1,441 FF and 16.277 ns estimated period. Converter changes from 4,023 to
3,437 LUTs, zero registers, with estimated combinational delay increasing
from 40.296 to 41.361 ns. Matched Quartus maps arithmetic 8,477 to 7,222 LEs
(1,449 FF) and converter 3,755 to 3,403 LEs (zero FF). These are enabled-unit
measurements; do not add them to FPU-disabled CPU totals or infer whole-core
fit/timing. Vivado and physical timing remain unqualified.

Required qualification passes 372 smoke checks, all 1,013 full regression tests
(2,497.214 s; eight optional D7205A skips), all 19 generic synthesis profiles
and strict docs. All 479 frozen executable inputs are unchanged. Independent
review found no blocker. Publish for review against main; do not merge.
CPU temporary selection is qualified as PR20, stacked on open PR19. This full
regression ran after the CPU gate with original ISPY deadlines/concurrency.
Fresh full external T805 packet replay is not part of this helper qualification;
prior frozen release records retain their original source hashes. Next work may
examine further numerical sharing; low-win call-site jam sharing stays deferred.


Next core area experiments: in `rtl/t425/core/t425_core.v`, first make the
`SHIFT_ALGORITHM` distinction explicit around the combinational SHL/SHR
expressions. Establish that serial `StShift` bypasses both direct and padded
commit, retain `sec_known`, and check full unsigned counts, exact latency and
reset cancellation with `test_shift_core` / `test_shift`. Then try selecting
Wptr/Areg before primary effective-address addition, preserving LDLP/AJW and
A-relative opcodes 3/5/E; qualify fast/routed loads/stores, self-modification
and prefetch. These are unmeasured candidates, not resource-saving claims.
PC concatenation is deferred until alignment of every IBASE adoption source is
proved; `mem_xaddr` can also carry unaligned data addresses.

For a future FPU experiment, inspect the final packing logic in
`rtl/t805/fpu/t805_fp_arith.v`: `round_mask`, `discarded`, `rounded_sig` and
the half-way threshold currently express separate wide operations. Prototype
one staged shift/guard/sticky network, proving exact behavior for every shift
range, tie-to-even/directed rounding mode and subnormal/overflow boundary.
The converter has analogous rounding paths. Preserve the existing sequential
states and result/FP_Error/completion cycles, and measure enabled units before
proposing another PR. No savings are claimed for these unmeasured routes.


### Word-wide Xilinx RAM follow-up — Vivado comparison pending (2026-10-23)

Implemented on `fix/word-wide-xilinx-ram`; publish for review and leave the PR
unmerged. `mem_core.v` defaults to a shared 32-bit array with byte enables and
selects the existing four byte banks automatically under Quartus through
`ALTERA_RESERVED_QIS`. The presence-based `T425_RAM_BYTE_BANKS` build define
forces the bank form for an otherwise matched Vivado comparison. The common
arbitration, held-read outputs, reset retention, response timing and read-only
`peek_word` interface are preserved. No top-level parameter or source-list
change is required.

The integrated standalone 1024-word `mem_core` maps in ISE 14.7
(`XC7A100TCSG324-1`, Speed, level 1, no I/O buffers) to one RAMB36E1,
110 LUTs and 69 registers. There are zero errors and six warnings for unused
address bits. The previous bank implementation used four RAMB18E1 blocks
with the same LUT/register counts. Quartus 13.0sp1 maps the automatic bank
path on EP2C35F484C8 to 32,768 memory bits, 113 LEs and 69 registers. These
are standalone mapping results without placement, timing or a full-core
resource claim. No full-core vendor builds or target sweeps were run.

Public-port and inspector checks pass for default word storage, forced banks
and automatic Quartus selection, at depths 3/29/257/1024. They cover all byte
masks, simultaneous independent writes, collisions/retries, read holding and
latency, reset retention and write suppression. Required local smoke checks
passed (372 tests), and the full regression passed (1,012 tests with eight
optional D7205A skips). All 19 generic synthesis profiles and the strict
documentation build passed.
Independent RTL, test and documentation review found no blockers.

Next: use the two clean-build configurations in
`docs/maintenance.md` at the same PR revision, part, top, parameters,
constraints and synthesis settings. Record Vivado version, effective defines,
hierarchical LUT/register/RAMB18/RAMB36 counts and warnings before selecting
the final storage form or merging. Vivado itself remains untested; ISE results
do not establish its preferred implementation. No further vendor builds are
queued for this follow-up.


### Delayed PR integration qualification — done (2026-10-24)

The latest instruction authorises landing delayed PRs if tests and TVS pass,
superseding earlier review-only holds in the historical phases above. This
integration combines PR17 word RAM, PR19 pointer selection, PR20 temporary
selection and PR21 FPU helpers. Production changes have disjoint file scopes;
only PLAN append/decision conflicts require reconciliation. Keep both RAM
backend choices and qualify the combined executable tree, with source hashes
recorded before the integration commit. Vivado mapping remains unverified.

Run smoke, full regression, all 19 generic synthesis profiles, strict docs and
full external TVS1 integer stock/fast, T805G integer/FP, and ordered TVS2 for
T425C and FPU-enabled T805G. Use direct TVS runners: the older release wrapper's
provenance source inventory is stale and needs a separate repair. Preserve
packet comparisons, timeouts and ISPY concurrency. Run full regressions serially
and pause other owned heavy compilers during ISPY. Land the passing combined tree through one integration merge, preserving
all original PR heads as ancestors. Verify resulting executable files against
the frozen qualification inputs, then investigate serial-shift pruning and effective
address adder sharing on resulting main. Use one XST benchmark with its default instruction and timing settings for
initial measurements and add vendor qualification only for promising changes.


Qualification environment note: the first combined regression attempt was
stopped after two occam setup errors. The image entrypoint installed the
D7205 wrappers and `t4lnx64` but omitted the `t4` command alias they invoke.
Adding that alias inside the container restored `build_occam.sh compute`.
The complete rerun passes all 1,013 tests in 1,005.225 seconds with no skips;
all 19 synthesis profiles pass. No product source, assertion or deadline
changed during this repair. Full external TVS passes on the same frozen inputs.


Combined acceptance is complete: T425A TVS1 stock and fast each pass all
54 cases and 3,179,360 packets. T805G passes all 481 cases and 4,680,928
packets, including all 432 FP cases / 1,819,648 packets / 74,821,120 bytes.
Ordered TVS2 passes all 690 snapshots per identity, including FPU-enabled
T805G; every 512-byte snapshot is unmasked. Independent checks confirm full
inventories, raw output hashes, consumption/session metadata, configurations,
simulator binaries, all 518 frozen input files and 3,929 corpus files.
The tracked `docs/investigations/optimisation-integration-qualification.json`
records the exact component heads and source hashes. The bare capture revision
is 283c8986 with source_dirty=true because the integrated source was tested
before its commit; the frozen hashes identify the qualified content.

Finish strict docs/diff checks, preserve all four original PR heads as ancestors
of one integration PR, wait for its required hosted checks, and land with an
exact-head guard. Verify resulting main against the frozen inputs. Next,
measure the isolated serial-shift, primary-address and remaining whole-register
selector candidates on the same default instruction/timing XST benchmark.
New optimisation PRs remain for review. The older automatic one-hot CPU trial
increased LUTs by 8.3%, so it is not the first area experiment to repeat.


## Portable timer deadline lookahead — complete, merged

Only `rtl/t425/core/t425_core.v` changes from main `9e6629030e38afc50da4c4ddb29784ff5ffdff28`; qualified core SHA-256 is `10d2e84e727a72f533b2739fcb540e5178e3df0d3bb98de7bd6875b87507b419`. The helper accounts for the current tick after modulo deadline subtraction, preserving both sign transitions, simulation X/Z behaviour, queued TIN deadline-plus-one policy, guards and instruction cycles.

Matched single fits of the T425/C012/B008 benchmark improve Virtex-6 XC6VLX365T-1FF1156 from 24,835 to 24,617 LUTs and 27.419 to 22.406 ns minimum period. Cyclone V 5CGXFC7C7F23C8 changes from 13,680 to 13,568 ALMs and 25.74 to 28.18 MHz worst slow-corner restricted Fmax. Both miss the 20 ns constraint. Pins are tool-assigned, external I/O is unbudgeted and no board closure or seed robustness is claimed. The full fixed profile and within-device results are in `docs/verification.md`.

Fresh qualification passed 372 smoke tests, 1,013 full-suite tests without skips, all 19 generic synthesis profiles, three complete TVS1 profiles and both ordered TVS2 profiles. The independent verifier checked all 518 frozen functional inputs, 3,929 corpus files, actual executables, effective parameters, full input consumption and unmasked byte-exact outputs. Record: `docs/investigations/timer-lookahead-qualification.json`. The earlier partial run was aborted during compiler PCH consumption and contributes no acceptance; the successful retry used only the documented compiler `MAKEFLAGS` override.

Timer PR #27 merged as `e52077f33b4521fe382b164e17910c0dc52ec5ea`; its tree is identical to qualified timer commit `10931c872718699be542b2cd30fe373fe1dd3892`. Bank PR #28 remains held as a draft. Retain matched Virtex-6/Cyclone V comparisons and keep new optimisations for review. The bounded DSP and FPU multiply-sum probes remain deferred. The completion-data phase below records the next qualified implementation.


## Foreground read completion — complete, merged

Based on merged timer main `e52077f33b4521fe382b164e17910c0dc52ec5ea`. Qualified source SHA-256: core `cf0a03b6362edce0e60260925a55b1e1dc2a3d799f5d1c764488ed3f9f656dd8`, bank `89e10a0b8ae924ae76f28d1e8a2985310c535b1fc73159e1de31fa474c0d0a7c`. The bank change adds only a private asynchronous read port; original CPU/engine write arbitration is retained, excluding held draft PR #28. Foreground capture and non-fetch data consumers use registered transaction classification; StFetch and speculative data paths retain their original view. No architectural state or instruction/handshake cycle is added.

Matched single fits against timer-only improve Virtex-6 from 22.406 to 19.972 ns for 210 LUTs/11 FF and Cyclone V from 28.18 to 31.62 MHz worst restricted Fmax for 14 ALMs/eight registers. Memory and DSP use are unchanged. Virtex-6 reports zero setup/hold errors with only 28 ps margin against 20 ns; this is not robust board closure. Cyclone V still misses 50 MHz. Tool-assigned pins and unbudgeted external I/O remain comparison limits. Physical performance with the FPU enabled is unmeasured.

Fresh qualification passed 372 smoke tests, 1,013 full tests without skips, all 19 synthesis profiles and all five complete TVS suites. Independent verification checked source/corpus/executable/configuration identities, full inventories and consumption, and unmasked byte-exact outputs. Bounded source/control proofs, bank next-state proof, negative controls and 2,433 directed bank/mux comparisons remain separately scoped to the fixed 4 KB window and known ownership controls; whole-core induction is not claimed. Record: `docs/investigations/completion-read-qualification.json`. An initial bootstrap path failure occurred before any gate and is excluded from acceptance.

PR #29 is merged; its source-specific qualification and hosted checks passed. The separate link-bank and prefetch comparisons below follow its exact source; neither includes held bank PR #28.


## Private link-bank completion — complete, merged

At capture, based on exact PR #29 (now merged) `f40dab41129e0d217aac0b981c8b72424640121e`. Qualified core SHA-256 `e467d92c58a5e3de8da1daad35012b95cc2c4c4284fbbb874ac946d8087aae69`, engine `135b676e0e935fcf2982e1888ee7fdaeea03eb047219586a244461cd354e305e`, top `4060f4b3dce297a380b24630530292a9d66791a3922b30d5ddc85fdbbee6213b`. The nine-file change adds a private asynchronous engine-bank read, registered-address core connection and explicit bindings in six direct harnesses. Original writes, per-byte CPU/boot/DMA priority, initial/retained state, live/fetch views and cycles remain unchanged.

Matched single fits change Virtex-6 24,827→25,555 LUTs, 5,598→5,590 FF and 19.972→19.945 ns: only 0.14% Fmax gain for 728 LUTs. Cyclone V changes 13,582→13,946 ALMs, 5,606→5,665 registers and 31.62→39.49 MHz worst restricted Fmax: 24.9% faster for 364 ALMs. Four additional tiny link-memory replicas increase M10Ks 8→12 and reported bits 33,024→33,280; user RAM remains four M10Ks. V6 stays at one RAMB36 and both use zero DSPs. V6 has zero reported setup/hold errors with only 55 ps margin; C5 still misses 50 MHz. These 20 ns-constrained, arbitrary-pin fits have no external I/O budget, board/seed-robustness claim or enabled-FPU PPA.

Fresh qualification passed 372 smoke tests, 1,013 full tests without skips, all 19 synthesis profiles and all five complete TVS suites, including all 432 T805G FP cases and both 690-snapshot ordered TVS2 sessions. Independent verification checked all 518 functional inputs, 3,929 corpus files, executable/configuration identities, complete inventories and consumption, and unmasked byte-exact outputs. Bounded ownership/bank proofs and 3,609 directed bank/mux comparisons remain separately scoped; whole-core induction is not claimed. Record: `docs/investigations/link-completion-qualification.json`. No prior PR acceptance is transferred.

PR #30 is merged on PR #29. Keep bank #28 held. The initial 20 ns fits leave the V6 area/clock trade-off and extra C5 M10Ks for review; the tighter matched comparison and C5 mapping policy below provide subsequent evidence. Those single fits still do not establish maximum frequency or seed robustness.

The Quartus logic-mapping experiment and tighter matched Virtex-6 study are complete below. They preserve user RAM, Xilinx defaults and defined read-during-write behaviour. Another unimplemented timing route may reuse the existing private core-bank completion tap for an early scheduler-restore operand/status view. Keep actual `sched_bank_read`, `use_rd_addr`, `body_en` and command ownership unchanged: a routed request may still start while command-blocked. Prove consuming-edge equality, busy capture, all global/helper/FP/source-ID consumers and X/Z fallback before retargeting any tap. No fourth read port or gain is assumed. Opcode caching remains separately measured/parked on the older timer baseline; no composition benefit follows.

## Prefetch comparison factoring — parked

A separate exact-PR29 prototype preserved the original priority and four-state behaviour while selecting precomputed address-match bits. Both hardware SAT views, source/consumer-fragment checks, negative controls, 7,273 directed cases and 24 focused tests passed. Under the fixed 20 ns profile, V6 gained only 18 ps (0.09%) for 172 LUTs; C5 lost 0.32% Fmax for 91 ALMs. It is excluded from the implementation and has no full regression/TVS acceptance or RTL PR. Record: `docs/investigations/prefetch-hit-probe.json`. Retain it as research; do not infer a maximum-frequency or combined-route result from these single fits.


## Quartus tiny-link-bank mapping and Virtex-6 headroom — complete, merged

At capture, based on exact PR #30 (now merged) `3916b5a23aecf0fb9ad3d27ef500ba6f15bedf21`. Only two metadata additions change executable source: the engine byte-array `ramstyle="logic"` and `INFER_RAMS_FROM_RAW_LOGIC OFF` on the existing explicit engine instance, both guarded by `ALTERA_RESERVED_QIS`. SIM/XST functional tokens remain identical. Actual Quartus synthesis confirms global recognition On and four unchanged sibling user-RAM banks; all eight tiny link RAM instances disappear. The first two array/per-bit placements remained synthesis-only negatives and contribute no fit or functional acceptance. Preserve initialisation, per-byte arbitration, old-edge data, reset retention and all cycles.

The matched Cyclone V fit changes 13,946→14,043 ALMs, 5,665→5,560 registers, 12→4 M10Ks and 39.49→40.62 MHz worst restricted Fmax. It saves eight M10Ks for 97 ALMs and still misses 50 MHz (−4.617 ns setup). All eight link RAM pass-through warnings disappear; new fit warning 169244 concerns arbitrary bank 5B output-pin placement. Board pins and external timing remain unqualified. An optional collector LUT-only breakdown matched a broader row and is excluded from publication; raw headline totals were independently checked. Detailed C5 critical-path endpoints were not captured, so no cone attribution follows.

The separate PR29/PR30 V6 comparison uses an 18 ns physical constraint, unchanged 50 MHz functional profile, source-bound qualified XST netlists and fresh translate/MAP/PAR/TRCE. PR29 reports 23.262 ns; PR30 reports 17.984 ns with 16 ps margin. Earlier 20 ns fits were 19.972/19.945 ns: the baseline worsens under the tighter constraint, so one matched pair cannot establish robust percentage speedup or maximum/deployment clock. No Xilinx physical result is attributed to the inactive Quartus-only metadata.

Fresh qualification passed 372 smoke tests, 1,013 full tests with zero skips, all 19 synthesis profiles and all five full TVS profiles. These include 54 stock and 54 fast T425A cases, 481 T805G cases including 432 FP cases, and 690 ordered TVS2 snapshots per identity. The final verifier confirmed 518 functional inputs, 3,929 corpus files, actual configurations/executables, complete consumption and unmasked byte-exact outputs. Record: `docs/investigations/quartus-link-bank-qualification.json`. Metadata/preprocessor/bank checks and inherited proofs remain separately scoped; no whole-core induction is claimed.

PR #29–32 and timer #27 are merged; bank #28 stays held. For later C5 timing work, capture detailed setup paths before selecting a cone. The early scheduler-restore view remains an unimplemented route: preserve actual ownership guards and prove consuming-edge equality, busy capture and all global/helper/FP consumers before a source change. Keep enabled-FPU PPA and bounded DSP/FPU arithmetic probes separate; no combination benefit or further target/seed sweep is assumed. Revisit the engine-instance RAM option if larger memories enter that hierarchy.

## Fixed core-window decoder and timing characterisation — complete, merged

At capture, based on exact PR #31 (now merged) `2c3d9f91a31ac7ddf24d2e5dc2f525a66fa5ec41`. Only `is_core_adr` in `rtl/t425/core/t425_core.v` changes: replace the fixed subtraction/comparison with a binary bit predicate. Every byte, including unaligned addresses, and the exact original X/Z simulation fallback are preserved. All five consumers, guards, link decoding, state and instruction/memory cycles remain unchanged. Qualified core SHA-256: `53cdd4b2d743e5b2c5de2aa632ab2aa81aaaeac6f046d7fd0d24375dc0502fc9`.

Three selected parent observations give Virtex-6 55.568–55.608 MHz at 18 ns and Cyclone V 37.59–40.62 MHz at 20 ns. Only V6 met the predeclared consistency/closure gate for two tighter fits: both 17 ns and 16 ns passed, reporting 58.851 and 62.527 MHz. The attempt budget ended without a failing ceiling. These are constraint-only parent results, not decoder gains or robust deployment clocks. CLOCK_HZ remains 50 MHz. Record: `docs/investigations/core-window-parent-characterisation.json`.

The matched 16 ns/cost-3 V6 candidate saves 674 MAP LUTs (25,551→24,877), 20 flip-flops (5,590→5,570) and 20 slice register sites (5,741→5,721), retaining one RAMB36 and zero DSPs. Routed minimum period changes 15.993→15.971 ns (62.527→62.613 MHz), with zero setup/hold/switching errors. The tiny 0.138% clock difference and 29 ps margin do not establish robust speed or board closure. C5 saves 240 ALMs (14,043→13,803) for two registers (5,560→5,562), retaining four M10Ks and reporting 40.62→41.79 MHz. That 2.88% single-fit difference is below the selected parent range/median of 7.88%, not a significance test, and still misses 50 MHz. No added Quartus warning messages were found; placement warning 169244 disappears, while 169085/332148 remain.

Source-extracted all-32-bit SAT, four corrected synthesis views, source inverse/five-consumer checks and three repeats of 4,959 directed vectors passed independently. Pragma-only Yosys views explicitly use `-nosynthesis`; leaf binary equivalence and finite X/Z checks remain separate from full-core validation. Fresh qualification passed 372 smoke tests, 1,013 full tests with zero skips, 19 synthesis profiles and all five full TVS profiles. These include all 432 T805G FP cases and both 690-snapshot ordered TVS2 sessions. Final verification checked 518 functional inputs, 3,929 corpus files, 68 proof inputs, eight runners, actual executable/configuration identities, full consumption and unmasked byte-exact outputs. Record: `docs/investigations/core-window-decoder-qualification.json`. No prior gate outcome is transferred.

PR #32 is merged on PR #31. Keep bank #28 and selector #23 held, and enabled-FPU PPA separate. Actual candidate path samples now point to V6 timer/deadline and MOVE2D ownership into bank addresses, and C5 completion/read/opcode selection. The next bounded proposal is to separate `sec_routes`' Boolean `(timed_sec_target > 1)` from numeric timing arithmetic in `rtl/t425/core/t425_core.v`. Retain numeric targets, capture, StPad, all ownership/prefetch guards and cycles literally; first prove arbitrary full-width opcode/A/Error and relevant timing/T800/shifter parameters, illegal opcodes and original X/Z fallback, then actual consuming decisions. No implementation or gain is assumed. A broader timer-address rewrite needs its own priority/consumer audit. No additional target/seed sweep is authorised by these results.

## Imported selector/FPU phases — historical source-specific records

The following phases import useful implementation and acceptance history from
PR23/24/25. Their original qualification JSONs are immutable historical
captures, not the current combined result. The current integration phase
above governs landing and next steps.

### PR23 remaining write selection — historical qualification complete, held

This implementation is not adopted on current main. Its current portable
probe is recorded separately; no full current selector TVS acceptance is claimed.

The original core `862a13f21cbd066973829a6ec64394e79f3ed37d0ecbc26e987a7c02f706eedf`
adds 12 whole-register selectors (54 sites, 44 expressions) and omits unused
generic SHL/SHR results only in serial mode. Final writeback retains late
fetch priority, old-value task sampling, full counts, reset, trace and padding.
The channel address and mixed whole/partial status writes remain unchanged.

Historical default-profile XC7Z010 XST use changes 25,479→23,488 LUTs and
5,716→5,720 FFs, with one RAMB36 and estimated period 23.580→23.161 ns.
Quartus EP2C35 maps 28,093→28,034 LEs with unchanged registers/RAM bits.
These are original synthesis estimates, not later V6/C5 or combined results.
Fresh acceptance for that source passed 372 smoke tests, 1,013 full tests,
19 synthesis profiles and five complete TVS profiles, with clean capture
`4922f76567869df52d2632f91fb192ceb55648a2`. Record imported unchanged from
`868c621`: `docs/investigations/remaining-selection-qualification.json`.

### PR24 FPU arithmetic — original qualification complete

Arithmetic source `f2f7dfdfbd50c44249a84007e7cdb88f65e95d8fb7207fbc63bdc49e9c528f17`
selects aligned operands/add-subtract mode before a common 128-bit result
and bounds the rounding-increment decision using guard/sticky/retained LSB.
Captured sign/exponent, original procedural X/Z behaviour, final increment,
Pack/Round clocks, lifecycle and outputs remain intact. Tracked manual
fixtures validate actual source types/callers with independent references
and nonvacuous parser/arithmetic negatives. Numerical comparison retained
all 65,160 transactions and exact completion cycles.

Historical unit XST changes 5,943→5,833 LUTs with 1,441 FFs; estimated period
16.277→15.839 ns. Quartus maps 7,222→7,083 LEs with 1,449 FFs. One original
FPU-enabled Artix pair changes 39,141→39,037 LUTs, retaining 8,991 FFs and
one RAMB36 with the same 71.856 ns estimate. No routed or combined clock
gain follows. Original fresh regression/synthesis and all five TVS profiles
passed on 525 frozen inputs. Record imported unchanged from `bd66ca9`:
`docs/investigations/fpu-datapath-qualification.json`. The earlier long-TMPDIR
socket failures remain archived as failed environment attempts, not passes.

### PR25 converter right-shift parts — original qualification complete

Converter source `401995c8a9cb1e0cfb817276822844d1bf495edd051148d4dd5f9a4b0f113c1a`
shares complete rounded64/guard/sticky extraction for positive signed32
counts at two callers. Actual unpack bounds are [-1074,972]; original
left-shift, rounding/range/error policy and lifecycle remain unchanged.
Unknown arguments/nonpositive private simulation calls use the original
expression, with no nonpositive hardware-equivalence claim.

Historical converter XST changes 3,437→2,574 LUTs with zero registers and
combinational delay 41.361→42.281 ns; Quartus changes 3,403→3,190 LEs. The
final original FPU-enabled Artix pair changes 39,037→38,134 LUTs, retaining
8,991 FFs and one RAMB36, with estimate 71.856→70.528 ns. The earlier
38,116-LUT prototype is superseded. Fresh original qualification passed
372 smoke, 1,013 full tests without skips, 19 synthesis profiles and all five
complete TVS profiles on 531 frozen inputs. Record imported unchanged from
`045e73d`: `docs/investigations/fpu-converter-qualification.json`. Its capture
is arithmetic parent `bd66ca98` with source_dirty=true; hashes identify the
converter content tested before commit. No parent acceptance is transferred.

### Comparison policy — integrated documentation

The durable policy from PR26 is retained in `docs/maintenance.md`, with its
small V6/C5 routine matrix, conditional compact/Vivado checks, source-bound
pair settings, useful IPC and explicit constrained/unconstrained timing scope.
The obsolete initial timer-qualification next step is not imported as current
status. Subsequent parent-characterisation and decoder records retain their
own constraints and limits. No new sweep or combined qualification is implied.
