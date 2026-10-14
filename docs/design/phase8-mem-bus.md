# Phase 8 design input: the T425 external memory bus, ROM boot and the FPGA SoC

This page is the design input for Phase 8, the external-memory phase. It
extracts the authentic IMS T425 external memory interface (EMI) from
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425) (sections 3 and
5), proposes the synthesisable
`mem_t425bus` / `mem_rom` / clocking architecture that sits **behind** our
external `memif` bus, and divides the proposed work into stages that can
each pass simulation and regression gates. The normal-cycle `mem_t425bus` and
one-outstanding `mem_t425_bridge` foundation are implemented as standalone
modules. Testbench composition through native ports runs a pin ROM with 6Tm
and 24Tm cycles. The attached configuration scheduler and startup hold now run functional
pin-ROM boot. The unquantified post-configuration delay, physical clock
and pad constraints, and FPGA board bring-up remain open; logical simulation
does not establish complete authentic elapsed reset timing. The
[configurable memory interface proposal](configurable-memory-interface.md) extends this
design input with selectable backends, timing sources and the remaining reference audits.

Phases 0–7 delivered a functionally complete, trace-diffed
T425 whose external memory path is already reduced to a generic
`memif` request/ready bus (`mem_req_o`/`mem_addr_o`/`mem_wr_o`/`mem_wbe_o`/
`mem_wdata_o` → `mem_rdata_i`/`mem_ready_i`). Phase 8 replaces the
`mem_ext` placeholder behind that bus with a faithful, synthesisable
T-state controller, adds the reset memory-configuration sequence and
execute-in-place ROM boot, wraps `ClockIn` + `ProcSpeedSelect` and
`DisableIntRAM`, and adds board-facing memory backends. There is **no FPGA
vendor toolchain and no board on this machine** (Verilator + yosys only), so
Phase 8 would target *simulation verification and yosys synthesis*. Real
board bring-up, the remaining Phase 8 gate, requires hardware and a vendor
toolchain.

## 1. Scope and current state

### 1.1 What already exists

- `t425_top` (`rtl/t425/wrappers/t425_top.v`) is the synthesis top: `t425_core` + a
  dual-port `mem_core` (internal 4KB, coupled CPU port A, engine port B, fetch
  port), one `link_engine`, the service/event pins, and the trace / write
  channels.
- `mem_arb` merges CPU-external and engine-external requests. `MEMORY_NATIVE`
  exports them through `t425_top` and `t425_hw`; the hardware wrapper defaults
  to this real backend boundary. The simulation top retains the explicit
  `mem_ext` zero-read placeholder by default. Internal RAM is core-coupled.
- `mem_t425bus` implements direct normal-cycle timing, byte enables and E;
  `mem_t425_bridge` provides clock-domain transaction ownership. Production
  backend0 is still rejected. MemWait/EW, static timing presets and the
  corrected zero-strobe waveform and periodic refresh are implemented. The attached
  scheduler additionally implements initial
  refresh and configuration; external DMA ownership is implemented.
- The core already accepts `analyse_i`, `errorin_i`, `eventreq_i`, and
  `bootfromrom_i`; `bootfromrom_i` selects the first instruction byte
  `ROM_ENTRY = 32'h7FFFFFFE`, fetched from aligned word `#7FFFFFFC`, and
  workspace `MEM_START = 32'h80000070`, low priority (`t425_core.v`).
- `docs/design/phase7-pins.md` §2.3–2.4 records the pin inventory and defers
  the EMI to Phase 8.

### 1.2 Implemented modules and planned board scope

| Item | Role |
|---|---|
| `mem_t425bus` | Implemented T1–T6/E/EW, normal strobes, periodic/manual refresh and owner-controlled timing loads. External DMA request/grant is implemented. |
| `t425_memory`, `t425_memory_top` | Implemented MemConfig scan, retained Analyse configuration, initial refresh/quiet burst and startup hold. Exact post-configuration delay and physical board timing remain unqualified. |
| `mem_rom` | 32-bit-wide external ROM, execute-in-place boot path (no copy, no byte-wide EPROM) |
| `pll_wrapper` | `ClockIn` (5MHz) + `ProcSpeedSelect0–2` → `ProcClockOut`; 1µs tick recovery |
| `DisableIntRAM` decode | reset-stable remap of addressable internal memory to external; reserved-state semantics need audit |
| `mem_sdram` / `mem_axi` | native request/ready adapters for board memory; separate from the T425 pin controller |
| board bring-up | EBAZ4205, then Spartan-3A / Cyclone II / EP2C5-on-TRAM (needs hardware) |

The task split is deliberate: the **protocol, the config sequencer and ROM
boot are pure digital logic** and are the parts we can verify without a board;
the PLL, pad timing and board bring-up are the parts we cannot.


### Implemented foundation and reference limits

The standalone controller uses a 2× processor clock with one edge per Tm;
reset establishes a phase that must align its first released edge with a
processor rising edge. A separate bundled-data bridge preserves the existing
processor-domain hierarchy. Its tested fastest transaction takes nine
processor clocks, including a three-clock pin cycle and six clocks of bridge
overhead. It does not claim authentic processor-visible access latency.

S2–S4 coefficient zero implements the corrected reference waveform. Table 5.3
note 7 applies to all three strobes and describes low T1–T5, high only for
first Tm of T6. Figure 5.19 example 3 directly shows this for S2, including
low again in the remaining T6/E and next T1. This contradicts §5.2's
zero-inactive sentence. Idle/reset high is a documented portable convention;
DMA/internal ownership must release these strobes.
S1=0 remains inactive and supported. For configuration decoding, late
write equals the ROM bit and early write equals MemConfig after inversion;
figure 5.20 and table 5.10 contradict §5.7.2's isolated high-pin-for-late
sentence. The post-configuration delay is still not quantified.

## 2. The T-state external bus protocol (extracted)

The EMI controls a 32-bit memory address space and supports static RAM,
dynamic RAM, ROM and EPROM. Its timing is configured at reset (default, by pin
strap, or by an external configuration ROM). All timing is expressed in `Tm`,
where

```
Tm = 0.5 * TPCLPCL          (half a ProcClockOut period)
TPCLPCL = TDCLDCL / PLLx    (ProcClockOut period = ClockIn period / PLL factor)
```

`Tm` is independent of the ProcClockOut mark/space ratio. An external memory
cycle is always an **even** number of `Tm` long, and every T1 starts on a
rising edge of `ProcClockOut`. If the configured total is odd, one extra period
**E** is appended after T6 to force the next T1 onto a rising edge
([SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425) §5; figure 5.19).

### 2.1 The six T-states

| T-state | Function | Default length | Key pins |
|---|---|---|---|
| T1 | Address setup before the address-valid strobe | 4 Tm | `MemAD2–31` = word address; `MemnotWrD0` = read/write |
| T2 | Address hold after the address-valid strobe | 4 Tm | `MemAD2–31` held; `notMemS0`/`notMemS1` lead edge |
| T3 | Read tristate / write data setup | 4 Tm | read: bus released; write: data placed on bus |
| T4 | Extendable data setup time | 4 Tm | `notMemRd` low (read) / write strobes low; **`MemWait` extends here** |
| T5 | Read or write data | 4 Tm | read data sampled at end of T5; write strobes terminate |
| T6 | Data hold | 4 Tm | data held/removed; `E` appended if total odd |

**Default on Reset: every T-state is the maximum 4 Tm**, so an
unconfigured cycle is 24 Tm = 12 `ProcClockOut` cycles (even, so no `E`). This
slow default exists so the initialisation cycles can read slow ROM.

### 2.2 Pin semantics

| Pin | Kind | During T1/T2 | During T3–T6 |
|---|---|---|---|
| `MemAD2–31` | bidir | word address `addr[31:2]` (top 30 bits) | read: memory drives `rdata[31:2]`; write: `wdata[31:2]` |
| `MemnotWrD0` | bidir | low = write cycle, high = read | data bit 0 (`rdata[0]` / `wdata[0]`) |
| `MemnotRfD1` | bidir | low = refresh address, high = normal | data bit 1 (`rdata[1]` / `wdata[1]`) |
| `notMemRd` | out | high | low during **T4 and T5** (read strobe) |
| `notMemWrB0–3` | out | high | low T4/T5 (late) and T3 (early); B0 = least-significant byte |
| `notMemS0` | out | leads at start of T2 | trails at end of T5 (fixed format, chip-enable) |
| `notMemS1` | out | leads at start of T2 | duration 0–31 Tm, never past end of T6 (ALE) |
| `notMemS2–4` | out | — | terminate at end of T5; start delayed 1–31 Tm beyond T2 (0 = special waveform) |
| `notMemRf` | out | high | low through the refresh cycle to end of T6 |
| `RefreshPending` | out | — | high while a refresh is due; never tristated |
| `MemWait` | in | — | high extends T4 indefinitely |
| `MemConfig` | in | — | 1-bit configuration data during a config read |
| `MemReq` / `MemGranted` | in / out | — | external DMA request / grant |
| `ProcClockOut` | out | — | derived from the internal processor clock |

The 32-bit bus is `MemAD2–31` (bits 31:2) plus `MemnotRfD1` (bit 1) and
`MemnotWrD0` (bit 0). The two low-order pins are therefore **bidirectional**
and change role between the address and data phases: the main
hazard in the controller (§8).

### 2.3 Read cycle (concrete, default configuration)

Default = all six T-states 4 Tm → 24 Tm = 12 `ProcClockOut` (PO) cycles; each
T-state spans 2 PO cycles. `T1` starts on the rising edge of PO0.

| Phase | PO cycles | `MemAD2–31` | `MemnotWrD0` | `MemnotRfD1` | `notMemS0` | `notMemRd` | Notes |
|---|---|---|---|---|---|---|---|
| T1 | 0–1 | address | high | high | high | high | address setup |
| T2 | 2–3 | address | high | high | **low** | high | `S0`/`S1` lead at start of T2 |
| T3 | 4–5 | Z (released) | Z | Z | low | high | memory may set data any time after T3 start |
| T4 | 6–7 | data | data0 | data1 | low | **low** | extendable by `MemWait` |
| T5 | 8–9 | data | data0 | data1 | low | **low** | data sampled by the transputer at the **end of T5** (rising edge of `notMemRd`) |
| T6 | 10–11 | data | data0 | data1 | high (trail at end of T5) | high | memory removes data no later than end of T6 |

`S1` leads at T2 and may run to at most the end of T6; `S2–4` may be delayed
past T5 and simply stay inactive if their configured window would overrun.

### 2.4 Write cycle (concrete, default configuration, late write)

| Phase | PO cycles | `MemAD2–31` | `MemnotWrD0` | `MemnotRfD1` | `notMemS0` | `notMemWrB0–3` | Notes |
|---|---|---|---|---|---|---|---|
| T1 | 0–1 | address | **low** | high | high | high | address + write indicator |
| T2 | 2–3 | address | low | high | low | high | address hold |
| T3 | 4–5 | data | wdata0 | wdata1 | low | high (late) / **low (early)** | write data placed at start of T3 |
| T4 | 6–7 | data | wdata0 | wdata1 | low | **low** | extendable by `MemWait` |
| T5 | 8–9 | data | wdata0 | wdata1 | low (trail at end of T5) | **low** | memory latches on the rising edge of the strobes (end of T5) |
| T6 | 10–11 | data | wdata0 | wdata1 | high | high | data held; removed at end of T6 (also valid during `E`) |

For an **early** write the byte strobes are additionally low during T3.
Configuration can add extra `Tm` to T3 (early only), T4 and T5, and to T6 for
data hold. The byte strobes follow `wbe`; a byte not written has its data
outputs tristated.

### 2.5 Internal memory cycles (the reflection)

For an *internal* RAM access the datasheet says `MemAD2–31` reflects the
internal word address, `MemnotWrD0` reflects read/write, `MemnotRfD1` is high,
and all control strobes are inactive: unless a refresh or DMA is taking place
(§5). This is an **observability** feature for hardware debugging, not a data
path. In our clone the internal RAM is behind the core-coupled port A and
never reaches `mem_t425bus` at all, so there is nothing to reflect; reproducing
the reflection would need a shadow tap on the coupled port. **Decision: do not
reproduce it.** It has no functional role, and the internal accesses are
already visible on the trace/write channels. The note records this as a
deliberate, documented divergence described here.

### 2.6 Wait states

`MemWait` is sampled close to the falling edge of `ProcClockOut` **before, but
not at,** the end of T4. While it is high the T4 counter does not advance: each
`Tm` of T4 is repeated. It may be held indefinitely, works in all cycles
(read, write, refresh, configuration), and never affects internal accesses. If
adding waits would put the start of T5 on a *falling* edge of `ProcClockOut`,
the EMI inserts one extra period **EW** to force coincidence with a rising
edge; coincidence is only forced when wait states are actually added.

### 2.7 Refresh

- `RefreshPending` goes high when a refresh is due, stays high until the
  refresh starts (minimum 2 Tm) and may be sampled by the falling edge of
  `ProcClockOut`.
- Refresh **cannot interrupt** an external memory cycle: if due during one it
  waits to the end of T6, then inserts two extra periods **R** before the
  refresh T1.
- In a refresh cycle `MemnotRfD1` goes low before `notMemRf`, `MemnotWrD0`
  goes high with the same timing, and the address phase carries the refresh
  row on `MemAD2–11` (`MemAD12–30` high, `MemAD31` low). `notMemS0–4` behave as
  a normal cycle; `notMemRd` and `notMemWrB0–3` stay high; `notMemRf` is low to
  the end of T6.
- The refresh interval and enable are configuration fields (§4). When refresh
  is disabled no refresh cycles occur, but the **post-reset block of eight**
  still runs as a dummy delay with no bus or strobe activity.

| Field 11 | Interval (ClockIn) | 256-row complete cycle |
|---|---|---|
| `00` | 18 | 0.922ms |
| `01` | 36 | 1.843ms |
| `10` | 54 | 2.765ms |
| `11` | 72 | 3.686ms |

### 2.8 DMA (`MemReq` / `MemGranted`)

- `MemReq` is asynchronous, sampled just before falling edges of
  `ProcClockOut`. To take the bus immediately after a refresh or external
  cycle it must be sampled at least 4 Tm before the end of T6.
- `MemGranted` follows the bus being tristated; it changes on the **falling**
  edge of `ProcClockOut` and can be sampled on the next rising edge to
  establish control.
- During DMA pad byte OEs are zero and Rd/WrB/S/Rf are inactive;
  RefreshPending remains driven. DMA cannot
  interrupt an external or refresh cycle and cannot access internal memory.
  If `MemReq` is held high through reset, configuration and the eight initial
  cycles finish before grant; bootstrap follows release.

### 2.9 Configuration read cycle

A configuration read uses the default configuration and the normal read-cycle
timing, but instead of a 32-bit data word only a **single bit** is read on
`MemConfig` each cycle (`notMemS0` to configuration data read = 308–332ns;
`MemConfig` setup 20ns). §4 gives the address sequence.

## 3. The reset memory-configuration sequence (extracted)

`Reset` low initialises the transputer, triggers the memory configuration
sequence, and starts the bootstrap routine. Link outputs are forced low;
`MemReq` is ignored while `Reset` is high.

Figure 3.3 order:

```
Reset ─▶ Delay ─▶ Internal configuration ─▶ External configuration ─▶ Delay ─▶ Refresh ─▶ Boot
```

1. **Post-reset delay**: 144 `ClockIn` periods.
2. **Internal configuration scan**: `MemnotWrD0`, `MemnotRfD1` and
   `MemAD2–31` are all high at the start; each line goes low in turn, two
   `ClockIn` periods apart, over a 64-period internal scan inside a 144-period
   scan window. If `MemConfig` is strapped to one of those lines, the preset
   configuration for that line is selected. There are 17 valid presets; the
   invalid ones and `MemConfig` to VDD both select the default (the `MemAD31`
   row: all T-states 4 Tm, refresh 72·`ClockIn`, refresh enabled, late write).
   If `MemConfig` is held low until `MemnotWrD0` goes low, the internal
   configuration is ignored and the external configuration is loaded instead.
3. **External configuration scan**: regardless of whether a preset was found,
   **36 successive external read cycles** run using the default configuration,
   reading `MemConfig`'s single bit per cycle. If an internal preset was selected, the
   external values are ignored. The addresses are
   `#7FFFFF6C` … `#7FFFFFF8` in steps of four (table 5.10), designed to address
   a configuration ROM at the top of the memory map. `MemConfig` is typically
   driven from data bit 0 of the least-significant byte of each ROM word (via
   an inverter from `MemnotWrD0`). Table 5.10 lists ROM bits; the `MemConfig` pin receives
   their inverse. The 13 fields are:

   | Field | Address(es) | Meaning |
   |---|---|---|
   | 1 | `#7FFFFF6C`, `#7FFFFF70` | T1 extra `Tm` (2 bits) |
   | 2 | `#7FFFFF74`, `#7FFFFF78` | T2 extra `Tm` |
   | 3 | `#7FFFFF7C`, `#7FFFFF80` | T3 extra `Tm` |
   | 4 | `#7FFFFF84`, `#7FFFFF88` | T4 extra `Tm` |
   | 5 | `#7FFFFF8C`, `#7FFFFF90` | T5 extra `Tm` |
   | 6 | `#7FFFFF94`, `#7FFFFF98` | T6 extra `Tm` |
   | 7 | `#7FFFFF9C` … `#7FFFFFAC` | `notMemS1` duration (5 bits, 0–31 Tm) |
   | 8 | `#7FFFFFB0` … `#7FFFFFC0` | `notMemS2` delay (5 bits, 0–31 Tm) |
   | 9 | `#7FFFFFC4` … `#7FFFFFD4` | `notMemS3` delay |
   | 10 | `#7FFFFFD8` … `#7FFFFFE8` | `notMemS4` delay |
   | 11 | `#7FFFFFEC`, `#7FFFFFF0` | refresh interval (2 bits) |
   | 12 | `#7FFFFFF4` | refresh enable (1 bit) |
   | 13 | `#7FFFFFF8` | late write (1 bit) |

   Each T-state field adds 0–3 extra `Tm` to a base of one, so the value is the
   *extra* periods; e.g. field 2 = 3 makes T2 the maximum 4 Tm.
4. **Post-configuration delay**: length depends on the configuration just
   loaded.
5. **Initial refresh**: **eight** complete, consecutive refresh cycles using
   the new configuration, to initialise dynamic RAM. If refresh is disabled
   these become an equivalent delay with no bus or strobe activity.
6. **Boot**: immediately from ROM if `BootFromROM` is high, otherwise wait for
   a link bootstrap. The processor is low priority.

**Analyse override.** If `Analyse` is high when `Reset` goes low, neither the
configuration sequence nor the block of eight refresh cycles occurs; the
**previous** configuration is reused. On the next `Analyse` low, boot proceeds
as above. (The configuration registers must therefore have a defined
power-up/`Reset`-independent value; see §7.3.)

Configuration data must live in the most positive address space, starting at
`#7FFFFF6C`; ROM bootstrapping code at `#7FFFFFFE`. `MemStart` is `#80000070`.

## 4. `mem_rom` and BootFromROM (extracted)

`BootFromROM` is sampled **once**, before the first instruction after `Reset`
goes low (setup 0ms, hold 50ms). It is built into the memory controller and
is **execute-in-place**: the controller passes accesses
straight through to a **32-bit-wide external ROM**: there is no memory-copy
step and no byte-wide EPROM path (the byte-wide EPROM + counter + link-adaptor
scheme in TN58 is a different, non-native route = our existing C011 + link
boot).

- High: the first fetch is the word at `#7FFFFFFC`; its top two bytes
  (`#7FFFFFFE`) hold a backward jump into ROM (typically `nfix j`, −256). The
  workspace `W` points to `MemStart` and the process is low priority.
- Low: the transputer waits for the first bootstrap byte on any link, ready
  within two `ProcClockOut` cycles of `Reset` low (today's link-boot path).

`mem_rom` is therefore a 32-bit-wide ROM device model at the top of the map,
holding the configuration words (`#7FFFFF6C`…) and the boot jump
(`#7FFFFFFE`). It is the same memory the configuration scan reads; the boot
jump is the first instruction the core executes.

## 5. Clocking: `ClockIn`, `ProcSpeedSelect`, `DisableIntRAM`

`ClockIn` is a fixed **5MHz** reference (`TDCLDCL` = 200ns) for all
transputer family parts; the processor clock is derived internally by a PLL
(`CapPlus`/`CapMinus` are the loop-filter pins, not modelled digitally). Three
`ProcSpeedSelect` pins choose the speed. Six combinations are defined; two are
invalid. `ProcClockOut` is one internal microcode cycle and is brought out as
the bus clock.

| `ProcSpeedSelect2..0` | Proc clock (MHz) | Cycle time (ns) | PLLx = f/f_ClockIn |
|---|---|---|---|
| `000` | 20.0 | 50.0 | 4.0 |
| `001` | 22.5 | 44.4 | 4.5 |
| `010` | 25.0 | 40.0 | 5.0 |
| `011` | 30.0 | 33.3 | 6.0 |
| `100` | 35.0 (not supported) | 28.6 | 7.0 |
| `110` | 17.5 (not supported) | 57.1 | 3.5 |
| `101`, `111` | invalid | — | — |

`TPCLPCL = TDCLDCL / PLLx`; `Tm = 0.5 * TPCLPCL`. Example (`T425-25`):
`TPCLPCL` 38–42ns, `Tm` ≈ 19–21ns.

The PLL is a **vendor primitive** (Xilinx `MMCME2`/`PLLE2`, Altera `altpll`)
selected by the SoC wrapper. In simulation it is modelled as an integer
multiply/divide or, preferably, by keeping the whole SoC on one base clock and
using a **clock-enable** (`clk_en`) architecture so no generated clock is
needed for deterministic Verilator runs. The core already makes no assumption
about its clock rate (Phase 7); the SoC derives the 1µs `tick_i` from
`ProcClockOut` by dividing by the speed grade.

`DisableIntRAM` high maps internal addresses to external memory and must remain stable
after Reset goes low (datasheet §4). Gating the coupled RAM selects is necessary, but the
reserved low page also has software-visible interfaces in `link_engine` and `core_regs`.
Audit ordinary memory accesses, reserved-state accesses, hard-channel operations and
private scheduler state before claiming authentic remapping. The datasheet does not by
itself require every private register to become external storage. See the
[configuration proposal](configurable-memory-interface.md#generic-core-coupled-ram).

## 6. Proposed architecture

### 6.1 Where it sits

`mem_t425bus` replaces `mem_ext` as the arbiter backend. The core's coupled
internal port is untouched; the external master traffic (CPU-external and
engine-external, merged by `mem_arb`) is what the controller sees.

```
                    +-----------------------------------------------+
   t425_core        | t425_top                                      |
   memif  ─────────▶│  mem_arb ──▶ mem_t425bus ──▶ EMI pins ──▶ pads │
   (external only)  │        ▲          │  reset/config FSM           │
   coupled ─────────▶│  mem_core       └─▶ core_rst_o (hold)          │
   internal port A  │                                               │
                    +-----------------------------------------------+
                                        │
                               mem_rom / mem_sram  (behavioural
                               device model, or pads to a board)
```

The existing contract is a simple hold-until-ready handshake: the arbiter
holds `req`/`addr`/`wdata` stable until `ready`, exactly what a slow T-state
bus needs. One external access occupies the controller at a time; the core
already serialises its transfers and the engine's external DMA is lower
priority, so no new arbitration is required inside `mem_t425bus`.

### 6.2 Module interface (Verilog-2001)

The following interface is the original full-controller proposal, not the
implemented standalone module signature. The foundation now uses an explicit
2× clock, separate 32-bit pad input/output and four byte output enables.
Periodic refresh and wait ports exist in the standalone signature. Configuration
is owned by the attached t425_memory module, rather than the original monolithic
interface shown below. The current implementation uses the `dma_req_i`/`dma_granted_o` names below. A board
boundary must agree with the pin hazard and timing requirements.


```verilog
module mem_t425bus #(
    parameter integer T_DEFAULT = 12   // all T-states 4 Tm => 24 Tm (~12 PO)
)(
    input  wire        clk_i,          // ProcClockOut domain (processor clock)
    input  wire        reset_i,        // pad Reset (asynchronous to the bus, synchronised inside)
    input  wire        analyse_i,      // skip config+refresh when high at Reset low
    input  wire        bootfromrom_i,  // record only; selects ROM entry in the core

    // native memif backend (from mem_arb)
    input  wire        req_i,
    input  wire        wr_i,
    input  wire [31:0] addr_i,
    input  wire [3:0]  wbe_i,
    input  wire [31:0] wdata_i,
    output wire        ready_o,
    output wire [31:0] rdata_o,

    // EMI pins
    output wire        proc_clk_o,     // ProcClockOut (= clk_i, phase-shaped by the PLL wrapper)
    output wire [29:0] memad2_31_o,    // 30-bit address/data high
    output wire        memnotwrd0_o,   // address-phase indicator + data bit 0 (blanked when input)
    output wire        memnotrfd1_o,
    output wire [4:0]  notmem_s_o,     // S0..S4
    output wire [3:0]  notmem_wrb_o,   // B0..B3
    output wire        notmem_rd_o,
    output wire        notmem_rf_o,
    output wire        refreshpending_o,
    input  wire        memwait_i,
    input  wire        memconfig_i,
    input  wire        memreq_i,
    output wire        memgranted_o,

    // device model read-back (the pads/memory drive these)
    input  wire [29:0] memad2_31_i,
    input  wire        memnotwrd0_i,
    input  wire        memnotrfd1_i,

    // reset sequencing
    output wire        core_rst_o,     // held while the post-reset sequence runs
    output wire        cfg_done_o,
    output wire        seq_busy_o
);
```

On a real board the three bidir pins become `inout` with tristate enables at
the pad; in the behavioural SoC they are split into `_o`/`_i` so the memory
model can drive them, which keeps the controller itself free of tristates and
easier to verify.

### 6.3 The T-state engine

A small FSM with a `Tm` half-clock counter:

- **IDLE** → on `req_i` latch the request, drive the address phase.
- **ADDR (T1,T2)**: `MemAD2–31 = addr_i[31:2]`, `MemnotWrD0 = ~wr_i`,
  `MemnotRfD1 = 1`; `notMemS0`/`notMemS1` lead at the start of T2.
- **DATA (T3,T4,T5,T6)**: read: release the bus during T3, drive `notMemRd`
  for T4/T5, sample `{memad2_31_i, memnotrfd1_i, memnotwrd0_i}` at the end of
  T5. Write: drive `wdata_i[31:2]` on `MemAD2–31`, `wdata_i[1]` on
  `MemnotRfD1`, `wdata_i[0]` on `MemnotWrD0` from the start of T3, and assert
  the byte strobes per `wbe_i` (T3 additionally for early write).
- **WAIT**: use the last processor-falling sample strictly before nominal
  end-T4. A high sample inserts a wait; subsequent falling samples permit
  departure only on the following processor rising edge after low. Preserve
  an unpadded falling-edge T5 start when no wait was inserted.
- **DONE**: assert `ready_o` once, with `rdata_o` for reads. Retire the captured request
  before accepting another; a still-high completed request must not launch the old payload
  again. Verify this against the arbiter’s latched response ownership.

The current standalone engine selects static custom fields or a preset.
The proposed programmable engine latches configuration fields at an idle
ownership boundary. A shared counter sequences the six states. E is inserted
from actual phase at completion, including any W/EW periods. Strobe
start/end are derived from the T-state boundaries plus the configured
`S1`/`S2`/`S3`/`S4` coefficients.

### 6.4 Reset/config sequencer

The proposed attachable `t425_memory` block uses the declared 2× controller
clock and an exact synchronous ClockIn event from the clock wrapper. It owns:

1. 144 ClockIn periods of delay;
2. another 144-period window: 64 leading periods, the 64-period causal pin
   scan, then 16 trailing periods;
3. all 36 default-timing external reads, capturing inverted MemConfig bits
   at actual end-T5 and assembling the table 5.10 fields;
4. a declared post-configuration delay;
5. eight complete refresh cycles with R,R prefixes, or eight quiet dummy
   cycles when refresh is disabled;
6. synchronised `memory_ready_o` for the integration wrapper.

The controller drives the same multiplexed pins during the scan. A board
strap returns a selected physical pin to MemConfig; no separate sampled AD
resistor-vector input substitutes for that causal connection. Selected preset
or default fields take precedence over the external stream.

Retained fields and their valid flag survive ordinary control reset. Analyse
reset skips both scans and the initialisation block and reuses valid retained
fields. An Analyse reset before any valid configuration raises an explicit
invalid-retained diagnostic; the corpus does not establish a valid default
for that sequence. Power reset invalidates retained state separately.

Keep engine and link front ends on raw reset so the first bootstrap control
byte can be accepted within two processor cycles. The independent
`memory_init_hold_i` inhibits only initial CPU fetch/execution while memory
initialisation finishes. Existing link boot hold still owns W/C adoption.
Holding shared reset until configuration completes would suppress early link
reception; ready-low alone would not hold an entirely internal bootstrap image.

The source does not quantify the post-configuration delay. The
`POST_CONFIG_CLOCKIN_PERIODS=0` default is a documented simulation convention,
not a measured or authentic elapsed-time value. The original wrappers keep backend0
reserved; the explicit attachment
wrapper implements these startup semantics within the declared model scope.

### 6.5 Behavioural memory / ROM model

For simulation, `mem_rom` / `mem_sram` is a behavioural device behind the EMI
pins:

- latches `MemAD2–31` during T1/T2 on the appropriate `ProcClockOut` edge;
- for a read, drives `{memad2_31_i, memnotrfd1_i, memnotwrd0_i}` during T3–T5
  with a configurable access time (so `MemWait` has something to stretch
  against);
- for a write, latches the 32-bit word on the rising edge of the byte strobes;
- initialised from an image (`$readmemh`): the same image that holds the
  configuration words and the ROM boot jump;
- answers the configuration scan by presenting
  `memconfig_i = ~rom_word[addr][0]` for each `#7FFFFF6C…` address.

For synthesis, `mem_rom` becomes a block-ROM / distributed-ROM primitive and
`mem_sram` a block RAM; the controller is unchanged.

### 6.6 Clocking wrapper and `DisableIntRAM`

`pll_wrapper` takes `clk_in` (5MHz) and `proc_speed_sel[2:0]`, maps the six
defined codes to a multiply factor, and instantiates the vendor PLL for
hardware. For simulation it exposes a `proc_clk`/`clk_en` that reproduces the
selected ratio without a generated clock. `t425_top` gains
a reset-stable `disable_intram_i` selection. Gate every coupled RAM and fast-path decode
consistently; separately resolve reserved-state address semantics before claiming all
internal addresses fall through to `mem_t425bus`. Do not treat `INT_RAM_WORDS=0` as proof
of authentic `DisableIntRAM` behaviour.

## 7. Staged plan (smallest risk first, each sim-verified + gate-green)

Each stage keeps the corpus byte-identical and passes `make smoke`,
`make test` and the relevant synthesis/lint gate before the next begins.

| Stage | Deliverable | Verification | Gate |
|---|---|---|---|
| **P8-0** | Pin inventory + `mem_t425bus` skeleton wired as a transparent alias of `mem_ext` (behaviour unchanged) | corpus still byte-identical; all existing tests pass | `make test`; add module to `make lint` and `make synth-check` |
| **P8-1** | T-state engine: T1–T6 counters, default 4 Tm, read/write, `notMemS0–4`, `notMemWrB0–3`, `notMemRd`, address/data mux, `ready_o` | Verilator timeline test asserts the §2.3/§2.4 table for one read and one write (default config) | `make test` |
| **P8-2** | Configuration register file + per-field timing; `MemWait` (T4 extension + EW); refresh generation, `RefreshPending`, the eight-cycle block; early/late write | timeline tests: wait stretch by N Tm, refresh cycle timing, early vs late strobes, odd-total `E` insertion | `make test` |
| **P8-3** | Reset/config sequencer: 144 delay, internal scan, 36 external config reads, post-config delay, eight refresh/dummy, `core_rst_o` hold; Analyse skip | test drives a config ROM, captures the 36 addresses, checks parsed fields and release order; Analyse-skip test reuses the prior config | `make test` |
| **P8-4** | `mem_rom` + BootFromROM execute-in-place | ROM image with `nfix j,-256` at `#7FFFFFFE`; assert first fetch at `#7FFFFFFC`, jump into ROM, run to completion; diff final memory + write channel | `make test` |
| **P8-5** | DMA: `MemReq`/`MemGranted`, bus tristate, precedence vs refresh | test asserts grant timing and that DMA cannot interrupt a cycle | `make test` |
| **P8-6** | `pll_wrapper` + `ProcSpeedSelect` model + `DisableIntRAM` decode; a `t425_soc_fpga` top with real pin names | lint + yosys synth of the new top; corpus and a ROM-boot run green | `make lint`, `make synth-check` |
| **P8-7 (needs board)** | `mem_sdram`, `mem_axi` backends; board bring-up (EBAZ4205 first) | **not possible here** | hardware |

Current progress is narrower than the complete stages above: native backend
packaging and normal-cycle T1–T6/byte-enable/E sequencing are implemented,
with a standalone bridge and waited pin-ROM composition fixture. Static presets and S2–S4
zero are also implemented.
Periodic refresh is implemented; the attached scheduler implements the initial eight-cycle block and reset
sequencer. Exact post-configuration delay and board qualification remain open. Backend 0 is not enabled.
The measured bridge latency is a documented difference from authentic
processor-visible timing.

The original order was chosen so that nothing before P8-3 changes observable core
behaviour – P8-0 is a no-op alias and P8-1/P8-2 only exercise the new engine
through dedicated tests – and the corpus stays green throughout.

## 8. Hazards and verification

| # | Hazard | Why it bites | Mitigation | Verified by |
|---|---|---|---|---|
| H1 | Bidirectional `MemnotWrD0`/`MemnotRfD1`/`MemAD2–31` change role at T3 | address-phase output then data-phase input/output; a wrong enable causes bus contention | explicit tristate enables keyed on the T-state; blank outputs during the read tristate window | timeline test (P8-1) + a contention assertion |
| H2 | Data sampled at end of T5 vs wait extension | sampling too early loses slow-memory data | sample on the `notMemRd` rising edge (end of final T5), not on a fixed counter | timeline test with `MemWait` (P8-2) |
| H3 | Odd configured total `Tm` | next T1 lands on a falling edge, corrupting back-to-back cycles | insert period `E` whenever the total is odd | odd-config test (P8-2) |
| H4 | `MemWait` during refresh/config | wait logic must be active in all cycles | share one wait path across every FSM cycle | wait-in-refresh test (P8-2) |
| H5 | Cross-clock config FSM (ClockIn vs ProcClockOut) | CDC metastability on `memconfig_i`/`memwait_i`/reset | run the sequencer on one clock with a derived tick; define phase-aware sampling and CDC for each async input | lint + two-domain simulation (P8-3) |
| H6 | Core released before `seq_done` | core fetches before config is loaded / ROM accessible | Independent initial-execution hold; raw engine/link reset | release-order test (P8-3) |
| H7 | Analyse-skip reuses unset configuration | platform reset uses an illegal timing | power-on default is separate from retained Analyse-reset state | Analyse-skip test (P8-3) |
| H8 | Early vs late write | wrong strobe window; memory latches the wrong data | config field 13 selects the T3 strobe; test both | early/late tests (P8-2) |
| H9 | Refresh vs DMA ordering | initial grant overtakes refresh, or new debt revokes an active owner | outstanding refresh completes before first grant; new debt waits for release; RefreshPending stays driven | DMA/refresh test (P8-5) |
| H10 | `DisableIntRAM` remap | a stale decode sends internal addresses to coupled RAM | audit all RAM selects and reserved-state accesses; hold selection stable after Reset goes low | decode test (P8-6) |
| H11 | ROM boot jump contents | wrong entry/byte order ⇒ core executes garbage at `#7FFFFFFC` | assert the first fetch word and the `#7FFFFFFE` jump encoding | BootFromROM test (P8-4) |
| H12 | PLL/tick ratio | real tick is 1µs; sim tick must match the speed grade | tie the SoC divider to `ProcSpeedSelect`; keep `tick_i` the only timer input | `tests/test_timer_rate.py`-style ratio test (P8-6) |

## 9. What is verifiable here, and what needs hardware

**Verifiable now (Verilator + yosys):**

- the complete T-state protocol against the datasheet cycle tables (address,
  data, strobe, wait, refresh, `E`);
- the reset configuration sequence: 144-clock delay, internal scan, 36 external
  config reads at the table-5.10 addresses, the eight refresh/dummy cycles, and
  the Analyse skip;
- BootFromROM execute-in-place: first fetch at `#7FFFFFFC`, the backward jump at
  `#7FFFFFFE`, a program running from the ROM model;
- the DMA handshake and bus tristate;
- `ProcSpeedSelect` decoding and the `DisableIntRAM` remap as logic;
- synthesisability of the controller and the SoC top with `make synth-check`;
- a return to a byte-identical core corpus (the controller is external-only).

**Needs hardware (cannot be done on this machine):**

- real memory setup/hold and signal integrity (`TaZdV`, `TdVRdH`, `TS0LRdH`,
  `TMCVRdH` …): the datasheet's timing numbers, not just the logic;
- PLL lock, jitter, skew, `ProcClockOut` stability and the `CapPlus`/`CapMinus`
  loop filter;
- board bring-up, SDRAM mode-register initialisation/calibration, and the
  EBAZ4205 / Spartan-3A / Cyclone II / EP2C5-on-TRAM targets;
- the real gate: a compiled occam program running on the board.

## 10. Effort, risk and feasibility

This is the largest single phase in the project and the only one whose final
gate is unreachable here. It is **feasible to build and simulate** the whole
controller, sequencer and ROM boot path; it is **not feasible to demonstrate
the Phase 8 gate** without a board and vendor toolchain.

| Work | Size | Risk | Notes |
|---|---|---|---|
| `mem_t425bus` T-state engine + config registers | ~500–700 lines RTL + ~400 lines test | Medium | many independent timings; the risk is in the bit-level cycle table, not the structure |
| Reset/config sequencer + `core_rst` hold | ~200–300 lines | Medium | CDC and exact address/bit order |
| `mem_rom` + BootFromROM | ~150 lines + ROM model | Low | execute-in-place is already reflected in the core (`ROM_ENTRY`) |
| Clocking wrapper + `DisableIntRAM` | ~150 lines | Low–Medium | PLL is a vendor primitive; sim uses `clk_en` |
| `mem_sdram` + `mem_axi` | ~600–1000 lines per backend | High | cannot be validated without hardware; calibration is board-specific |
| Board bring-up | — | High | out of scope on this machine |

The original recommended scope was P8-0 … P8-6 (simulation + synthesis),
with P8-7 deferred. Any implementation must distinguish
*simulation verification* from the unmet board gate. `mem_sdram`/`mem_axi` should be designed and linted,
not claimed working.

## 11. References

- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425): §2 pin designations; §3.4–3.7
  speed select, bootstrap, reset and Analyse; §4 memory map and `MemStart`;
  §5 external memory interface (T-states, pin functions, read/write/wait/
  refresh/DMA/configuration, tables 5.1–5.12, figures 5.1–5.21); §3.2 clock
  and PLL.
- `docs/design/phase7-pins.md` §2.3–2.4 and §3.3 (pin inventory, BootFromROM).
- `docs/design/internal-memory-path.md`: `memif` is the external bus; the
  internal RAM is a coupled port.
- ROM boot executes in place from a 32-bit ROM; it has no native byte-wide path.
  See `tests/test_t425_memory_boot.py` for the implemented boot path.

### Static preset milestone

The standalone controller now supports custom timing fields and all 17 named
table 5.9 presets. Zero S2–S4 implements table 5.3 note 7 and figure 5.19,
correcting the conflicting §5.2 prose. Idle/reset high is an explicit portable
convention. Preset refresh fields now control periodic operation when the board
supplies reference ticks. The attached scheduler supplies pin/ROM configuration, initialisation and
Analyse retention. External DMA is implemented; physical board qualification remains a later stage.
The production T425 backend remains unavailable, and native bus timing is
unchanged. See the HDL user guide for the standalone selection interface.

### Periodic refresh milestone

`clockin_tick_i` supplies one controller-domain enable per 5 MHz ClockIn period;
the board wrapper owns the exact clock ratio and phase schedule. The default
custom refresh interval is 72; enabled values are 18, 36, 54 and 72. Named
presets override custom fields, with SRAM presets 8/9 disabled. This adds no
CPU or native-bus timing change and does not enable production backend 0.

The implemented prefix is R,R: the first releases pads and strobes, the second
drives the row/refresh indicators and asserts `not_mem_rf_o`. Address drive
ends after T2; Rd/WrB remain high; Rf remains low through T6/E. S0–S4 and
waits share normal timing. Zero delayed strobes are inactive during R by the
portable ownership convention. `refresh_pending_o` publishes on a processor
rising boundary and clears at T1, as figure 5.12 illustrates.

Deadline and row-counter policies are explicit model conventions: zero seed,
periodic deadline reload independent of service, one-pending coalescing,
ten-bit row wrap and increment at completion. A deadline coinciding with T1
is consumed by that cycle. The source does not quantify those internals.
Captured normal requests complete first; later external requests wait with
stable payloads, and refresh creates no normal ready or read-data update.
The attached scheduler supplies the initial eight-cycle block and reset
sequencing. Board timing remains
unqualified by this milestone.

## Attached reset and boot integration

The explicit `t425_memory_top` wrapper now composes the native core with pin
configuration and an independent CPU startup hold. Runtime fields belong to
controller ownership; configuration and refresh responses never acknowledge a
pending native request. Pin source retains both 144 ClockIn windows and all 36
default-timed reads, with MemConfig inversion and internal preset precedence.
Initialisation uses one eight-cycle zero-gap physical/quiet burst. Analyse
retains complete selected configuration across ordinary reset; power reset
initialises validity separately. Invalid retained state is diagnostic.

A first control byte and internal link image can be received while the CPU is
held; external payload writes wait for memory readiness without dropping byte
ownership. ROM execution begins at byte `0x7ffffffe` only after readiness. Direct
presets skip scans but retain the initial eight cycles. `POST_CONFIG_CLOCKIN_PERIODS` defaults to zero; this
is a declared model convention because no quantitative post-delay is available.
The [HDL user guide](../hdl-user-guide.md#attach-the-physical-memory-controller)
describes the clock and status crossings. External DMA is implemented;
physical board acceptance remains outside this integration milestone.

## External DMA implementation

The standalone bus and explicit attached wrapper now implement external
MemReq/MemGranted ownership. `dma_req_i` is distinct from native `mem_req_i`.
Configuration and initial eight-cycle ownership finish before the attachment
enables DMA; a held-reset request then precedes bootstrap (figure 5.14).
Runtime DMA leaves CPU-domain memory readiness asserted, so internal memory
cycles continue.

Let F0 be the falling edge immediately after the sampling aperture. Idle HIGH
grants at F2 (+4Tm). The source specifies pad release at R1 (+3Tm); the
attachment already releases idle pads and does not reflect internal addresses. LOW removes grant at F1
(+2Tm), with activity resuming at R1 (+3Tm). F0 counts as the first falling edge
following the aperture. The advance guarantee requires HIGH at least 4Tm before
end T6; an appended E does not extend that deadline. Late samples and recovery
reassertion are deterministic model choices, not fully specified silicon
timing. See [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425), §5.6/table 5.8 and
figures 5.12–5.16, printed pages 28–31.

Grant never truncates a cycle. Pending refresh completes before initial grant;
refresh becoming due during grant stays pending and cannot force revocation.
All pad OEs and Rd/WrB/S/Rf are inactive during grant/recovery. RefreshPending
stays driven and must not be included in a blanket tristate rule.
