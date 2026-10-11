# T425/T805 Transputer in Synthesizable Verilog — Project Plan

> **Status: active.** This file is the durable cross-session contract. It is intentionally
> **untracked** (see .gitignore) — do not commit it. Progress notes go in git history and
> Hindsight memory; this file only records the agreed plan.

## 1. Goal

A clean-room, instruction-accurate implementation of the Inmos T425 transputer in
synthesizable Verilog-2001, developed simulation-first, brought up on FPGA, and structured
so that:

- **Multi-core** is a first-class use case: N cores per FPGA, each with its own ~4KB block
  RAM, on-chip "synthetic" links between cores, one pinned host/boot link.
- The **link protocol engine is a standalone reusable module**, decoupled from DMA, so a
  **C011/C012-compatible link adapter clone** can be built later as a separate wrapper.
  (The T425 has its own four link engines onboard; the C011/C012 clone is an independent
  deliverable, not a dependency of the core.)
- A **performance track** (higher IPC / lower gate count) is possible without rewriting.

Non-goals (for v1): bit-exact microcode-level cycle reproduction; FPU (later phase);
pin-exact TRAM replacement (nice-to-have, Phase 6).

## 2. Locked decisions

| Decision | Choice |
|---|---|
| Approach | Clean-room, instruction-accurate; documented bus-cycle & link timing; microcode ROMs used only as cross-reference (never in RTL — Inmos IP) |
| Chip | T425 first; optional FPU phase later ⇒ T805-compatible |
| RTL language | Verilog-2001 (works with ISE 14.7, Quartus II 13.0sp1, Verilator, Yosys) |
| Simulation | Verilator + C++ harness + Python/Make regression runner; DVSIM time-boxed spike only (adopt if it beats the simple runner) |
| First HW target | Zynq-7010 EBAZ4205; Spartan-3A XC3S700A / Cyclone II ports afterwards; eventual EP2C5-on-TRAM wrapper |
| Process | Session per phase; this PLAN.md + Hindsight memory as handoff |
| Arithmetic hardware | Small iterative units now (t425_div 32-cycle non-restoring per M5, t425_mul ~34-cycle shift-add) — faithful to the T425's historical throughput, not modern DSP speed; request/done interfaces so Phase 6 can substitute faster blocks without touching the core. Phase 6 must deliver **configurable variants** (area-optimised / balanced / performance-optimised) selectable by parameter |
| Timer ratio (1:64, all modes) | Hi:lo timer ratio must be 64:1 in **every** mode — occam code relies on it. Structural fix: **two 32-bit clocks + 6-bit phase divider** (hi ticks every tick; lo on phase rollover; `sttimer` loads both from A and leaves the phase alone). A single 38-bit counter cannot honour sttimer's dual write — see FINDINGS F4. Phase 7 makes the timer **input-driven**: `clk_i` is the processor clock at any rate (the core assumes nothing about it), `tick_i` is the 1 µs tick. Real silicon derives `tick_i` from `clk_i` in the SoC (default 20:1 = T425-20). Golden keeps a parameterised tick policy so traces stay equivalent |
| Timing modes | **Fast** (default): one quantum/instruction — the core drives `tmr_step_o` on each quantum event (commit, per-byte move/2D step, process-running idle) and the corpus ties `tick_i` to it, so the tick schedule is model-independent. **Cycle-accurate**: each instruction takes its datasheet cycle count from internal RAM, so `tick_i` can follow a true clk:tick ratio; needs the same counts in golden + RTL, not a copy of the Inmos microarchitecture. Both keep the trace-diff invariant |
| Link model (corpus-corrected) | Link channels are **8 rendezvous words** (`#80000000..#8000001C`; idle = `NotProcess.p`, waiting = Wdesc; **Wdesc = Wptr \| priority**, bit 0) that **live inside the link engine** as a small register bank — these addresses are **never routed onto the CPU memory bus**. `in`/`out` decode the **channel operand's value** — `chanNum = (addr - MinInt) >> 2`; `chanNum < 8` → hard path (CPU writes Wdesc into the word via a CPU→engine register port, deschedules, hands `{pri, count, ptr}` to the engine); anything else is the ordinary soft path. **Event (`#80000020`) has a dedicated hardware handshake** — chanNum 8 supports input and ALT without link DMA; Event + scheduler state (`#20..#6F`) live in a small **core register bank**. Data never flows through the CPU: the engine does the DMA (per-channel Count/Pointer/Data regs, per `o.testhardchan`) and is a master on the unified memory interface. Between two cores on one FPGA: **parallel byte lanes** (`valid + data[7:0] + ack` per direction, no headers) — no UARTs. The C011-like block is the **serializer** wrapped around a parallel link |
| Shift counts outside the specified word range | Counts at least 32 return zero as a project convention; ordinary shifts fill vacated positions with zeros (ACWG 5.3.7) |
| Timer ordering | Queue insertion and expiry use modulo-2^32 order; supported deadline intervals are less than half a timer period |
| Real-time slices | SliceCount advances from tick_i when SELF_TICK=0; virtual SELF_TICK quanta remain available for deterministic trace comparison |
| ISPY cyclic discovery | Single and line require full maps. Ring, ring3 and all remain incomplete with correct ALT State.s handling; earlier ring3 completion used the incorrect ReadyRequest offset |
| Timer queue heads at reset | Cold-reset values are unspecified; software initializes heads before enabling alarms. Analyse and start preserve low-page memory (T425 3.8/Table 3.3) |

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

## 4. Architecture

### 4.1 Core (`rtl/t425/`)
- `fetch` — IBus 2-word prefetch queue
- `decode` — direct decode (pfix/nfix/opr); no microsequencer
- `datapath` — A/B/C stack, Wptr, Iptr, Oreg, Treg, status/error; ALU + shifter
- `scheduler` — 2-priority process queues, timer queues, ALT
- `ram` — internal **Fast RAM** (user memory only, from MemStart), address-decoded **2-cycle block RAM** (registered address → data next cycle); size **parameterised** `INT_RAM_WORDS` (default **1024 words = 4KB**, the T425's internal memory; 0 = no user RAM). The reserved low page `#80000000..#6F` is **not RAM and never appears on the memory bus**: `#00..#1C` (link channel words) live in `link_engine`; `#20..#6F` (Event + scheduler state) live in a small **core register bank**
- `memif` — native **single-outstanding** memory interface: `mem_req_o`, `mem_addr_o[31:0]`, `mem_wr_o`, `mem_wbe_o[3:0]`, `mem_wdata_o` → `mem_ready_i`, `mem_rdata_i[31:0]` (data valid in the ready cycle). **Unified port with arbitration**: the CPU (+ its instruction prefetch) has **higher priority than link-engine DMA** — evidence for shared, prioritised memory access rather than independent ports is the T425-20A contention measurements in *The Parallel Protocol Engine* (concurrent link activity costs the processor ≲10%). Address decode: low page `#00..#1C` → engine register port, `#20..#6F` → core register bank (both decoded **before** the bus, never on `memif`); user memory in range → `mem_bram`; outside → the external backend (not the old fatal `ram_ok`). **ZWS = the 2-cycle req→ready transfer** (Wishbone-Classic shape); extra `ready` delays = wait states. Trace stays cycle-agnostic (latency invisible). Backends:
  - `mem_bram` (default; address-decoded 2-cycle block RAM, per-core)
  - `mem_t425bus` (authentic T-states/`notMemS0-4`/`MemWait`/refresh/`MemConfig`; **synthesizable**; **deferred to Phase 7** — also the natural home for `MemConfig`-from-ROM and BootFromROM)
  - `mem_sdram` (Cyclone II test board) / `mem_axi` (Zynq EBAZ4205) — adapter targets, Phase 6/7
- `hard channels` — the 8 link channel words live in reserved RAM (`#00..#1C` of the 4KB, same rendezvous datastructure as soft channels). `in`/`out` decode the channel *operand*: `(addr-MinInt)>>2 < 8` → hard path = store Wdesc into the word, deschedule, issue `PerformIO{pri, count, ptr}` on a token channel to the engine; completion is `RunRequest`/`ReadyRequest` back on the return token channel (scheduler ALTs over all 8). No data through the CPU
- `link_engine` — per-link DMA engine: per-channel Count/Pointer/Data regs (`o.testhardchan`), a **master port on the unified `memif`** (arbitrated with the CPU; CPU/prefetch wins, engine DMA is lower priority so links can DMA to **any** memory — internal Fast RAM or external), **owns the 8 link channel words** (`#00..#1C`, a small register bank; the CPU reaches them through a CPU→engine register port, and the engine exposes an engine→core port so boot poke/peek can reach the core's `#20..#6F` bank), token handshake with the CPU mirroring t414b.occ, boot-from-link receiver (first byte: 0=ROM, 1=link-peek, >1=count → MemStart; poke/peek — lives in the engine, ready 2 cycles after reset; Phase 4d). Transport is pluggable:
  - `parallel_link` — **engine↔engine per-link ports; the stable transport contract**. Topology: **four independent 8-bit lanes** (one per link) — point-to-point, **no arbitration**: real link engines run concurrently (occam routers rely on it) and a shared medium would need owner election = glue + a cross-core deadlock surface. **Port encoding (user decision): four separate link ports, NOT packed vectors, and NO {valid,data} bundling — flat signals** — grid/ring/pipeline topologies cross-pair links (link1 on core N ↔ link2 on core N+1), so per-link hookup must be the trivial case; whole-vector hookup is the rare topology, and merging VALID into the data bus obscures the bus's function. Per link, 6 ports: `linkN_out_d[7:0]` + `linkN_out_valid` (out), `linkN_out_ack` (in), `linkN_in_d[7:0]` + `linkN_in_valid` (in), `linkN_in_ack` (out) — 24 ports/core; cross-wire = direct port-to-port wiring, 6 nets per connection. Unframed byte stream + per-byte acks — the consumer knows the count from its pending op, there are no headers; channel identity is CPU-side, one in/out word per link
  - `link_serial` — **serializer** (COMMITTED d56f47b): parallel_link ↔ Inmos bit-serial per t425.pdf §7 — quiescent **LOW**; DATA = start(high)+marker(1)+8 data bits LSB-first+stop(low); ACK = start(high)+marker(0)+stop(low). Oversampled receiver (2–3 stage sync FFs → centre/majority sample → per-token resync on the rising start edge); parameters `CLKS_PER_BIT` (reference clocks per bit) + `OVERSAMPLE` (default = CLKS_PER_BIT). 10 Mbit/s standard (5/20 also legal; links are phase-insensitive, not synced to ClockIn). Bit-level golden `tools/serial_link.py` + `tb/tb_link_serial.cpp` (replay + pair loopback) diffed cycle-for-cycle; hostile peers rejected. One per physical link (Phase 4c)
  - `c011_c012_clone` — `link_serial` + C011 register front-end + host-bus DMA side (Phase 5; separate deliverable, not a core dependency)
- error/analyse ports

### 4.2 Clocking
- Single `procClock` domain. 5MHz ClockIn is accepted (TRAM mode) and multiplied via FPGA PLL; if the Cyclone II PLL can't take 5MHz directly: fabric 2×/4× doubler ahead of the PLL, or treat ClockIn as async reference and use board oscillator. **Verify Cyclone II PLL input range (datasheet) in Phase 0.**
- `procClockOut` export is optional (TRAMs don't carry it per TN29).
- Real-time timer master (Phase 7): 1 µs derived by dividing procClock (or a board clock) on the FPGA; the two-clock + phase-divider counter consumes it. In sim the quantum is virtual (1 tick/instruction) — ratio 1:64 always holds.
- C011/C012 clone: 5MHz input optional; authentic ratio (5MHz → 10Mbit/s) verify from C011/C012 datasheets.

### 4.3 Resource budgets (gate-count discipline)
- Per core: ~2–3K LEs + 8 M4K blocks (4KB). EP2C5 (4,608 LE / 26 M4K) ≈ 2 cores; EP2C8 ≈ 3–4 cores.

## 5. Phases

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
   `1 … [ ... 0:1 ... ... ]`). **`ring`/`ring3`/`all` do not** (known ISPY probe
   limitation, FINDINGS F45): the probe aborts at the first multi-link node, so
   only the root appears with its first network link unprobed
   (`0 T425a-255 32.0M 0 [ HOST ??? ... ... ]`, `check` rc 1). Those tests assert
   the stable root row and record the full map each SHOULD reach
   (`EXPECTED_FULL`) so they can be tightened once pacing lands; they run
   concurrently because each idles on ISPY's probe timeout. `ispy_net` added to
    `make lint` (-Wall via ring3, 0 warnings).
   **Blocker (FINDINGS F44) — FIXED:** a byte retained unacked on a losing link
   was handed to `link_port`'s RX buffer and then dropped by the `start`
   re-arm, so the still-valid wire byte was re-read as a bootstrap control byte
   and a node reachable over two links was booted twice. `link_port` now flags
   boot-retained bytes (`i_bootret`) and the flush drops only fresh wire bytes;
   `link_boot` skips any link whose port already holds a byte
   (`port_rx_busy_i`). This removed the double-boot; the multi-link *discovery*
   limitation below is separate.
   **Deferred (was 7e):** the emulated-time *pacing hook* (a socket command
   exposing the emulated 1 µs so ISPY times out in machine time) and the
   cycle-accurate timing mode. Measured simulation speed is **≈0.70 Mcyc/s**
   (≈0.7 MHz equivalent, ~28× *slower* than a T425-20), so ISPY's 4 s host
   timeout already far exceeds the DUT's own probe timeout; the multi-link
   failure is a DUT-side blocked hard `in` (the `handle.boot` vs probe-service
   interaction, FINDINGS F45), which no timeout change fixes. `ring`/`ring3`/
   `all` therefore stay documenting tests until that interaction is addressed.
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

See `FINDINGS.md` (untracked): F1 = t414b.occ nfix microcode line omits the
low-nibble sign-extension; corrected rule proven against devzendo vectors.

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

**NEXT — adversarial review, then Phase 6 options / Phase 7 bring-up.** Phases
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
core reset completeness, docs). NEXT (Phase 6 work in progress): the
**memory-interface refactor** — native `mem_req`/`mem_ready`, internal Fast
RAM as a 2-cycle block RAM, parameterised `INT_RAM_WORDS`, reserved low page
as registers (link words in the engine, scheduler/event words in the core —
never on the bus), unified
arbitrated port (CPU/prefetch > link DMA) so links can DMA to any memory
(§4.1); plus a **BootFromROM** research pass. Then Phase 6 options (T805 FPU /
multi-core productisation / performance variants / microcode research) and
Phase 7 bring-up (`mem_t425bus` + `mem_rom` + BootFromROM + real DRAM).
Known gaps: a full emulator *memory* diff (blocked — the emulator lacks a
non-interactive dump; memory equivalence is RTL-vs-golden); C011 runtime mode
switching (stretch goal, deferred); BootFromROM / `mem_t425bus` / `mem_rom`
(deferred to Phase 7); L11 zero-length hard `in` (reference gap, FINDINGS F20);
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

**NEXT — Phase 8 (planning).** Phases 0-7 are complete, and a substantial
performance thread has landed on top: the pipelined-core milestones (M0/M1/M2/
M3 fetch-ahead + M5 divider) and the internal-memory-path stages (S0-S4 coupled
CPU port) are all committed and gate-green with the corpus byte-identical
throughout. Phase 7 delivered the core service/event pins (`Analyse`,
`Error`/`ErrorIn`/`HaltOnError`, `BootFromROM`, the timer tick and the hardware
event channel), the real-time timer clocks, the ISPY link transport, `check` to
completion, and the topology regression harness (single + line discover;
ring/ring3/all are documenting tests pending the retained-byte/probe
interaction). Deferred: the emulated-time pacing hook and cycle-accurate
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
this machine**, so the Phase 8 gate is recorded as *simulation-only verified*.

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
  `test_throughput` green. Uncommitted (review only). See FINDINGS F54.
- **RTL.** `mem_core.v` gains `fetch_*` (shares port B via `b_is_eng`; one write
  + one registered read per port, BRAM idiom preserved). `t425_core.v` splits
  `rd_act` into `fetch_rd_act`, selects the fetch port via `x_fetch` (gated by
  `!x_wr` so a store combined with a following fetch read sends only its read
  phase to the fetch port), latches `mem_xpf`, and defines
  `portA_busy = mem_busy && !mem_xpf`. `t425_top.v` wires it through.
- **Timing.** Widened the refill to any load decode (`dec_load_any`) and added a
  fast-store refill (`dec_store_fast_pf`) plus a boundary `stl` adopt
  (`store_bd_adopt`, `!wr_hits_pf`), all now safe because the fetch has its own
  port. Exact integer counts: `adc`/`ldc` 1, `stl` 1, `ldl` 2, `ldnl` 2,
  `stnl` 2, taken `j` 3 (prefix `ldc` 7). `tests/test_throughput.py` asserts the
  N=300->400 steady-state delta equals the integer exactly.
- **Hazards hit.** (1) `mem_xpf` for a combined fetch+store marked the *write*
  phase as a fetch -> hang; fixed by `x_fetch && !x_wr`. (2) `store_bd_adopt`
  initially fired for `stnl` in `StDecode`, skipping its `StWrite` commit; fixed
  by restricting it to `stl` (dfn D).




**Adversarial repair fetch — done.** Prefetch completion cannot override a same-cycle store invalidation. The successor-word self-modifying-code regression checks the executed result independently of trace agreement.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.

**Adversarial repair execution — in progress.** Each defect is committed
independently after `make smoke`, `make test`, and `make synth-check` pass on
the cumulative source for that commit. Remaining work:

- `t425_core.v` / `tools/golden.py`: signed arithmetic boundaries, logical
  shifts, exact lsum carry, modulo timer expiry, tick-based SliceCount,
  ReadyRequest workspace offsets, event ALT, move interruption and Analyse
  bootstrap state. References: t414b.occ; ACWG 5.3.7; T425 tables 3.3/3.4.
- `mem_core.v`, `mem_bram.v`, `mem_ext.v`: reset handshake state without
  clearing RAM and exclude mixed-port read/write collisions.
- `link_engine.v`, `link_port.v`: byte-enable propagation, completion while
  the pump pauses, command ordering, pending-event progress and boot handover.
- `link_serial.v` / `serial_link.py`: registered producer retirement,
  parsing ACKs with a held RX byte, and ownership of ACK tokens. Then remove
  the obsolete ACK-cycle lookahead from `link_boot.v` and test four-byte peek.
- `ispy_net.v`: correct unequal-index ACK routing and retain full-map
  diagnostics; ACK routing alone does not establish complete ring discovery.
- `Makefile`, CI, `t425_hw.v`: make gate failures fatal, expose a loader-free
  hardware top and validate BRAM inference across supported configurations.

Tests must fail on installed-tool build failures. Cold timer-head values are
unspecified; initialize them in software/test bootstraps, preserve them over
Analyse/start, and do not add a blanket hardware reset of low-page memory.
Finish by updating architecture/verification/maintenance documentation and
the Hindsight initiative with actual validation and ISPY outcomes.


**Adversarial repair mul — done.** Signed mul checks the sign-corrected high product word, including a zero high word with a negative low word. Unsigned lmul and wrapping prod remain unchanged.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair div — done.** Division error detection uses the original signed operands: MinInt / +1 is valid; MinInt / -1 and divisor zero set Error.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair shr — done.** ACWG 5.3.7 specifies zero-filled shifts. shr is logical in both model and RTL. Counts at least 32 return zero as the project convention beyond the formally specified range.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair lsum — done.** lsum returns the 33-bit sum carry directly. An exact total of 2^32 has carry 1; the local microcode strict-greater-than transcription is not the ACWG carry semantics.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair ispy-ack — done.** An unequal-index link must return ACK from its connected receive port. Check both directions independently of the CPU. With the arithmetic repairs, the three-node ring discovers all nodes: require its exact full map. The two-node ring and all-connected maps remain incomplete.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair timer — done.** Timer expiry uses the same modulo-2^32 ordering as timer queue insertion. A tin spanning clock rollover waits until its deadline; valid intervals are below half a timer period.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair slice — done.** SliceCount advances from the selected timer tick while a process runs. External-tick slices no longer depend on instruction or copy latency; SELF_TICK retains virtual quanta. Public scheduler traces compare register and divide workloads at two tick rates.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair memory-reset — done.** Clear response and ownership state on synchronous reset. Preserve memory contents and the image-loader priority; test reset without loading an image.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair memory-collision — done.** Mixed-port accesses to one word are undefined when either port writes. Include fast reads in arbitration and stall conflicting fetches or DMA.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair link-lanes — done.** Byte stores and input DMA must preserve the other bytes of a channel word. Pass CPU byte enables through to the link register bank and merge each lane.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair link-completion — done.** step_i starts work; the owning DMA must still retire once memory is ready. Deliver the byte, advance its cursor and acknowledge input exactly once.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair link-command — done.** t414b.occ LinkIn and LinkOut finish a selected memory operation before returning to their PRI ALT. Retain overlapping commands and the DMA payload. LinkInData precedes an input command; commands precede new transport work.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair link-event — done.** A pending ReadyRequest waits for AckReady rather than keeping the pump active. Prevent the same guard from re-entering before its event is acknowledged.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair hard-alt — done.** Hard-channel ReadyRequest reads and updates State.s at Wptr - 12, matching t414b.occ HandleChannelRequest and the other ALT paths. A blocked hard-link ALT wakes and selects its input guard.
Next: finish the remaining independent defect repairs and run ISPY topology checks; each fix receives its own regression, gates and commit.


**Adversarial repair event-alt — done.** T425 section 6 requires ALT readiness without acknowledging the event. Keep guard enable separate from EventWaiting and consume only with the selected input.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair move-wakes — done.** t414b.occ Move, from line 1019, saves the copy cursor for interruption; FinalStep, lines 847-860, completes a soft rendezvous. Service timer, link and event wakeups at copy checkpoints, resume exact bytes and commit IO once.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair analyse-bootstrap — done.** T425 section 3.8, Table 3.3, passes the halted Iptr and workspace descriptor to the bootstrap. Retain that snapshot, mask reset flags and hold ROM entry while Analyse stays high. Preserve low-page memory; software initializes timer heads.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair event-fetch-adoption — done.** Adopt a prefetched word only when the current opcode is allowed to execute. An event service at a word-end prefix must resume that prefix rather than skip it.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair diss-fetch-route — done.** t414b.occ diss, lines 1589-1597, calls IsThisSelectedProcess, lines 775-787. Route diss through its selection sequencer before adopting the next word.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair serial-retirement — done.** A synchronous producer retires valid on the ACK edge. Do not capture its old byte again on that edge; verify exact wire-frame and retirement counts.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair serial-parser — done.** The wire parser must keep receiving ACK tokens while parallel RX waits for its consumer. Keep parsing separate from the held receive byte.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair serial-ack — done.** Determine ACK ownership when its token starts. Idle or queued-byte ACKs must not complete a later transmission; preserve ACKs overlapping active DATA.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair boot-serial-retirement — done.** Remove the old serializer workaround that changed data during ACK. Use the registered reply index and check four distinct bytes, the final retirement and transfer of a queued command to the next owner. Four reply bytes need only a two-bit index.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair boot-handover — done.** A boot re-arm must not replace an outstanding memory request. Stop new launches, retire accepted work once and clear obsolete channel requests. Preserve retained-byte ownership across the handover.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair lint-failures — done.** Stop the lint recipe on the first failing command so a later successful check cannot hide an earlier RTL error.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair required-yosys — done.** A required synthesis check must not silently succeed without its tool. Honor the selected YOSYS executable and report missing tools as errors.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair required-builds — done.** Keep optional-tool skips, but fail throughput and occam tests when an installed tool cannot build their required program or RTL model.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair handover-activity — done.** A losing bootstrap byte is captured only on the handover edge. Present its candidate independently of memory ready to break the combinational path from boot completion through engine activity and CPU requests back to ready. Normal RX remains disabled during boot; retained ownership and ACKs are unchanged.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair hardware-validation — done.** Tie off the image loader at a hardware integration boundary so RAM can infer block memory. Add bounded Xilinx BRAM checks and CI coverage. The resource reports precede ABC and are not LUT or timing estimates.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair current-word — done.** t414b.occ BuildNextInstruction, lines 1097-1117, reads each instruction byte. Reload the current buffered word at the next undecoded byte after an aliasing store drains. Retain consumed prefix state and prevent stale decode strobes. This enforces the project trace model; ACWG 11.1 does not specify a silicon self-modification interlock. Nonalias stores retain their cycle counts.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair link-reset-wire — done.** t414b.occ LinkOut, lines 282-291, resets logical ready/requested state. Preserve the transport ownership of an already offered byte until its ACK. The parallel API has no capture or cancellation signal, so offers are irrevocable. This is an explicit interface policy, not a measured silicon cancellation guarantee. Cover reset during DATA, ACK wait, queued offer and DMA retirement; a new output must survive the old ACK.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair engine-wake-pc — done.** t414b.occ j/cj update IptrReg (1166-1177); Run saves that register (560-576, 479-490), and the main loop handles channel tokens between instructions (2176-2182). Save the actual branch continuation instead of its fallthrough. Preserve the saved copy cursor for interrupted moves.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.


**Adversarial repair core-command — done.** A link port can defer a CPU token until accepted DMA or input data retires. Keep one command outstanding and wait for cmd_done before using its reply. Submit each token only when its state advances, preventing repeated commands while a memory transfer holds that state. Pause decode during the wait and allow StatusEnquiry followed by Enable without a spare cycle. t414b.occ resetch HandShake (1524-1539), enbc (1617-1629), and disc (1654-1666) require the handshake or status reply before continuation.
Next: continue the remaining file-specific tasks in the adversarial repair execution list above. Each defect receives its own gates and commit.
