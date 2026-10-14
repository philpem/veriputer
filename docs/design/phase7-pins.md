# Phase 7 design input: pins, core service semantics, and integration testing

This historical design note records the T425 pin inventory before Phase 7,
the core gaps that phase addressed, and the work deferred to Phase 8.
The “Now” column and references to “today” describe that earlier baseline,
not the current implementation. See [Architecture](../architecture.md) and
[HDL user guide](../hdl-user-guide.md) for the implemented behaviour and current status. The pin list and
its semantics come from sections 3 to 6 of
[SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425).
Section and figure references use the published datasheet.

## 1. Scope

Phase 7 closes the **core** semantic gaps so the T425's system-service and
event pins behave as the datasheet describes, then uses link boot and the 4KB
internal RAM to run real multi-transputer code in simulation. Phase 8 is the
FPGA SoC: the T425 bus interface (`mem_t425bus`), external ROM
(`mem_rom`/BootFromROM), the clock and PLL wrapper, and board bring-up.
ROM boot executes in place. The implementation covers the T425 integer
instruction set; T800/T805 floating-point instructions are outside its scope.

The Phase 7 proposal covered:

- core semantics for `Reset`, `Analyse`, `Error`, `ErrorIn`, `HaltOnError`
  and `BootFromROM`
- a hardware event channel (`EventReq`, `EventAck`, `EventWaiting`)
- a real-time 1µs timer tick
- a simulation SoC (`t425_soc.v`) connecting the core to internal RAM and
  link pins without a PLL
- integration tests with `INMOS-ispy`, using transputer cores that exchange
  messages over links in Verilator

The deferred Phase 8 proposal covers the FPGA-facing SoC: `mem_t425bus`
(T-state bus, `notMemS0-4`,
`MemWait`, refresh, `MemReq`/`MemGranted`), `mem_rom` and the BootFromROM
execute-in-place path, `ClockIn` and the PLL/`ProcSpeedSelect` wrapper, the
external-memory backends, and board bring-up.

## 2. Pin inventory

The tables list each pin with the module that owns it. “Now” describes the
RTL before Phase 7.

### 2.1 Core (`rtl/t425/core/t425_core.v`)

| Pin | Role (datasheet) | Now | Phase 7 |
|---|---|---|---|
| `Reset` | Initialise, trigger memory configuration and bootstrap. Clears `Error`, `HaltOnError` and `EnableJ0Break`, unless `Analyse` is asserted. Link outputs low during reset. | `rst_i` only | Analyse-aware reset |
| `Analyse` | Halt at the next descheduling point, preserving as much status as possible; flags are not cleared. | absent | add `analyse_i`, halt points, `testpranal` |
| `Error` | `OR(ErrorFlag, ErrorIn)`. Cleared by ordinary reset or `testerr`; preserved during Analyse reset. | `error_o` is the fatal-decode halt only | expose `status_reg[31] \| errorin_i` |
| `ErrorIn` | Input, ORed into `Error`. Does not otherwise change processor state. | absent | add `errorin_i` |
| `HaltOnError` | Software flag; once `Error` is set, all processes cease. | flag `status_reg[7]` exists, no halt | halt behaviour |
| `BootFromROM` | Sampled once before the first instruction. High: first fetch at the ROM entry. Low: wait for a link bootstrap. | `boot_en_i` (link boot) and `boot_iptr_i` (entry override) | add a `BootFromROM` select |
| `EventReq` | External event request, asynchronous. | absent | hardware event channel |
| `EventAck` | Taken high when both the event channel and the waiting process are ready; removed after `EventReq` goes low. | absent | hardware event channel |
| `EventWaiting` | Asserted by an `in` on the event channel; **not** by `enbc` in an ALT. | absent | hardware event channel |
| `LinkIn0-3`, `LinkOut0-3` | Serial links. | parallel lanes plus `link_serial` | wire pins in the SoC |

### 2.2 Internal RAM and address decode

| Pin | Role | Now | Phase 7 |
|---|---|---|---|
| `DisableIntRAM` | High: all internal addresses map to external memory. Not changed after reset. | absent | SoC/decode, not core |

### 2.3 Clock and system (Phase 8: the SoC / board)

| Pin | Role |
|---|---|
| `ClockIn` | 5MHz reference; the PLL multiplies it to the processor clock |
| `ProcSpeedSelect0-2` | PLL factor / processor speed (six valid settings) |
| `CapPlus`, `CapMinus` | PLL loop-filter capacitor; not modelled digitally |

The PLL is a clocking concern, so it belongs to the Phase 8 SoC wrapper, not
the core.

### 2.4 External memory interface (`mem_t425bus`, Phase 8)

`ProcClockOut`, `notMemS0-4`, `notMemWrB0-3`, `notMemRd`, `notMemRf`,
`RefreshPending`, `MemWait`, `MemConfig`, `MemReq`, `MemGranted`,
`MemnotWrD0`, `MemnotRfD1`, `MemAD2-31`.

The module also owns the post-reset sequence (datasheet §3.7 and figure 3.3):
a delay of 144 `ClockIn` periods, an external-configuration scan (144 periods),
36 configuration read cycles on external memory using the default
configuration, then eight refresh cycles. It holds the core in reset until the
sequence is done, then releases it to boot. If `Analyse` is high when `Reset`
goes low, the configuration and refresh cycles are skipped and the previous
configuration is reused.

## 3. Core semantics in detail

### 3.1 Reset and Analyse

`Analyse` halts the processor at the next descheduling point. The descheduling
instructions are `out`, `outbyte`, `outword`, `taltwt`, `tin`, `stoperr`,
`altwt`, `j`, `lend`, `endp` and `startp` (datasheet §3.8). After the halt the
registers hold the values in table 3.3 of the datasheet:

- `I` = `MemStart` when bootstrapping from a link, or the external-memory
  bootstrap address when bootstrapping from ROM;
- `W` = `MemStart` when bootstrapping from ROM, or the first free word above
  the link-loaded program;
- `A` = the value of `I` at the halt;
- `B` = the value of `W` at the halt, with the priority (the `W` descriptor);
- `C` = the ID of the bootstrapping link.

`testpranal` reports whether the processor was reset or analysed: it pushes
FALSE after a reset and TRUE after an `Analyse` halt. Before Phase 7 the
clone had no `Analyse` pin, so `testpranal` always pushed FALSE.

The flags `Error`, `HaltOnError` and `EnableJ0Break` are cleared at reset
unless `Analyse` is asserted; then they are preserved.

### 3.2 Error, ErrorIn and HaltOnError

`Error` is the OR of the internal `Error` flag and the `ErrorIn` input. The
flag is set by arithmetic overflow, division by zero, a bounds violation or
`seterr`. `testerr` clears it during execution. Ordinary reset also clears it,
while reset with `Analyse` asserted preserves it (T425 section 3.8).
`ErrorIn` changes the output pin but does not set the internal flag.

`HaltOnError` is a software flag. Once `Error` is set while `HaltOnError` is
set, every process ceases, but each process's state is preserved. Setting
`HaltOnError` after `Error` does not halt the machine.

Before Phase 7, the clone had the `Error` flag (`status_reg[31]`) and the
`HaltOnError` flag (`status_reg[7]`), but did not halt when both were set and
had no `ErrorIn` input. At that point `error_o` reported the decode-failure
halt, a different signal from the datasheet `Error` pin.

### 3.3 BootFromROM

`BootFromROM` is sampled once, before the first instruction after `Reset` goes
low (datasheet §3.5). With it high the processor starts at the ROM entry:

- execution starts at byte `#7FFFFFFE`; the first word fetch is at
  `#7FFFFFFC`, and its upper two bytes contain a backward jump into ROM;
- `W` (workspace) points to `MemStart`;
- the process is low priority.

With it low the processor waits for a link bootstrap. This is the same two-way
choice the current clone makes with `boot_en_i`, but the ROM path needs the
explicit entry address and workspace. The execute-in-place ROM access itself,
and the configuration scan that precedes it, are Phase 8 (`mem_t425bus`).

### 3.4 Hardware event channel

`EventReq` and `EventAck` form an asynchronous handshake between an external
event and one internal process (datasheet §6):

- while `EventReq` is high the event channel is ready to communicate;
- when a process executes an `in` on the event channel it is parked and
  `EventWaiting` is asserted high;
- when both the channel and the process are ready the processor takes
  `EventAck` high and schedules the process;
- `EventAck` is removed after `EventReq` goes low;
- `EventWaiting` is asserted only by an `in` on the event channel, not by
  `enbc` in an ALT;
- only one process may use the event channel at a time;
- `EventReq` must be low during reset, and `EventAck` is taken low by reset.

The event channel is additional to the four link channels. Before Phase 7,
address `#80000020` used the soft-channel path. Phase 7 added the hardware
handshake and the three pins.

### 3.5 Real-time timer and the tick architecture

The processor clock is an input, `clk_i`, at whatever rate the SoC supplies
(20, 25 or 30MHz for the three T425 speed grades). The core makes **no**
assumption about that rate. A separate `tick_i` input carries the 1µs timer
tick as a single-cycle pulse: the high-priority clock advances on each
`tick_i`, and the low-priority clock advances on every 64th tick through the
existing 6-bit phase divider. The 1:64 ratio is therefore structural, not a
function of the processor clock.

Real silicon derives the 1µs tick from the processor clock, so the SoC divides
`clk_i` by the speed grade (20 at 20MHz) to make `tick_i`. The datasheet's
`ClockIn` is a fixed 5MHz and `ProcSpeedSelect0-2` selects the processor
speed, so the ratio does not belong in the core.

Verification must stay deterministic, so the core also drives
`tmr_step_o`, a single-cycle pulse on each **quantum event**: an instruction
commit, a per-byte block-move or 2D-move step, and a process-running idle
iteration. These are the four events that advance the timer today. The
simulation corpus ties `tick_i` to `tmr_step_o`, so the golden model's quantum
schedule is reproduced exactly through the port; the real SoC leaves
`tmr_step_o` unconnected and drives `tick_i` from the 1µs divider.

This keeps `tick_i` the only thing the timer counts, so the core never assumes
a processor-clock rate, while the trace-diff keeps a model-independent tick
schedule. The default simulation ratio is 20:1 (the T425-20 speed grade);
`tests/` may vary it to 25:1 or 30:1 by changing the divider in the harness.

**Timing modes.** Two modes are planned, both keeping the trace-diff
invariant:

- **Fast mode** (the default today): one quantum per instruction.
  `tmr_step_o` pulses once per commit, so the tick schedule is independent of
  the processor clock.
- **Cycle-accurate mode**: each instruction takes its datasheet cycle count
  when running from internal RAM, so the SoC can drive `tick_i` at a true
  `clk_i` ratio. This needs the same cycle count in the golden model and the
  RTL, but not a copy of the Inmos microarchitecture.

The `tick_i` port supports both; only the source of the tick differs.


## 4. Integration testing with ISPY

`INMOS-ispy` (`github.com/philpem/INMOS-ispy`) is the Inmos network spy. It
lets a network of transputers be built in Verilator: one node receives a
message over a link and forwards it to the others, so a small network exercises
link boot, routing and the scheduler together. Phase 7 adds the repository as a
git submodule and a small wrapper that connects its link transport to the
Verilator model. The wrapper's shape is to be decided.

The Inmos functional test tool (`wotug.org`, checksrc) is noted for later; it
is not yet clear whether ISPY already covers that ground or what FTEST would
add, so FTEST is deferred pending a value assessment.

## 5. References

- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425): sections 3 to 6.
- `tests/test_start_buffer.py` and `tests/asm/sec_start.asm`: `start` soft reset,
  link re-arm and second-stage loading.
- `tests/test_t425_memory_boot.py`: execute-in-place ROM boot.
