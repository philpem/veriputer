# Pipelining the T425 core: fetch-ahead and the 2-cycle fetch floor

This historical page records the fetch-ahead performance design. It analyses where the
core's cycles actually go, proposes an
overlapped-fetch architecture, works through the hazards, and stages the change
so each step preserves the trace-diff corpus. Sections 1–4 and 7 retain the
original baseline and proposal. Sections 5–6 record implementation decisions
and M0–M5 results. These historical figures predate the coupled RAM and
dedicated fetch port described in [Internal memory path](internal-memory-path.md);
they do not describe current throughput.

the initial measured rate (2.43 cycles/commit) is dominated by
a fixed startup/shutdown cost on a seven-instruction program. Steady-state
throughput for straight-line register ops is **1.5 cycles/commit**, not 2.43,
and the whole gap to the datasheet's 1-cycle peak is the **non-overlapped
2-cycle block-RAM fetch**. A background fetch-ahead buffer that hides that
fetch is enough to reach the peak. The deeper three-stage pipeline the title
implies is not needed for the target, and is not worth building.

## 1. What the core does per instruction today

The core is a single FSM (`rtl/t425/core/t425_core.v`, states at
`t425_core.v:247`..`t425_core.v:381`). There is no pipeline: fetch, decode and
execute are disjoint steps, and one instruction occupies the machine at a time.

The relevant structure:

- **Fetch** (`StFetch`, `t425_core.v:1839`) issues a read through the memory
  sequencer (`rd_act` at `t425_core.v:1430`, `mem_start` at
  `t425_core.v:1437`), then captures the word into `ireg`/`ibase`/`ibyte` on
  the cycle the backend asserts ready.
- **Decode** (`StDecode`, `t425_core.v:1869`) consumes one byte per cycle at
  `ibyte`, accumulating prefixes (`pfix`/`nfix`, `t425_core.v:1940`), and for an
  execute byte either commits a single-cycle op in the same cycle (through the
  shared secondary path, `t425_core.v:2775`) or hands off to an exec state
  (`StRead`, `StWrite`, `StCallw`, `StDiv`, `StMul`, `StMove`, the scheduler and
  timer families).
- **Word boundary**: when `ibyte` wraps past 3, the commit site sets
  `fetch_addr <= ibase + 4` and `state <= StFetch`. This pattern is repeated at
  roughly 45 commit sites in the FSM.
- **Memory sequencer** (`t425_core.v:1797`..`t425_core.v:1829`): exactly one
  transfer is outstanding; while it runs, `body_en` is low
  (`t425_core.v:1476`) so the FSM body is frozen.
- **Backend** (`rtl/t425/memory/mem_bram.v:84`): a request is registered on the cycle
  `mem_req_i` rises and `mem_ready_o` asserts **the following cycle** with the
  data. It is a 2-cycle req→ready shape.

So for a one-byte register op the machine spends one cycle in `StDecode`
(the commit) and, amortised across the four bytes of a word, two cycles in
`StFetch` every four instructions. A foreground memory access (`ldl`, `stl`)
adds its own 2-cycle transfer in `StRead`/`StWrite`.

### Measured timeline

Reproduce with:

```
python3 scripts/run_sim.py --top t425_top --build-only
PYTHONPATH=tools python3 tools/tpasm.py <prog>.asm -o <prog>.bin -l <prog>.lst
TB_TIMING=1 ./obj_dir_t425_top/t425_top_sim --mem-load <prog>.bin \
    --mem-base 0x80000070 --max-instructions N --max-cycles M --trace-out t.jsonl
```

`TB_TIMING=1` prints `COMMITS <n> cycles <c> (<c/n> cycles/commit)`
(`tb/tb_t425.cpp:271`). Steady-state figures below use long straight-line
programs, so the fixed startup/shutdown is amortised away.

| Class | Example | Measured cycles/commit | Cycles accounted for |
|---|---|---|---|
| Register op, 1 byte | `add`, `adc 0`, `ldc`, `ldlp`, `ajw 0` | **1.50–1.53** | 1 decode + 0.5 fetch |
| Two-byte reg op | `ldc 256` (pfix+op) | 4.51 | 2 decode + 0.5 fetch + word-boundary bubble |
| Memory read | `ldl 0` ×128 | **3.48** | 1 decode + 2 read |
| Memory write | `stl 0` ×128 | **3.48** | 1 decode + 2 write |
| Taken branch | `nfix 0; j -2` | **4.00** | 2 decode + 2 fetch |
| Prefix chain | `ldc 0x1234567` (8 bytes) | 10.47 | 8 decode + 4 fetch |
| `mul` | 2×`ldc` + `mul` | mul ≈ 35–37 | `StMul` ≈ 34 (`t425_mul.v:10`) |
| `div` | 2×`ldc` + `div` | div ≈ 64–70 (pre-M5) | `StDiv` ≈ 64; **M5: 32** |
| Initial short program | `ldc/add ×3, stopp` (7 commits) | **2.43** | 1.5×7 + ≈6.5 fixed |

The model behind the table is simply

```
cycles ≈ (bytes decoded, 1/byte) + (2 per word fetched, not overlapped)
         + (2 per foreground memory access) + fixed startup/shutdown
```

### The 2.43 figure, corrected

The initial short program is seven committed instructions in 17 cycles. Six of those 17
cycles are fixed cost, not throughput: the first fetch, the second word fetch
(the program spans two words), and the scheduler shutdown after `stopp`
(`StSnp` → idle → `StHalt`, `t425_core.v:4186`). A 1025-commit run converges to
1.50 cycles/commit; the difference is entirely the fixed 4–6 cycles.

This matters for the plan: the core is **1.5× off the datasheet peak**, not
2.43×, and the datasheet's own *sustained* figure (12 MIPS at 25MHz, page 3 of
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)) is about 2.08 cycles/instruction. This register-only benchmark runs faster than the
datasheet's quoted sustained average; it does not compare equivalent workloads. The work
below targets the **peak** (1
cycle/register op), which is the right ambition but must be labelled as peak.

## 2. Where the cycles go, structurally

The 1.5 cycles for a register op split cleanly:

- **1 cycle** is the decode/execute/commit cycle necessary to retire one
  instruction. This is already at the datasheet rate: the datasheet's Table
  11.9 gives `ldc` = 1, `adc` = 1 and Table 11.11 gives `add` = 1. We match the
  per-op count.
- **0.5 cycle** is the 2-cycle block-RAM fetch amortised over four one-byte
  instructions. This is pure overhead: the datasheet hides fetch entirely.

The fetch is *serialised*: `StFetch` freezes the FSM for
two cycles, so no decode happens while the word arrives. Hiding it removes the
whole 0.5 and yields 1.0 cycles/register op, the datasheet peak. Nothing else
in the register-op path needs to change.

The foreground memory ops (`ldl`/`stl`) and the multi-cycle units are a
separate story: their extra cycles are the access/execution itself, not fetch,
and are only partly reducible. Section 6 times those out.

## 3. Proposed architecture

### Option A: fetch-ahead buffer (recommended)

Keep the existing FSM, module boundary and trace contract. Add a **background
prefetch** of the sequential next word that overlaps with decode/execute:

- A one-entry buffer `{pf_valid, pf_word, pf_addr}` for the word at `ibase+4`.
- When decode enters a new word, the sequencer issues a background read of
  `ibase+4`. The transfer shares the existing single-outstanding sequencer and
  `mem_arb` CPU port (so link-DMA ordering is unchanged), but it **must not
  gate `body_en`**: it is a speculative read that the architectural path does
  not wait on.
- When `ibyte` wraps past 3 and `pf_valid && pf_addr == ibase+4`, the core
  adopts the buffered word and stays in `StDecode` instead of taking two
  `StFetch` cycles. On any other boundary (branch taken, prefetch invalid or
  mismatched) it falls back to the present `StFetch` path.
- Invalidate `pf_valid` on: any control transfer (`j`/`cj` taken, `call`,
  `gcall`, `ret`, `lend`, `gajw`, `endp` loop-back, `startp`/`runp`/`stopp`
  deschedule, `StSnp`), any CPU store (`stl`/`stnl`/`sb`, and the scheduler and
  channel writes), and reset/`start`/`analyse` halt/`StError`.

Mechanically this is: new registers, a background-request arm in the
sequencer, and centralising the ~45 `state <= StFetch` word-boundary sites
behind one helper wire (`word_boundary_ready`). It touches only the fetch path;
decode and execute are untouched.

**Expected result:** register-op streams 1.5 → ~1.0 cycles/commit (datasheet
peak). Prefix chains 10.47 → ~8 (datasheet's `1 + one per prefix`).

### Option B: three-stage instruction pipeline (considered, not recommended)

Split decode from execute into separate stages with the register stack and
`wptr` read in one stage and written in the next, keeping a fetch stage ahead.
This is a conventional instruction pipeline. It buys no additional throughput
over Option A for the register-op stream (Option A already reaches 1.0), but it forces a new
class of problems that Option A avoids entirely: RAW/WAW hazards on A/B/C/Oreg
(needing bypass or stalls), a register-file read/write port split, re-deriving
the ~100-state FSM into pipelined form, and re-checking every descheduling
point. The single-outstanding memory sequencer, the low-page register bank with
no ready handshake (`core_regs.v`), and the trace's one-record-per-commit rule
all make the second stage awkward for little gain.

Option B only pays off if a future requirement needs **more than 1 IPC** or the
exact Inmos microarchitecture. Neither is on the table.

### Recommendation

**Build Option A.** It meets the stated target, preserves the
existing design's structure and has the lowest expected risk. Put it behind a
parameter during bring-up (see section 4) so the untimed path remains available, then leave the parameter at
its proven default.

## 4. Hazards and how each is handled

The column “A” is the fetch-ahead buffer; “B” is the three-stage pipeline. “A”
being hazard-free in a row is the point: the only stage Option A adds touches
memory, never architectural state.

| Hazard | Where it bites | Option A | Option B |
|---|---|---|---|
| A/B/C/Oreg read-after-write | decode reads a register the previous instruction wrote; A/Wptr too | **None.** Decode and execute remain the same cycle, so there is no cross-stage register hazard. | Must bypass or stall; the register file needs a read and a write port in adjacent stages. |
| Memory read-before-write within a step | a step that reads and writes the same address must see the pre-write value | Preserved: the sequencer already issues read first and inserts `mem_gap` (`t425_core.v:1810`). Background prefetch is read-only and never arms a write. | Same sequencing must be re-imposed across stages. |
| Single outstanding transfer | two requests cannot be in flight | Prefetch only issues when the bus is idle; a foreground `StRead`/`StWrite` simply waits 0–1 cycles for it to drain. `body_en` must exclude the prefetch. | Same, plus stage-conflict stalls. |
| Multi-cycle units (`mul`/`div`/`move`/`move2d`) | the unit occupies the FSM | Prefetch may fill during `StMul`/`StDiv` (no memory use) and is dropped during `StMove`/`StM2dCopy` (they use the bus). No interlock needed beyond the existing busy flags, because decode does not proceed until the unit commits. | The pipeline must stall fetch/decode while the unit runs, or drain it. |
| Deschedule/scheduler ops | `j`/`lend`/`endp`/`startp`/`runp`/`stopp` redirect or switch process | Prefetch invalidated on every control transfer and on `StSnp`; switching is invisible in the trace. | Same invalidation, plus flushing the wrong-path stages. |
| Self-modifying code | a store writes the word the prefetch holds | Precise invalidation (M2) compares the store address against `pf_addr`; the conservative M1 invalidates on *any* store. `tests/asm/read_after_write.asm` guards it. | Must snoop stores against in-flight fetch addresses. |
| Branch/jump fetch bubble | a taken branch must fetch its target | M3 prefetches the target word in decode and adopts it on the ready cycle, so the taken `j` self-fixture is 3 from 4 (datasheet 3). `call` is not prefetched (its decode arms a write and its redirect cycle is a write-completion cycle); see §6/M3 deviation 2. | Same bubble. |
| Prefix across a word boundary | `pfix` at byte 3 needs the next word mid-instruction | Handled exactly as today (`t425_core.v:1943`); with fetch-ahead the boundary word is usually already buffered. | Same. |
| `wptr` / instruction-byte fetch coupling | wptr changes might disturb fetch | None: instruction fetch uses `fetch_addr`/`fetch_ibyte`, independent of `wptr`. | None. |
| Timer/analyse/error/reset flush | stale fetch after a flush | `pf_valid` cleared on reset, `StStart`, `analyse_halt_r`, `error_halt_r`, `StError`. | Flush every stage. |
| Engine DMA / `mem_arb` contention | prefetch adds CPU bus traffic against link DMA | CPU already wins arbitration (`mem_arb.v:73`); prefetch is another CPU request. Must keep `tests/test_mem_arb.py` green (CPU-wins-on-tie). | Same. |
| Low-page register reads (no ready) | `core_regs` answers with no handshake | Prefetch never targets the low page: code lives at `MemStart+`, and the prefetch address is masked into the RAM window. | Same. |

Worst-case throughput: a taken two-byte branch stays ~4 cycles (datasheet 3);
with M2 the foreground memory-op figures are `ldl` 3.25, `stl` 3.50 (the note's
earlier “~3.5 until M2” is superseded: see §6/M2). The
register-op peak improves to ~1.0. Nothing in Option A makes any instruction
slower than today.

## 5. Corpus safety

The trace contract is one JSONL record per committed instruction, with
`{pc,fn,op,A,B,C,Wptr,writes}`, and it is cycle-agnostic
(`AGENTS.md`; `t425_core.v:44`). A change that alters only timing cannot change
the trace, provided the *observable order* is preserved. The places where
overlapping fetch could leak into the trace, and how each is kept:

- **One record per commit.** The prefetch path emits no `trace_valid_o` and no
  register writes; only the existing `StDecode`/exec commit sites do. The
  record count is unchanged.
- **`writes` array ordering.** Background prefetch never arms `wr_valid_o` or
  `ram_wr_o`. Foreground writes keep their exact per-record ordering because
  the prefetch does not reorder decode or execute.
- **Write visibility to a later fetch.** This is the one genuine risk
  (self-modifying code): a prefetched word must not be adopted after a store to
  the same address. Invalidation on store (M1 conservative, M2 precise) closes
  it. `read_after_write.asm` and `sec_start.asm` are the discriminators.
- **Scheduler descheduling points.** `stopp`/`endp`/`lend` raise `GotoSNP`,
  which is checked at `StFetch`/`StDecode` (`t425_core.v:1858`,
  `t425_core.v:1881`). Prefetch is invalidated on `StSnp`; a switch remains
  invisible, as now.
- **`pc` provenance.** The commit sets `trace_pc_o <= insn_first ? pc_now :
  insn_pc`, and `insn_pc` is latched when `insn_first` is high
  (`t425_core.v:1934`). Adopting a buffered word must preserve `ibase`/`ibyte`
  exactly, so this bookkeeping needs the most care in M1, but it changes
  neither ordering nor values.

**Fetch-ahead selection.** The plan originally proposed a
`parameter integer FETCH_AHEAD = 0|1`. On implementation the buffer proved
small (three registers plus a handful of control wires, no synthesis penalty
worth a gate), so it is **built unconditionally** rather than behind a
parameter: the trade-off a parameter would buy (an elaboration-time fallback) is not
worth the extra branch. Correctness is still guarded the same way: the corpus
must produce byte-identical traces with the buffer present (run against the
previous revision), and the `TB_TIMING` regression (M0) catches any throughput
change, since the trace itself is cycle-agnostic.

## 6. Staging

Each milestone is independently gate-green (`make smoke`, `make test`,
`make synth-check`, `make lint`) and is useful on its own.

- **M0: pin the baseline (harness only).** Turn the ad-hoc `TB_TIMING` runs
  into a checked regression: a small set of `.asm` fixtures (register op, read,
  write, taken branch, prefix chain, `mul`, `div`) with recorded
  cycles/commit bounds. This is the only way to *see* a throughput regression,
  since the trace cannot. Gate: `make smoke`. Risk: none.
- **M1: background fetch-ahead, conservative invalidation (the win).**
  One-entry `pf_*` buffer, background request, centralised word-boundary swap,
  invalidate on any control transfer and any store. Expected: register-op
  streams **1.5 → ~1.0**; prefix chains **10.47 → ~8**. Risk: medium-low. The
  ~45 word-boundary commit sites must be centralised without disturbing
  `insn_first`/`insn_pc`; a missed invalidation is caught by the corpus.
- **M2: precise store invalidation + refill across memory ops (DONE).**
  Compare the store address against `pf_addr` instead of dropping on every
  store, and keep the buffer live across `ldl`/`stl`. **Measured:** `ldl` streams
  **3.50 → 3.25**; `ldc`+`ldl` **2.50 → 2.00**; `stl`+register **2.76 → 2.01**;
  register/`stl`/branch/prefix unchanged. Risk: medium, due to self-modifying-code
  correctness, guarded by `read_after_write.asm`.
  **Deviation:** the note predicted
  `ldl`/`stl` → ~2.5. That is not reachable with Option A. A pure-`ldl` word is
  4 reads (8 bus cycles) + 1 fetch (2) = 10 bus cycles, but the FSM decodes only
  outside a memory state, so four decode cycles are bus-idle and the word costs
  14; the refill recovers one (the prefetch ready cycle doubles as the read
  start) → 13/4 = 3.25. The 2.5 figure (10/4) assumes decode overlaps the bus,
  which needs the Option-B pipeline. A pure-`stl` word has no free bus cycle at
  all (the write is a one-cycle pulse armed at the store decode; a prefetch then
  would drop it), so `stl` stays 3.50; store streams improve only when a
  non-store instruction issues the prefetch and the precise rule keeps it live.
- **M3: branch-target prefetch (DONE).** `j`, taken `cj` and `gcall` compute
  their target in decode; the core prefetches the target word through the same
  `mem_pf`/`pf_*` machinery and adopts it on the prefetch's ready cycle, hiding
  the taken-branch bubble. **Measured:** the two-byte self-branch
  `nfix 0; j -2` (the M0 fixture, `loop: j loop`) **4.00 → 3.00**; the
  single-byte forms reach 2.00–3.00 (a same-word target costs one decode plus
  the adoption cycle). `call` is **not** prefetched (see the deviation below).
  Risk: medium; handled; the corpus is byte-identical (timing only).
  **Deviations (recorded):**
  1. **A look-ahead suppression of the sequential prefetch was required.** The
     self-branch's preceding byte (the `nfix`) issues the ordinary sequential
     prefetch of `ibase+4`, which then occupies the single memory port on the
     cycle the branch opcode decodes: exactly the cycle the target prefetch
     needs. The decode therefore skips the sequential prefetch whenever the
     remainder of the current word contains a control-transfer opcode
     (`j`/`cj`/`call`/`gcall`). This is always safe (a skipped speculative read
     changes only timing) and costs nothing on straight-line or prefix code,
     which contains no transfer opcodes.
  2. **`call` is not branch-prefetched.** Its decode arms the first of four
     pushes, so a prefetch issued then would be mis-serviced as the write; its redirect cycle
     is always the last push's
     write-completion cycle, so no free port cycle exists to issue a target
     read. The design note's `call 7 → ~6` is therefore **not** reached; the
     `call`/`ret` loop does improve (`8.02 → 7.67`) because the `j` beside it
     in the loop improves. A call-target prefetch would need the target read
     overlapped with the last push, which the single-outstanding sequencer
     cannot do.
  3. **`gcall` targets A**; a target word equal to the current `ibase` is still
     prefetched (a valid RAM read) rather than adopted from `ireg`, so the
     mechanism stays uniform: this is why the single-byte `j -1` form is not
     faster than 3.00 in the general case but the target-skips-a-prefix form
     reaches 2.00.
- **M4: deeper pipeline (deferred).** Only if a >1 IPC requirement appears.
  Not needed for the datasheet peak.
- **M5: faster division (DONE).** Replaced `t425_div` with the recovered
  32-step non-restoring divider behind the existing request/done interface.
  **Measured:** the unit is **64 → 32 cycles**; a `div`/
  `rem`/`ldiv` instruction drops by exactly **32 cycles** (fixtures: `div`
  15598 → 9198, `ldiv` 16548 → 10148 total sim cycles for 200 ops), i.e.
  ~68 → ~37 instruction cycles, meeting the datasheet's div/rem 39/37.
  Outputs are bit-identical to the old restoring unit for every valid input
  (verified by a 600k-case direct Verilator unit test plus a Python model
  cross-check); the error paths (divisor 0, ldiv C≥A) are unchanged
  architecturally. Risk: medium; the golden model is the reference, and the
  interface was already abstracted.

Historical order: M1 was implemented first. It captures essentially the entire stated
target; M2 (done) recovers
the memory-op streams that a non-store instruction can prefetch across, M3 (done)
hides the taken-branch target fetch bar `call`, and M5 is orthogonal. The
`ldl`/`stl` floor Option A can reach is ~3.25/3.50; going below it needs the
Option-B pipeline.

## 7. Feasibility, effort and risk

**Peak throughput.** The peak (1 cycle per register op) is
realistic, because the per-op decode is already 1 cycle and the only budget item
is the hideable fetch. The register-only benchmark is faster than the quoted sustained rate
(12 MIPS at 25MHz, ~2.08 cycles/instruction), but uses a different workload. Copying Inmos's exact
microarchitecture is **not** required and not advised: a three-stage pipeline
would add real hazard machinery for no throughput gain over fetch-ahead.

**Effort (rough):**

- M0: <100 lines of Python; part of a session.
- M1: ~150–250 lines changed in `t425_core.v` – new registers, a background arm
  in the sequencer, and mechanical edits to the ~45 boundary sites – plus
  debugging `insn_pc`/`ibase` bookkeeping. One to two sessions.
- M2: ~50–100 lines. Half a session to a session.
- M3: ~50–100 lines. Half a session.
- M5: ~200 lines in `t425_div.v` plus golden cross-checks. One session.

**Biggest unknowns:**

- Centralising the hard-coded `state <= StFetch` boundaries is the dominant
  risk. A missed site is not a correctness bug in the trace sense (the fetch
  still works, just unhidden), but a mis-set `ibase`/`ibyte` is. This is why
  M1 must start from the word-boundary bookkeeping, not from the buffer.
- Keeping the background request out of `body_en` and out of the foreground
  busy flags, without disturbing `tests/test_mem_arb.py` and the `StEngPump`
  corpus quiescence.
- The low-page register bank's lack of a ready handshake means the prefetch
  must never target `#80000000..#8000006F`; the address mask must guarantee
  that.

**Risk is bounded by the gate.** Because timing is invisible to the trace, the
corpus catches only correctness breakage, so M0's throughput regression is what
keeps M1 honest. Compare the corpus against the pre-fetch-ahead revision and require
identical traces; the current buffer is unconditional.

**Original recommendation.** Proceed with M0 then M1. Stop there
for the stated target. Treat M2/M3 as follow-ups and M5 as an independent
performance track. Do not build the full pipeline.

**Status at the end of this design note.** M0, M1, M2, M3 and M5 were
implemented and passed the gates.
M0+M1 are committed at `8688035`; M2 at `9d5270c`; M3 at `6945273`; M5 was implemented
at that checkpoint; its divider is now tracked in
`rtl/t425/arithmetic/t425_div.v`. M4 (full pipeline) remains deferred; it is the only way to push
`ldl`/`stl` below the ~3.25/3.50 Option-A floor.

## Sources

RTL line numbers in this note describe its historical baseline. Use the named
files and signals in later revisions; sections 5–6 distinguish the subsequent
implementation milestones.

- `rtl/t425/core/t425_core.v`: FSM, sequencer, commit sites.
- `rtl/t425/memory/mem_bram.v`, `mem_arb.v`, `mem_ext.v`, `core_regs.v`: the 2-cycle
  backend and the shared port.
- `tb/tb_t425.cpp:271`: the `TB_TIMING` diagnostic.
- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425) tables 11.9/11.11/11.21; page 3 (25 MIPS peak, 12 MIPS sustained).
  See [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425).
- [Brüstle (n.d.)](../reference.md#inmos-t414-microcode): the reference microcode semantics.
- `docs/design/phase3-scheduler.md`: house style for design notes.
