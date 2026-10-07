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
- `ram` — 4KB on-chip RAM (1-cycle) per core
- `memif` — internal `mem_req` interface (addr / R-W / byte-enables) with **pluggable backends**:
  - `mem_bram` (default; per-core, multi-core friendly)
  - `mem_t425bus` (authentic external bus cycles; DRAM-capable config)
  - `mem_sdram` (Cyclone II test board SDRAM)
  - `mem_axi` (Zynq EBAZ4205)
- `links/link_engine` — standalone bit-serial protocol engine (framing, ack tokens, 10/20 Mbit/s + faster on-chip rates). **Oversampled receiver** (4–8×): sync FFs → majority filter → per-token resync on start bits; no data PLL. TX divides procClock by programmable divisor. Same engine reused by: core DMA, C011/C012 clone, on-chip synthetic links.
- boot FSM (first link byte: 0=ROM, 1=link, else jump-to-address), error/analyse ports

### 4.2 Clocking
- Single `procClock` domain. 5MHz ClockIn is accepted (TRAM mode) and multiplied via FPGA PLL; if the Cyclone II PLL can't take 5MHz directly: fabric 2×/4× doubler ahead of the PLL, or treat ClockIn as async reference and use board oscillator. **Verify Cyclone II PLL input range (datasheet) in Phase 0.**
- `procClockOut` export is optional (TRAMs don't carry it per TN29).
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

**Phase 4 — Links & DMA (3–5 wks):** link engines, ack/backpressure, DMA arbitration, boot-over-link; loopback + scripted hostile peer + occam CHAN tests. **Gate: host boots occam image over link in sim.**

**Phase 5 — EBAZ4205 bring-up (3–4 wks):** PL BRAM memory backend; AXI-Lite link bridge; PS-side iserver-like host; ILA; Fmax/LUT report. **Gate: real occam programs run on the board.**

**Phase 6 — Options (open):** a) Spartan-3A port; b) Cyclone II port + SDRAM backend; c) T805 FPU (behavioral, documented quirks); d) performance track (pipelining, wider fetch, faster links; trace-equivalence invariant); e) multi-core SoC (N cores + synthetic links + host-link boot); f) C011/C012 link-adapter clone; g) optional microcode-fidelity research.

## 6. Verification strategy

1. Instruction-level equivalence: T42-style per-op data sweeps (golden vs RTL traces).
2. Program-level: compiled occam on RTL + emulator; diff final memory + channel output.
3. Link protocol conformance incl. ack timing/backpressure; oversample ratio swept.
4. Assertions on DMA/CPU arbitration; decode coverage matrix; CI on every push.
5. **Synthesizability gate**: `make synth-check` runs Yosys generic `synth` on the RTL
   after every structural change — the Verilog must stay synthesis-clean for
   ISE/Quartus II later (Verilog-2001 discipline). Yosys ≠ final timing/fit, but it
   catches latches, multiple drivers, unsupported constructs early.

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
  (3-case), _timeslice (SliceCount<2 skip - faithful, never fires),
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

**Phase 3b NEXT - RTL scheduler** (t425_core.v), diffed against golden.
Spec: docs/design/phase3-scheduler.md. Hints:
- New state: WdescReg/Priority/FptrReg[2]/BptrReg[2]/StatusReg (+ SaveBase
  region - the RAM is already loadable, just reserve 0x8000002C..47).
- StartNextProcess on GotoSNP before fetch (no trace record).
- New SEC_* ops (check tools/tp_isa.py SECONDARY for values:
  startp/endp/runp/stopp/ldpri/stoperr/lend), Wptr routing through the
  descriptor for call/ret/ajw/gajw (gajw/gcall already use next_now - the
  KNOWN RTL GOTCHAS in the earlier handoff still apply).
- Multi-cycle ops (Run preemption, queue walks) can be single-cycle in RTL
  IF the commit trace still matches golden record-for-record - prefer
  single-cycle commit with a write-channel burst.

**Then 3c** (timers; ALT needs channels), **4** (links/DMA/boot-from-link:
decode the .btl loader - first byte 0xF0 = 240-byte bootstrap at MemStart,
rest via SP protocol; compute.btl oracle already builds), **5** (EBAZ4205),
**6** (S3A/Cyclone II, FPU, multi-core, C011/C012 clone).

Working rules: `AGENTS.md` (gates, handoff, agent usage). Hindsight page:
kp-8c1e56408afa4a4285cc91f86208c3c2.
