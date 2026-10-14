# Coupling the internal RAM: a fast CPU port beside the engine DMA port

This historical design note records the coupled-memory proposal to give the core a
coupled, full-speed port to its 4KB on-chip RAM. The goal was to recover the
datasheet timing for foreground `ldl`/`stl` accesses and make `memif` the
*external* bus. Sections 1–4 and 6 describe the original baseline, targets
and recommendation. Section 5 records the completed S0–S5 implementation
and measurements; its results supersede the earlier estimates. It follows
  `docs/design/pipelined-core.md` (M0–M5), where fetch-ahead and the M2/M3
prefetch hid the 2-cycle instruction fetch. This note addressed the larger
remaining gap: the memory-operation path.

the gap is **not** the RAM, which is already 1-cycle
latency, and **not** the arbiter, which adds no cycle. It is the core's own
memory sequencing: every load and store spends a separate *request* cycle
(`StRead`/`StWrite`'s first cycle) on top of decode, because the generic
`memif` req/ready contract cannot be folded into the decode cycle without
freezing it. A coupled CPU port – issue the internal read in decode, fire the
internal write in decode – removes exactly that cycle, and reaches the
datasheet's `ldl` 2 / `stl` 1 / `ldnl` 2 / `stnl` 2. A 1-cycle **BRAM** CPU port
is sufficient; LUTRAM/async read is neither required nor desirable (it would
overshoot `ldl` to 1).

## 1. Where the cycles go today

### The interface as built

`t425_top.v:143` decodes the internal window `[0x80000000, 0x80000000 +
INT_RAM_WORDS*4)` and steers the `mem_arb` backend to `mem_bram` (internal) or
`mem_ext` (everything else, the Phase 7 placeholder). The CPU reaches its own
RAM through the same generic interface as the external bus: `mem_req_o`,
`mem_addr_o`, `mem_wr_o`, `mem_wbe_o`, `mem_wdata_o` in, `mem_ready_i`,
`mem_rdata_i` back (`t425_core.v:1683`).

`mem_bram` (`mem_bram.v:84`) is a synchronous block RAM: on the request cycle
the address is registered, and `mem_ready_o` rises **the following cycle** with
the data. So a single transfer is *request cycle N, ready cycle N+1*: that is
already a **1-cycle-latency** memory. `mem_arb` (`mem_arb.v:75`) grants the CPU
on its request cycle with no added latency. The sequencer
(`t425_core.v:1985`–`2038`) drives one transfer at a time and freezes the FSM
body (`body_en = 0`) while it runs.

### Measured

`TB_TIMING=1` on straight-line 300-commit streams from `0x80000070`, with
fetch-ahead M1–M3 active (`tests/test_throughput.py` fixtures; reproduce as in
`pipelined-core.md` §1):

| Stream | cycles/commit | Datasheet |
|---|---|---|
| `adc 0` (register op) | **1.00** | `adc` 1 |
| `ldl 0` | **3.25** | `ldl` 2 |
| `ldnl 0` | **3.25** | `ldnl` 2 |
| `stl 0` | **3.49** | `stl` 1 |
| `stnl 0` | **3.49** | `stnl` 2 |
| `ldl`+`adc` | 2.01 | — |
| `stl`+`adc` | 2.01 | — |
| `ldc`+`ldl` | 2.00 | — |

Per-instruction deltas (a throwaway harness stamping the cycle of each
`trace_valid_o`) show the shape behind the averages:

| Instruction | mid-word | word boundary (byte 3) | word average |
|---|---|---|---|
| `ldl` | 3 | 4 | 3.25 |
| `stl` | 3 | 5 | 3.50 |

### The decomposition

A `ldl` in the middle of a word is **three** cycles:

1. `StDecode`: decode `ldl`, compute `a_local`, latch `rd_addr`, `state <=
   StRead` (`t425_core.v:2170`–`2240` and the `4'h7` case).
2. `StRead`, first cycle: `rd_act` is high (`use_rd_addr`,
   `t425_core.v:1562`); the sequencer sees `mem_start`, latches `mem_busy`,
   and asserts `mem_req_o`. `mem_bram` registers the address. `mem_bram.v:92`.
3. `StRead`, second cycle: `mem_ready_i` high; `body_en` computed
   (`t425_core.v:1646`); the body commits `ldl` and emits the trace record.

A `stl` is the same **three** cycles: `StDecode` decodes `stl` and arms the
one-cycle `ram_wr_o` pulse with `ram_waddr_o`/`ram_wdata_o`, `state <= StWrite`;
`StWrite`'s first cycle issues the write (applied by `mem_bram.v:94`); its
second cycle sees ready and commits (`t425_core.v:4343`).

So the transfer itself is 1 cycle (issue→ready), but the core spends a whole
**dedicated request cycle** on it, after decode. That is the structural cost:
`cycles = 1 decode + 1 request + 1 ready`. At a word boundary the next word
must be fetched; the M2 refill hides one of the two fetch cycles for a load
(`ldl` 3→4) but cannot issue on a store decode without dropping the write pulse
(`stl` 3→5).

### Why `memif` forces the extra cycle

The request cannot simply be asserted during `StDecode`. The sequencer treats
any `rd_act`/`wr_act` as *architectural work*: `arch_start` goes high and
`body_en` (`t425_core.v:1645`) goes low, freezing the very body that must run to
commit the decode. The req/ready contract also requires the payload to be held
stable while `mem_req_o` is high (`mem_bram.v:9`), and the arbiter holds a
single grant until ready (`mem_arb.v:17`) so a second transfer can never start
in the same cycle. None of that is wrong for an *external* bus, where the core
must defer to a slow, shared medium; for the core's own RAM it is pure
overhead.

**Key result.** The RAM is already fast; the **arbiter** is already transparent;
only the **core's sequencing** loses the cycle. Coupling the RAM to the core is
worth doing because it lets the core present the address in the decode cycle
without going through `body_en` or the arbiter, not because a coupled port is
intrinsically lower-latency than `memif`.

## 2. Proposed architecture

### Shape

Split the single `memif` backend into a **true dual-port** internal RAM with a
coupled CPU port and an engine port, and leave `memif` as the external bus:

```
        +--------------------------------------------------------------+
        | t425_core                                                    |
        |                                                              |
        |  fetch/load/store  --(cpu_ram_*)-->  [ port A: CPU fast ]    |
        |  engine status/reg --(cpu_eng_*)-->  link engine  (low page) |
        |  core_regs         --(x_addr/x_low)--> core register bank    |
        |                                                              |
        |  external access   --(mem_*)-------> mem_arb (CPU master) ---+--> mem_ext
        +--------------------------------------------------------------+
                                                     ^
   link_engine --(eng_mem_*)--> engine-side decode --+-- internal --> [ port B: engine ]
                                                     +-- external --> mem_arb (engine master)
```

The CPU's internal fetch, loads and stores use a **coupled port A** on the
internal RAM. The engine keeps its existing single `memif` master
(`link_engine.v:566`) but its address is decoded *before* the bus: an internal
user-RAM address goes to **port B**, anything else to the external arbiter.
The reserved low page is unchanged: `#80000000..#8000001C` (link words) and
`#80000020..#8000006F` (core registers) are answered by `link_engine.v:404`
and `core_regs.v` with no bus, and never reach either RAM port.

### The coupled CPU port (interface)

```verilog
// presented by the core in cycle T:
output [31:0] cpu_ram_addr_o;   // word-aligned internal user-RAM address
output        cpu_ram_re_o;     // routed read strobe (ready in T+1)
output        cpu_ram_fre_o;    // fast read strobe (S3): data in T+1, no pending
output        cpu_ram_we_o;     // routed write strobe (ready in T+1)
output        cpu_ram_fwe_o;    // fast write strobe (S2): fire-and-forget
output [3:0]  cpu_ram_be_o;
output [31:0] cpu_ram_wdata_o;
// returned by the RAM:
input  [31:0] cpu_ram_rdata_i;  // valid in T+1 for a read issued in T
input         cpu_ram_ready_i;  // high in T (write) / T+1 (routed read)
```

This is the same 1-cycle BRAM read `mem_bram` already implements; the
difference is *who* asserts the strobe and *when*. The port is decoded in the
core (or in a new `mem_core` with a `MEM_START`/`INT_RAM_WORDS` parameter), so
the core controls the issue cycle directly.

**As built (deviation).** The direct store (S2) fired a fire-and-forget write
strobe (`cpu_ram_fwe_o`) that touches no pending state. The direct load (S3)
needs the same property on the read side, so it uses a distinct
`cpu_ram_fre_o` rather than `cpu_ram_re_o`: `re` asserts the 2-cycle
pending/ready shape, which would both drop the S4 boundary prefetch issued on
the load's ready cycle and let a following fast load hijack the shared port-A
address while a prefetch drains. `fre` latches the word like `re` but occupies
no pending state, leaving port A free the next cycle. The routed `re`/`we`
strobes keep their 2-cycle shape unchanged.

### Cycle semantics

To reach the datasheet, the FSM issues the access **in the decode cycle**:

- **Load (`ldl`/`ldnl`).** `StDecode` computes the effective address, pulses
  `cpu_ram_re_o`, and enters `StRead` (no separate request state). The read is
  registered at the decode clock edge; `cpu_ram_rdata_i` and `ready_i` are
  valid on `StRead`'s first (only) cycle, where the body commits. **`ldl` = 2**
  (decode + 1). The `StRead` body itself is unchanged: only its issue moves
  one cycle earlier.
- **Store (`stl`).** `StDecode` computes the address and data, pulses
  `cpu_ram_we_o`, and **commits in place**, exactly like a single-byte register
  op; the one-cycle `ram_wr_o`/write-channel pulse is emitted in the same
  cycle, so the trace record and write channel are unchanged. **`stl` = 1.**
- **`stnl`.** The datasheet gives 2, so a one-cycle address/commit state is
  kept (or a `waste-1` pad). The point is to *match* 2, not to overshoot to 1.

This is *not* a general read-during-decode: only an instruction whose *entire*
decode is the address computation (the direct register-relative
`ldl`/`ldnl`/`stl`/`stnl` forms) takes the fast path. Routed reads and writes
(`ret`, `lb`, `endp`, `lend`, the channel and timer/scheduler traffic) keep the
present two-cycle path: their datasheet counts are multi-cycle anyway, and
they compute their address only after a prior transfer completes.

### The engine port

Port B keeps the existing 2-cycle `eng_req`/`eng_ready` handshake
(`link_engine.v:566` via `mem_arb`), so the engine FSM, the boot receiver and
the `mem_ready_i`-based cursor advance are untouched. The engine reaches the
internal RAM through port B and the external bus through the arbiter, selected
by its own address decode. `mem_arb` remains the external-bus arbiter (CPU
external master vs engine external master); `tests/test_mem_arb.py` builds and
exercises the module standalone, so it stays green unchanged.

### Arbitration and priority (port A vs port B)

- The CPU never waits for the engine: port A is independent, so a foreground
  access always proceeds. This is the strongest form of the “CPU wins” rule.
- A same-cycle, same-word collision (CPU writes while the engine writes) is
  resolved in the CPU's favour, and the engine's write is **held, not
  dropped**: `cpu_ram_ready_i` for the engine is withheld that cycle and the
  engine retries, so a DMA write can never be lost ([SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425), §5: “DMA does not
  interfere with internal memory cycles”; a grant is never preempted,
  `mem_arb.v:17`).
- In practice the existing **engine-pump protocol** (`t425_core.v:2115`,
  `StEngPump`) already serialises the two masters – the CPU freezes to
  pump the engine – so collision handling is a safeguard rather than the normal
  path.

### Reset, configuration and the load port

- The RAM stays zero-initialised, not reset (`mem_bram.v:72`), so a pre-release
  image load survives `rst_i`, matching the golden loader.
- The sim-only image load port (`load_en_i`) keeps the **highest** priority on
  port A (`t425_top.v:405`), unchanged.
- `boot_hold_i`/`bootfromrom` gating (no CPU access while the boot receiver owns
  RAM, `t425_core.v:1595`) applies to port A as it does to `memif` today.
- A `parameter integer INT_RAM_WORDS` (0 = no user RAM, all internal addresses
  fall through to the external path) is preserved; `DisableIntRAM` (Phase 8)
  maps onto it.

## 3. Expected improvements per op

Datasheet Table 11.9 (IMS T425; internal-memory cycles):

| Op | Opcode | Datasheet | Now | Coupled port | Residual |
|---|---|---|---|---|---|
| `ldc`/`adc`/`add` | 4X/8X | 1 | 1.00 | 1.00 | — |
| `ldl` | 7X | 2 | 3.25 | ~2.0–2.25 | word-boundary fetch |
| `ldnl` | 3X | 2 | 3.25 | ~2.0–2.25 | word-boundary fetch |
| `stl` | DX | 1 | 3.49 | ~1.0–1.5 | word-boundary fetch |
| `stnl` | EX | 2 | 3.49 | ~2.0–2.5 | word-boundary fetch |
| `j` (taken) | 0X | 3 | 3.00 | 3.00 | unchanged (M3) |

Per *access* the target is datasheet-exact (`ldl` 2, `ldnl` 2, `stl` 1,
`stnl` 2). The straight-line stream averages carry a residual because the
successor word must still be fetched at a word boundary and no prefetch can be
issued on a store decode. The fetch-ahead (M1–M3) must be redirected to port A
and re-tuned (§5, S4) to hide that boundary; the table's upper bounds assume it
cannot be hidden for the store case (`stl` +0.5) and can be mostly hidden for
the load case (`ldl` +0.25, the M2 refill already recovered this much). These
are targets, to be measured: the honest claim is “recover the datasheet
per-access count”, not “reach the datasheet stream average”.

## 4. Hazards

| Hazard | Where it bites | Handling |
|---|---|---|
| Engine DMA coherence | engine boot-load / hard-channel `in` writes RAM (including code) invisibly to the CPU | Port B is separate; the CPU port A read is coherent with an engine write that *completed* in an earlier cycle. The prefetch buffer is already invalidated on any engine activity (`t425_core.v:1944`); keep that. A same-cycle collision holds the engine write (never drops it), §2. |
| Read-before-write within a step | `endp`/`lend` read a count, then write it back; the read must see the pre-write value | Fast-path direct `ldl`/`stl` are single-transfer steps. The read+write steps stay on the existing sequencer, which issues read-then-write with `mem_gap` (`t425_core.v:2011`); the coupled port must preserve the same ordering for them (read cycle, then write cycle). `read_after_write.asm` guards it. |
| Reserved low page | `#80000000..#8000006F` must never reach the RAM port | The fast port decode is `addr >= MEM_START` (`#80000070`, `t425_core.v:413`); the low page is `< MEM_START` and is caught first by `is_link_adr`/`is_core_adr` (`t425_core.v:1490`). Unchanged. |
| Self-modifying code | a store writes the word the prefetch holds, or the next instruction fetches it | A store fired in decode is visible to the following decode's read (BRAM write at the decode edge, read address presented the next cycle). Precise prefetch invalidation `wr_hits_pf` (`t425_core.v:1409`) stays. `read_after_write.asm`, `sec_start.asm`. |
| Prefetch interaction (M1–M3) | the prefetch reads internal RAM through port A and can collide with a decode-issued load/store | Port A is single-outstanding: a foreground access has priority and the prefetch waits or is suppressed. `pf_issue` already requires `!rd_act && !wr_act` (`t425_core.v:1395`); with the fast port the decode-issued access must likewise block a same-cycle prefetch, and S4 must re-tune the refill so the load's decode can issue its read when the prefetch is in flight. |
| Arbiter tie rules | CPU must win ties; a granted transfer is never preempted | Port A is independent (CPU always proceeds); port B's ready is withheld on a collision, never preempted mid-transfer. `mem_arb` external arbitration unchanged. `tests/test_mem_arb.py`. |
| Boot hold | the CPU must not touch RAM while the boot receiver loads it | `boot_hold_i` gates port A as it gates `rd_act` today (`t425_core.v:1595`). |
| Image load / reset | a pre-release load must not be erased; the load port has top priority | RAM stays initial-only; `load_en_i` overrides port A. |
| Trace contract | one JSONL record per commit, byte-identical corpus | Timing-only; the store's write channel pulse and trace record are emitted in the decode cycle exactly as `StWrite` emitted them a cycle later. Corpus must diff byte-for-byte. |

## 5. Staged implementation plan

Each stage is independently gate-green (`make smoke`, `make test`,
`make synth-check`, `make lint`) and useful on its own. Status after the S5
implementation session: **S0, S1, S2, S3, S4, S5 DONE.**

- **S0: extract the coupled port, timing-neutral. DONE.** New
  `rtl/t425/memory/mem_core.v` (a true dual-port RAM: port A = the coupled
  `cpu_ram_*` interface, port B = the engine 2-cycle `memif`), wired into
  `t425_top.v` in place of `mem_bram`; the CPU's internal traffic moved off the
  arbiter onto port A while keeping the same request/ready sequencing.
  Added to `CORE_RTL` in the `Makefile`. Gate met: corpus byte-identical,
  `test_throughput.py` unchanged (`ldl` 3.25, `stl` 3.49), synth-check 5/5.
  `tb_boot_serial.cpp` updated for the `mem_core` public array (same instance
  name `bram`). Risk: low. ~200 lines of RTL.
- **S1: engine port split. DONE.** The engine `memif` is decoded in
  `t425_top.v` before the bus: an internal user-RAM address goes to port B,
  anything else to the external arbiter; `mem_arb` is now the external-bus
  arbiter only. The engine write observation (`e_we_o`) is centralised at the
  top. Gate met: `test_mem_arb.py` green, `test_occam_btl` green, corpus
  byte-identical. Risk: low-medium. ~50 lines.
- **S2: stores commit in decode. DONE.** The direct `stl`/`stnl` forms fire
  the coupled write on port A in `StDecode` (`cpu_ram_fwe_o`, a fire-and-forget
  strobe that touches no pending state); `stl` commits in place, `stnl`
  commits in the following `StWrite` body (no RAM transfer there) for the
  datasheet's 2. Gate met: `read_after_write.asm`, `sec_start.asm` and the full
  corpus byte-identical, `stl` ceiling lowered. Measured: `stl` 3.49 -> 1.51
  (`stl`+`adc` 2.00 -> 1.50), `stnl` 3.49 -> 2.53. Risk hit: **the fast store
  must not fire while a prefetch drains port A** (same-cycle request/address
  collision) **or while the link engine is active** (the one-cycle-earlier
  store would overtake an engine DMA write to the same word). `dec_fast_we`
  therefore gates on `!mem_busy` and on the same engine-idle terms as
  `pf_issue`; otherwise the sequencer path serialises. This is what makes the
  Phase 7f `ispy2` network corpus pass. ~120 lines.
- **S3: loads issue in decode. DONE.** The direct `ldl`/`ldnl` forms issue a
  coupled read on port A in `StDecode` and commit in the single `StRead` cycle;
  only the direct forms take the fast path, so routed reads/writes
  (`ret`/`lb`/`endp`/`lend`, channel, timer, scheduler) keep the two-cycle
  sequencer path. Two additions make it work: a dedicated fire-and-forget read
  strobe (`cpu_ram_fre_o`, S3) that latches data without occupying the
  port-A ready/pending state, and `fast_ld_r`, which excludes the fast `StRead`
  from `use_rd_addr` so the body runs (no `rd_act`/`arch_start` freeze) and
  `body_rdata` reads `cpu_ram_rdata_i` directly. **Deviation from the sketch:**
  the note proposed asserting `cpu_ram_re_o`; that cannot compose with S4 (a
  routed `re` sets a 2-cycle pending, so a next-cycle prefetch is dropped and a
  same-cycle fast load hijacks the shared address). Measured `ldl` 3.25 ->
  2.50 (S3 only). Gate met: corpus byte-identical, `read_after_write.asm`,
  `sec_start.asm`, the scheduler/timer corpus pass.
- **S4: re-tune fetch-ahead for port A. DONE.** The M1-M3 prefetch already
  reads internal RAM through port A (S0: `x_int` selects `cpu_ram_re_i`).
  Re-tuning: on a fast load's `StRead` cycle, port A is free again (the decode
  read was fire-and-forget), so a word-boundary load issues the successor-word
  prefetch there (`pf_issue_ld`); the following `StFetch` adopts it
  (`seq_pf_wait`) instead of paying two fresh fetch cycles. This recovers one
  cycle at the boundary: `ldl` 2.50 -> **2.25** (`ldnl` 2.29). The single
  port-A read cannot overlap a load's decode with its successor's fetch, so the
  boundary residual (+0.25; +1 cycle every fourth instruction) is the floor,
  matching the note's “~2.0-2.25”. `tests/test_throughput.py` ceilings lowered:
  `ldl` 3.70 -> 2.60, new `ldnl` fixture at 2.65. Gate met: corpus
  byte-identical, `test_occam_btl` green.
- **S5: dedicated instruction-fetch path. DONE.** The demand `StFetch` read
  and the M1-M3 prefetch move off port A onto a dedicated coupled read port on
  `mem_core`'s second physical port, time-multiplexed with the engine memif
  (engine wins; the engine only starts a transfer on a `step_i` pump, so the
  two never assert together). Port A then serves CPU *data* only. With the
  boundary fetch decoupled, the M2 refill is widened to *any* byte of a load
  (`dec_load_any`), a new refill fires on the fast `stl`/`stnl` decode
  (`dec_store_fast_pf`, excluding a store that targets the prefetched word),
  and a boundary `stl` adopts the prefetched successor (`store_bd_adopt`,
  guarded by `!wr_hits_pf`). **The tested instruction streams reach the listed datasheet
  integer counts from internal RAM, independent of word alignment:** `adc`/`ldc` 1,
  `stl` 1, `ldl` 2, `ldnl` 2, `stnl` 2, taken `j` 3. `tests/test_throughput.py`
  asserts the steady-state integer directly. Gate met: corpus byte-identical,
  all listed hazard tests green, `make synth-check` 4/4, lint 0 warnings.
  **Deviation from the sketch:** the engine-priority mux is kept as written
  (fetch-priority was not needed), but reaching the integer counts also required
  the refill widening and the `stl` boundary adopt. ~200
  lines of RTL.

### S5 measured table (straight-line 300-commit streams; `TB_TIMING=1`)

| Stream | S4 | S5 | Datasheet |
|---|---|---|---|
| `adc 0` / `ldc 5` | 1.00 | **1.00** | 1 |
| `stl 0` | 1.51 | **1.01** | 1 |
| `ldl 0` | 2.25 | **2.00** | 2 |
| `ldnl 0` (self-pointer) | 2.29 | **2.04** | 2 |
| `stnl 0` | 2.55 | **2.04** | 2 |
| taken `j` loop | 3.00 | **3.00** | 3 |
| prefix `ldc 0x1234567` | 7.00 | **7.00** | 7 |

The small absolute residual (e.g. `ldnl` 2.04) is the fixed startup/setup cost;
the N=300->400 steady-state delta is exactly the datasheet integer for every
op, which is what `tests/test_throughput.py` now asserts.

### S3/S4 measured table (straight-line 300-commit streams)

| Stream | S2 | S3 only | S3+S4 | Datasheet |
|---|---|---|---|---|
| `ldl 0` | 3.25 | 2.50 | **2.25** | 2 |
| `ldnl 0` (self-pointer) | 3.28 | 2.29 | **2.29** | 2 |
| `stl 0` | 1.51 | 1.51 | 1.51 | 1 |
| `stnl 0` | 2.53 | 2.55 | 2.55 | 2 |
| `adc 0` | 1.00 | 1.00 | 1.00 | 1 |

The `ldl` residual (+0.25) is the word-boundary successor fetch, which a single
  port-A read cannot overlap with the load; S4 halves it (2.50 -> 2.25) by issuing
the successor prefetch on the load's `StRead` cycle. The per-*access* count is
datasheet-exact (`ldl` 2, `ldnl` 2); only the straight-line average carries the
boundary residual.

### S2 measured table (straight-line 300-commit streams)

| Stream | cycles/commit before | after | Datasheet |
|---|---|---|---|
| `stl 0` | 3.49 | **1.51** | 1 |
| `stnl 0` | 3.49 | **2.53** | 2 |
| `stl`+`adc` | 2.00 | **1.50** | - |
| `ldl 0` | 3.25 | 3.25 | 2 |
| `ldnl 0` | 3.27 | 3.27 | 2 |
| `adc 0` | 1.00 | 1.00 | 1 |

The `stl` residual (+0.5) is the word-boundary fetch; `stnl`'s (+0.53) is the
one-cycle `StWrite` commit plus the boundary fetch. S4 addresses the boundary.


## 6. Risk, effort and recommendation

**One-cycle BRAM CPU port.** A synchronous BRAM has exactly the
1-cycle read latency the datasheet's `ldl` = 2 (decode + 1) needs. Async-read
**LUTRAM** is not required and would be wrong: it would collapse `ldl` to 1
unless a pad were added. The project deliberately uses BRAM and targets a
Cyclone II EP2C5; an M4K block is a native true dual-port, so adding the engine
port costs no extra block: the 4KB array is the same 8 M4K blocks either way.
The proposal expected the fast port to widen the decode/mux slightly with
little change in area; this is an estimate, not a board implementation result.

**Two shapes.** (A) a dedicated `mem_core` with the coupled CPU port beside the
engine port (recommended: cleanest decode, keeps `memif` external-only for
Phase 8); (B) keep `mem_bram` and bolt a coupled CPU port onto it (smaller
diff, but two addressing paths into one array). (A) is preferred.

**Effort.** S0–S4 together are roughly **400–600 lines** of RTL across
`mem_core.v`, `t425_core.v` and `t425_top.v`, plus re-baselined throughput
ceilings and a documented assessment: on the order of **two to four focused sessions**.
The dominant risk is S3 (issue-in-decode) because the single-outstanding
sequencer and `body_en` are load-bearing for the low-page register bank, the
scheduler and the channel paths; the corpus catches correctness breakage but,
as `pipelined-core.md` §5 notes, it cannot see a timing regression, so S0's
throughput pin and the per-stage ceilings are what keep the work honest.

**Original scheduling recommendation.** Phase 8 is the external bus (`mem_t425bus`),
`mem_rom`, BootFromROM and board bring-up: the critical path, and the point at
which `memif` genuinely becomes the external bus. This note's external side is
exactly that architecture, so the two fit naturally. But the internal-coupling
work has **no correctness benefit** and the clone already beats the datasheet's
*sustained* throughput (~2.08 cycles/instruction); only the peak load/store
ops lag. My recommendation:

- Do **S0 (timing-neutral extraction) before Phase 8** if a small slot exists:
  it simplifies Phase 8's `memif` story by making `memif` external-only, at no
  timing risk.
- Treat **S2–S4 as a standalone performance phase** and schedule it after Phase
  8, *unless* a compiler or benchmark requirement makes peak load/store
  throughput urgent. There is no functional urgency today.

**Recommendation.** Build S0 now-at-convenience, then defer S2–S4 until either
Phase 8 lands or a peak-throughput requirement appears. If pursued, do it in
the staged order above, never skipping S0's throughput pin, and keep the
external `memif` interface frozen so Phase 8 can proceed in parallel.

## Sources

The RTL pointers describe the pre-coupling baseline analysed in sections 1–4.
Their line numbers are historical; use the named symbols in later revisions.
The implemented coupled RAM is in `rtl/t425/memory/mem_core.v`.

- `rtl/t425/memory/mem_bram.v`, `mem_arb.v`, `mem_ext.v`, `core_regs.v`: the
  baseline backend, arbiter, external stub and register bank.
- `rtl/t425/wrappers/t425_top.v:143`–`152`, `:401`–`428`: internal/external decode and
  the `mem_bram`/`mem_ext` wiring.
- `rtl/t425/core/t425_core.v:1562`, `:1594`–`1649`: `use_rd_addr`, `rd_act`/
  `wr_act`, `mem_start`, `read_phase`/`write_phase`, `body_en`.
- `rtl/t425/core/t425_core.v:1985`–`2038`: the single-outstanding memory sequencer.
- `rtl/t425/core/t425_core.v:3069` (`StRead`), `:4343` (`StWrite`): the memory-op
  commit sites; `:1280`–`1421`: the M1–M3 prefetch and precise invalidation.
- `rtl/t425/links/link_engine.v:399`–`411`, `:566`: the engine `memif` and its
  low-page decode.
- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425) §5 (EMI; internal access reflects the address, strobes inactive)
  and Table 11.9 (function-code cycles: `ldl` 2, `ldnl` 2, `stl` 1, `stnl` 2).
  See [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425).
- `tests/test_throughput.py`; `tests/asm/read_after_write.asm`;
  `docs/design/pipelined-core.md`: house style and the fetch-ahead context.
