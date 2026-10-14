# A faithful single-port internal memory path: fetch scheduled by the core

This page specifies the faithful alternative to the committed S5 fetch path
(commit `7147164`). It is a design note, not an implementation; no RTL changes
accompany it. It follows `docs/design/internal-memory-path.md` (the coupled-port
work, S0–S5) and `docs/design/pipelined-core.md` (fetch-ahead, M0–M5), and it
assumes both. Sections 1–6 retain the original analysis and proposal.
[Crux resolution](#crux-resolution) records a later assessment that favours
one shared access per processor cycle with moderate confidence; it supersedes
the earlier claim that the evidence cannot distinguish the two readings.
The single-port alternatives remain proposals. The current
`tests/test_throughput.py` labels the pure-store integers as S5 model rates,
so the later recommendation to qualify the silicon claim has been applied
to that test without changing the fetch architecture.

The T425 datasheet documents a full-speed internal RAM and an
overlapped instruction fetch, and S5 reproduces the datasheet's cycle counts
exactly, but it does so with a **second physical RAM port dedicated to fetch**,
time-muxed with the idle link engine, rather than with a fetch the core
*schedules* on one coupled port. This note works out what the faithful
single-port scheduling looks like, shows that it keeps the datasheet integers
only if the internal RAM serves more than one access per processor cycle, states
plainly that the reference corpus does not settle that question, and recommends
documenting S5 as an equivalent approximation rather than reworking the fetch
path for structural fidelity alone.

## 1 The two documented properties, and where S5 stands

### 1.1 Full-speed, transparent internal RAM

The T425 contains 4KB of internal static RAM. Each access takes one
`ProcClockOut` processor cycle ([SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425), §4).
During internal accesses, the external address/data pins reflect the internal
word address and read/write direction; `MemnotRfD1` stays high and the control
strobes stay inactive (§5). This address reflection is not an external memory
transaction.

S5 preserves the one-cycle internal access and avoids external requests.
It does not reproduce the address reflection on the physical pins, as explained
in [the external bus design](phase8-mem-bus.md#25-internal-memory-cycles-the-reflection).

- The coupled CPU data port (`cpu_ram_*`) and the fetch port (`fetch_ram_*`) are
  both one-cycle reads/writes with no req/ready handshake on the fast paths. The
  fast store fires `cpu_ram_fwe_o` fire-and-forget and commits in `StDecode`; the
  fast load fires `cpu_ram_fre_o` and commits in the single `StRead` cycle
  (`t425_core.v:1878`–`1891`, `mem_core.v:192`–`210`).
- `mem_req_o` is external-only: it is gated by `!x_int`, so an internal access
  never drives the arbiter or the external bus (`t425_core.v:1869`,
  `t425_top.v:158`–`166`).

### 1.2 Overlapped fetch via the “prefetch mechanism”

The compiler writer’s guide recommends placing workspace in on-chip RAM
before code: internal RAM gives one-cycle data access, while prefetch reduces
the visible delay for code fetching ([Inmos (1988)](../reference.md#inmos-compiler-guide),
§11.1). This describes overlap between fetch and execution.

The T805 internal-datapath figure shows the same thing structurally: a separate
**instruction streamer** with its own *instruction ptr* and *operand reg*, and an
address-register block containing an **instruction fetch addr** beside the
channel and data addresses ([SGS-Thomson Microelectronics
(1996b)](../reference.md#sgs-thomson-t805)). The code fetch runs ahead
of execution so that only the *data* access is “visible” in the cycle count.

S5 overlaps the fetch, but not this way. It gives the fetch its **own physical
RAM port**, time-multiplexed with the engine memif (`mem_core.v:83`–`93`,
`147`–`160`; `t425_core.v:184`–`187`, `1706`, `1759`). The core issues the demand
`StFetch` read and the speculative prefetch on that port, so fetch and data never
contend. The overlap is therefore achieved *structurally* (a dedicated parallel
port) rather than by the core *scheduling* the fetch into a cycle of its one
coupled port.

**Summary of S5's fidelity.**

| Property | Datasheet | S5 |
|---|---|---|
| Internal access is 1 cycle, no handshake | yes | **faithful**: coupled full-speed data port, fast store/load strobes |
| Internal access leaves the external bus idle | yes | **faithful**: `mem_req_o` gated to `!x_int` |
| Fetch overlapped by the prefetch mechanism | yes | **approximated**: a second physical RAM port, not a core-scheduled fetch slot |
| Datasheet per-op cycle counts | `ldl` 2, `stl` 1, … | **exact** (S5, `tests/test_throughput.py`) |

## 2 The crux: does the internal RAM serve one access per processor cycle or more?

The faithful design hinges on a question the reference corpus does not answer
directly: **how many internal RAM accesses does one processor cycle afford?**

The datasheet's own numbers make the question sharp. `stl` is one byte, so four
`stl` occupy one instruction word, and the datasheet says `stl` takes **one**
cycle (Table 11.9,
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)). Four stores
therefore retire in
four cycles. Each needs a data word-write, and the four-byte word needs one fetch
read: five RAM accesses in four processor cycles.

The arithmetic for the three one-byte instruction classes:

| Stream | Instructions per word | Cycles at datasheet | RAM data accesses | RAM fetch accesses | Accesses/cycle required |
|---|---|---|---|---|---|
| `adc` (register) | 4 | 4 | 0 | 1 | 0.25 |
| `ldl` (load) | 4 | 8 (`ldl` = 2) | 4 | 1 | 0.63 |
| `stl` (store) | 4 | 4 (`stl` = 1) | 4 | 1 | **1.25** |

Register and load streams fit comfortably inside one access per cycle: the RAM is
idle for three of the register-op cycles and one of each load's two, so the fetch
slots into spare bandwidth. **Only the back-to-back store stream exceeds one
access per processor cycle.** That is the whole crux, and it has exactly two
readings.

### Reading (a): the RAM serves more than one access per cycle

The real internal RAM completes an access in less than a processor cycle, so the
fetch and a data access coexist in one cycle. This is consistent with the
datasheet's own clocking: `ProcClockOut` is “one internal microcode cycle time”
and `Tm` is “exactly half the period of one ProcClockOut cycle” (T425 datasheet
§5, [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)), and “high
frequency internal clocks are derived
from ClockIn” ([SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)):
the internal array may well run at two or
more phases per microcode cycle. Under (a), `stl` = 1 is a genuine *sustained*
throughput, and the prefetch mechanism is “free” because the fetch has its own
access slot.

### Reading (b): the RAM serves one access per cycle

The internal array is strictly single-access-per-cycle; the datasheet's per-op
figures are the cycles “taken by an instruction **executing** in internal memory”
(§11.1.3, [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)), that
is, the *execution* latency with the
stream already prefetched, not a bandwidth guarantee that includes the fetch. The
T805 datapath figure supports this literal reading: one 4 Kbyte RAM block with one
address bus and one `Dbus I/F`, shared by the streamer and the data path
([SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805)). Under (b), a
pure store stream cannot sustain `stl` =
1: the fetch must steal a cycle every four instructions, so `stl` sustains
**1.25** cycles/instruction, and the datasheet's “1” is the execution cycle with
the fetch hidden in spare bandwidth that a store stream does not have.

### What the evidence settles, and what it does not

It does **not** settle the question. The decisive sentence – “each internal
memory access takes one processor cycle” – is a *latency* statement (one access
occupies one cycle), not a throughput statement (one access *starts* per cycle),
so it is compatible with both readings. The other evidence pulls both ways:

- **Leans (b):** the T805 datapath figure shows one RAM with one address bus; the
  datasheet calls the cycle column the cycles taken *executing*; the peak/sustained
  split (25 MIPS peak, 12 MIPS sustained,
  [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)) shows the
  datasheet is willing to distinguish a peak from a sustained rate, and the
  sustained 12 MIPS is nowhere near 1 IPC.
- **Leans (a):** the datasheet gives `stl` = 1 as a flat integer with no
  word-alignment caveat; the Compiler Writer's Guide calls it flatly “1 cycle
  memory”; and a sustained 1.0 register stream (`adc` = 1, 25 MIPS peak) is itself
  only possible because the fetch fits in spare bandwidth, which invites the
  reading that the RAM is faster than the microcode cycle.

**Consequence for the clone.** `tests/test_throughput.py` asserts a steady-state
`stl` of exactly **1.00**: an encoding of reading (a). If silicon is (b), S5 is
too fast on a pure store stream and the integer assertion over-claims. This is the
one place the S5 approximation can diverge from silicon, and the divergence is a
*throughput* one, invisible to the trace corpus. The faithful design below must
pick a side, so it is given in two variants.

## 3 The faithful architecture

### Shape

Merge the data port and the fetch port into **one coupled core-facing internal
memory port**, and let the FSM issue the fetch as an allocated micro-slot rather
than a speculative parallel port:

```
        +-------------------------------------------------------------+
        | t425_core                                                   |
        |                                                             |
        |   one coupled port  --(cpu_ram_*)-->  [ core-facing port ]  |
        |   (data OR fetch,   <--(rdata/ready)-+                      |
        |    FSM-scheduled)                                           |
        |                                                             |
        |   engine regs       --(cpu_eng_*)-->  link engine (low page)|
        |   core_regs         --(x_addr/x_low)--> core register bank  |
        |   external access   --(mem_*)-------> mem_arb --> mem_ext    |
        +-------------------------------------------------------------+
                                       ^
   link_engine --(eng_mem_*)--> decode +-- internal --> [ engine port ]
                                       +-- external --> mem_arb
```

The core presents **one** address/data path. Each cycle the FSM chooses what that
path carries – a data access or a fetch – exactly as the microcode would. The
engine keeps its own port (it is a separate master, and the engine-pump protocol
already serialises it). The reserved low page is unchanged
(`t425_core.v:1490`, `1500`–`1510`; `link_engine.v:399`–`411`).

### Cadence

Keep the existing FSM and the one-entry `pf_*` buffer
(`t425_core.v:550`–`560`), but replace the speculative `pf_issue`/`fetch_rd_act`
parallel request with an explicit **fetch slot** the FSM takes when the one port
is free:

- **Register op (`adc`, `ldc`, `preshifted` op).** `StDecode` is a register-only
  cycle: the port is otherwise idle, so the FSM spends the fetch slot in that same
  cycle and fills the buffer. `adc` = **1**.
- **Load (`ldl`, `ldnl`).** `StDecode` issues the read on the port (fast load, S3)
  and `StRead` commits; the port is free on `StRead`, so the fetch slot goes there.
  `ldl` = **2**.
- **Store (`stl`).** `StDecode` issues the write on the port and commits in place
  (fast store, S2). The port is busy the whole cycle; the fetch cannot share it.
  Whether `stl` stays at **1** or slips to **1.25** is the crux: see below.
- **`stnl`.** Two cycles (decode + commit), as today; the fetch slot fits in the
  commit cycle. `stnl` = **2**.
- **Taken `j`.** Target prefetch on the free decode cycle, adopted on its ready
  cycle, as today (M3). `j` = **3**.

This is the “explicit fetch micro-slot” cadence; a two-stage fetch/execute overlap
(stream the next word while the current commits) is the same thing viewed as a
pipeline, and reduces to this FSM.

### The back-to-back store, and the two variants

The store stream is the only case where the one port is never free for the fetch.
The proposed design has two options, depending on the assumed RAM bandwidth:

- **F-A: multi-phase (two-slot) RAM access (keeps the datasheet integers).** The
  one core port drives the RAM on both phases of the processor cycle: the data
  access (or the store write) in one phase, the fetch in the other. The core still
  has a single coupled port; the array is clocked at the internal high-frequency
  clock the datasheet already implies ([SGS-Thomson Microelectronics
  (1996a)](../reference.md#sgs-thomson-t425)). Under
  F-A, `stl` sustains **1**, `adc` **1**, `ldl` **2**: the datasheet integers,
  word-alignment independent. This is the faithful realisation of reading (a).
- **F-B: strictly single-access-per-cycle RAM (stall on the store stream).** The
  port does one access per cycle, so in a pure store stream the boundary fetch
  steals a cycle every four instructions: `stl` sustains **1.25**. The earlier cadence assigns `stnl` a free
  fetch
  slot during its commit cycle, so it remains at two clocks in that model;
  `adc` and `ldl` likewise retain their spare fetch slots. This is the
  proposed realisation of reading (b). It questions whether the pure `stl`
  stream integer assertion represents silicon; it is not a silicon measurement.

F-A and S5 have **identical observable timing**; they differ only in *where the
second access comes from*: F-A schedules it as a second phase of the one core
port, S5 realises it as a second physical port. F-B differs observably from both,
on store streams only.

## 4 Hazards

Reuse the handling already checked in S0–S5. The new hazard in this proposal
is serialising fetch and data on one port; the cadence above allocates
separate slots to prevent a conflict.

| Hazard | Where it bites | Handling |
|---|---|---|
| **Fetch/data port serialisation (new)** | a data access and a fetch want the one port in the same cycle | The FSM allocates exactly one op per slot: data in `StDecode`/`StRead`/`StWrite`, fetch in the free slot. F-A phase-separates them; F-B defers the fetch (stall) so they never assert together. A same-cycle request is a bug, caught by `test_throughput`'s per-op integers. |
| Read-before-write within a step | `endp`/`lend` read a count then write it back; the read must see the pre-write value | Unchanged: the routed read/write steps stay on the sequencer with `mem_gap` (`t425_core.v:2011`); the fetch never arms a write. `read_after_write.asm`. |
| Engine DMA coherence / ordering | engine boot-load / hard-channel `in` writes RAM (including code) invisibly to the CPU; a one-cycle-earlier fast store or fetch could overtake it | The engine keeps its own port; the fast paths and the prefetch gate on `eng_idle` (`t425_core.v:1468`). A same-word write/write collision holds the engine write, never drops it (`mem_core.v:149`–`160`). The prefetch is invalidated on engine activity (`t425_core.v:1944`). |
| Reserved low page | `#80000000..#8000006F` (link words, core regs) must never reach the RAM port | The fetch slot is gated by `pf_addr_ok`/`>= MEM_START` and `< INT_END` (`t425_core.v:1396`, `1500`–`1510`); the low page is caught first by `is_link_adr`/`is_core_adr` (`t425_core.v:1490`). |
| Self-modifying code | a store writes the word the prefetch holds, or the next instruction fetches it | Precise invalidation `wr_hits_pf` (`t425_core.v:1859`) and the boundary-adopt guard `!wr_hits_pf` (`t425_core.v:1865`–`1866`) stay. A store fired in decode is visible to the following decode's read. `read_after_write.asm`, `sec_start.asm`. |
| Reset / boot hold | the CPU must not touch RAM while the boot receiver loads it | `boot_hold_i` gates the fetch slot exactly as it gates `fetch_rd_act` today (`t425_core.v:1706`); the RAM stays initial-only, never reset (`mem_core.v:116`–`119`), so a pre-release image survives `rst_i`. |
| Image load | a pre-release load must not be erased | The sim-only `load_en_i` keeps top priority on the core port (`mem_core.v:163`–`170`). |
| Arbiter tie rules | the CPU must win ties; a granted transfer is never preempted | The external arbiter is unchanged (`mem_arb.v`); the engine port's ready is withheld on a collision, never preempted mid-transfer. `tests/test_mem_arb.py`. |
| Trace contract | one JSONL record per commit, byte-identical corpus | Timing-only. The fetch slot emits no `trace_valid_o`, arms no `wr_valid_o`, and reorders nothing; the store's write channel and trace record are emitted where `StWrite`/`StDecode` emits them today. Corpus must diff byte-for-byte. |

## 5 Staged plan from S5 to the faithful design

Each stage is independently gate-green (`make smoke`, `make test`,
`make synth-check`, `make lint`) and useful on its own. Timing must stay
datasheet-exact and the corpus byte-identical at every step.

- **T0: document S5 as the equivalent approximation (no RTL).** This note, plus a
  assessment in this page recording the crux and the structural deviation (second
  physical port vs scheduled fetch). Gate: `make lint` (docs only). Risk: none.
  ~0 lines of RTL.
- **T1: one core-facing port, timing-neutral.** Collapse `fetch_ram_*` into
  `cpu_ram_*` at the core boundary: the core presents a single coupled port
  carrying data or fetch, selected by a slot signal; `t425_top`/`mem_core` keep
  the two physical RAM ports behind it so the RAM behaviour – and every measured
  cycle – is unchanged. This is the structural half of the change at zero timing
  risk. Gate: corpus byte-identical, `test_throughput` integers, synth 4/4, lint
  0. Risk: low-medium (interface churn, no new hazard). ~60–100 lines.
- **T2: FSM-scheduled fetch slot.** Replace the speculative `pf_issue`/
  `fetch_rd_act` parallel request with an explicit fetch slot the FSM takes when
  the port is free (F-A: the second phase; F-B: a deferred slot). Keep the
  one-entry buffer, the precise invalidation and the boundary adopt. Gate: corpus
  byte-identical, integers, synth, lint. Risk: medium-high. This is the
  load-bearing fetch/sequencer/`body_en` path. ~150–250 lines.
- **T3: collapse `mem_core` to one core port + engine port.** Remove the fetch
  port; the engine keeps its own. Gate: all four. Risk: medium. ~80–120 lines.

T0 is free. T1 is safe and shrinks the core interface. T2 and T3 are only worth
starting once the crux is resolved, because under reading (b) they change `stl`
timing and the throughput test's integer assertion must become a “datasheet
execution latency, not sustained store-stream” assertion. Total for T1–T3:
roughly 300–450 lines across `mem_core.v`, `t425_core.v` and `t425_top.v`.

## 6 Risk, effort and recommendation

**Value of the rework.** Structural fidelity alone does not justify it.
F-A and S5 have identical observable timing, which the trace corpus cannot
distinguish. On the target FPGA a true-dual-port BRAM port is essentially free: an Altera M4K block
is natively true-dual-port. S5's fetch port costs no extra block: the 4KB
array is the same 8 M4K blocks either way, and S5 only widens the decode/mux
slightly. The fidelity question is **structural, not physical**. Against that, the
rework rewrites the most load-bearing part of the core (the fetch, the sequencer,
`body_en`, the ~45 word-boundary sites) with real regression risk and no
correctness benefit.

**Two options.**

- **Keep S5, documented as an equivalent approximation.** This avoids an RTL
  rework while recording the structural difference and bandwidth assumption
  (T0). The risk is that the
  throughput test's `stl` = 1.00 quietly encodes reading (a); if silicon is (b),
  the assertion is an idealisation, so the note and this assessment must say so.
- **Implement the faithful single-port scheduling (T1–T3).** Buys structural
  fidelity only. It is a two-to-four-session rework of the fetch path, and its
  outcome (whether `stl` stays 1.00) depends on a crux the corpus does not settle.

**Recommendation.** Do **T0 now**, then **keep S5** as the committed design and
document it as the equivalent approximation. Do **not** rework the fetch path for
structural fidelity alone. If the project adopts a firm structural-fidelity goal,
or moves to a target where a second RAM port has a significant cost, do **T1 first**
(it is timing-neutral and reduces the core to one coupled port), and stop there
until the crux is resolved from better sources (the low-level microcode ROM
[Inmos (n.d.-b)](../reference.md#inmos-microcode-roms), or a die/patent description), because T2
under reading (b) would *change* `stl` timing, and the throughput test would have
to drop its pure-store integer claim. The honest position today is: S5 is
observationally datasheet-exact, its structure is an equivalent approximation, and
the one place it might be too fast is a pure store stream, which no source in the
corpus confirms either way.

## Sources

RTL line numbers below refer to the S5 checkpoint `7147164`, not current
line positions. Use the named files and signals to find the corresponding
logic in later revisions.

- `rtl/t425/memory/mem_core.v`: the two physical ports; port A data (`:53`–`70`), port
  B engine (`:72`–`81`), the fetch port (`:83`–`93`), the mux (`:147`–`160`).
- `rtl/t425/core/t425_core.v`: `fetch_ram_*` (`:184`–`187`); the `pf_*` buffer
  (`:550`–`560`); `mem_xpf` (`:741`), `fast_ld_r` (`:748`), `seq_pf_wait` (`:754`);
  `pf_issue` (`:1495`–`1511`); `dec_ld_fast` (`:1478`–`1480`); `dec_fast_we`
  (`:1843`); `fetch_rd_act` (`:1706`); `x_fetch` (`:1759`); the coupled-port
  assigns (`:1869`, `:1878`–`1891`).
- `rtl/t425/wrappers/t425_top.v`: internal/external decode and the `mem_core` wiring
  (`:119`–`166`, `:453`–`470`).
- `rtl/t425/memory/mem_arb.v`: the external-bus arbiter (CPU wins ties).
- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425): §4 internal
  memory; §5 internal-access reflection and
  `ProcClockOut`/`Tm`; §3.2 derived clocks; §1 peak/sustained rates;
  §11.1.3 cycle notation; tables 11.9 and 11.11 instruction cycles.
- *Transputer Instruction Set – A Compiler Writer's Guide* §11.1 on-chip RAM and
  the prefetch mechanism ([Inmos (1988)](../reference.md#inmos-compiler-guide)).
- T805 datasheet Figure 1.2 internal datapaths: the instruction streamer and the
  instruction fetch address register ([SGS-Thomson Microelectronics
  (1996b)](../reference.md#sgs-thomson-t805)).
- [Brüstle (n.d.)](../reference.md#inmos-t414-microcode): the high-level microcode (`BuildNextInstruction`,
  `Primary`, `Secondary`; `:1097`–`1198`, `:2150`–`2207`); the low-level ROM
  listing [Inmos (n.d.-b)](../reference.md#inmos-microcode-roms) contains the T425C ROM (undecoded; 118-bit
  words).
- `docs/design/internal-memory-path.md`: the coupled-port work S0–S5 and its
  hazard table; `docs/design/pipelined-core.md`: fetch-ahead M0–M5.
- `tests/test_throughput.py`.

## Crux resolution

This section supersedes the “undecidable” framing in §2 and the §6
recommendation. It consults sources beyond the reference corpus: the decoded
T425 Rev. C microcode listing, the Inmos transputer patent, and the datasheet
internal-datapath figures. It reaches **(b)** – one access per processor cycle –
with **moderate confidence**.

### What the decoded microcode shows

The decoded T425 microcode (VBC) listing (Gavin Crate, *T425 uCode Complete
Listing Decoded*, [Crate (n.d.-b)](../reference.md#crate-t425-decoded)) gives the
micro-words directly. The examined LDL and STL paths match their published cycle counts
when
counted as micro-words. Those paths support interpreting the integers as
per-instruction *execution* lengths. Two words are decisive for the crux:

- `LDL: … MemRead AregfromDataIn DataMemAddrFromZbus Goto 1C9 ;` then
  `1C9: … OregFrom0 Next ;`: the data read is one micro-word, the instruction
  advance (`Next`) is the next. Two cycles, one memory access apiece.
- `STL: … MemWrite DataRegfromAreg DataMemAddrFromZbus OregFrom0 Next ;`: one
  micro-word asserting both a memory *write* and `Next`.

`Next` is the control that “demand[s] the next instruction from the memory … to
the instruction buffer” ([May (1988)](../reference.md#may-prefix-patent), US4724517A); it
shares the interface-control
field with `MemRead`/`MemWrite`. So `STL` asks the interface for a data write
and an instruction advance in one micro-word. This does **not** force two RAM
accesses that cycle: the instruction streamer consumes buffered bytes and only
refills RAM at a word boundary, and `STL` is one byte, so most `Next`s touch the
buffer, not the RAM. The microcode fixes `stl`'s *execution* at one cycle; it
cannot express a streamer/interface stall, so it does not fix the *sustained*
store-stream rate. That is exactly the latency/throughput split of §2.

### What the hardware sources show

The datapath sources describe one shared memory port, not two:

- Patent US4724517 (May/Inmos; sibling of US4680698 and US4704678, filed
  16 Nov 1983): “a unidirectional address path 61 … and a bidirectional data
  bus 62” form one “memory interface 14” shared by the data path and the
  instruction buffer; a single “MEM ENABLE latch … has state 1 whenever the
  memory interface 14 is occupied”. `NEXT` fetches “from the memory 19 to the
  instruction buffer 63” through that same interface. No second port, bus or
  enable appears.
- T805 datasheet Fig. 1.2: one 4 Kbyte RAM block, one address bus, one `Dbus
  I/F`, shared by the instruction streamer (instruction ptr / operand reg) and
  the FPU/ALU path ([SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805)).
- T425 datasheet Fig. 1.1: a single “4 Kbytes of On-chip RAM” block
  ([SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425)).

The one route to two accesses per ProcClockOut is a multi-phase array: the
patent's minor cycle “consists of two phases, a source phase and a destination
phase”, and `Tm` is half a ProcClockOut ([SGS-Thomson Microelectronics
(1996a)](../reference.md#sgs-thomson-t425)). But those are
the register/ALU phases – source (a register drives a bus), destination (a
register latches) – with four datapath strobes and no memory strobe; no source
clocks the RAM on both phases. The ACWG wording points the other way: the
prefetch mechanism “reduces the delay in 'visible' memory access for code
fetching” ([Inmos (1988)](../reference.md#inmos-compiler-guide)): *reduces*, not *eliminates*, which is
what a single shared port with a prefetch buffer does.

### Verdict and consequence

**Verdict (b), moderate confidence.** The internal RAM is served by one shared
memory interface; `stl` = 1 is an *execution* latency with the word-boundary
fetch sharing (or stealing) spare bandwidth, so a pure back-to-back `stl` stream
sustains about **1.25 cycles/instruction**, not 1.00. Confidence is moderate,
not high: no source states the T425 internal-RAM port count verbatim (the patent
is S42-era; the figures are structural), and the two-phase minor cycle remains a
weak residual for (a).

**Consequence for the clone.** `tests/test_throughput.py` asserts a steady-state
`stl` of exactly **1.00**, an encoding of (a). Under (b) that integer
over-claims: the datasheet's `stl` = 1 is the instruction's execution latency
(what the trace-visible semantics depend on), not the sustained rate of a pure
store stream. S5 gives the fetch its own physical port, so it is faster than (b)
silicon on store streams: a throughput-only divergence the trace corpus cannot
see. The disposition is to stop asserting a silicon-exact pure-store integer:
either relax the `stl` fixture to the (b) sustained rate (~1.25), or keep 1.00
but label it as S5's model rate (dedicated fetch port), not a silicon claim.
This keeps S5 as the documented approximation (§6); F-B is the faithful
realisation if store-stream fidelity is later required.

- [Crate (n.d.-b)](../reference.md#crate-t425-decoded): decoded T425 microcode.
  The T425C ROM has 742 micro-words, each 118 bits wide.
- [May (1988)](../reference.md#may-prefix-patent): US4724517A,
  filed 16 November 1983.
