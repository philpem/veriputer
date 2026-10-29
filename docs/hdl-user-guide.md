# HDL user guide

Use this guide to choose a top module, configure the core and connect it to
your HDL design. The RTL uses synthesisable Verilog-2001. Configuration
parameters take effect when you elaborate the design; software cannot change
the algorithm selections at run time.

The core implements T425 integer instructions, scheduling, timers and links.
Accurate instruction timing covers documented paths, rather than every
instruction and memory condition. FPGA mapping checks do not establish board
operation or a placed and routed clock frequency.

## Choose a top module

| Module | Use |
| --- | --- |
| `t425_memory_top` | Attached T425 pin controller, configuration and initial CPU hold; board supplies clocks and pads |
| `t425_hw` | Hardware integration with internal RAM and four parallel link lanes; omits trace ports |
| `t425_top` | Simulation and detailed integration checks; exposes instruction traces and write observation |
| `t425_core` | Custom integration where you supply the register, RAM and native memory interfaces yourself |
| `soc2`, `ispy2`, `ispy_net` | Simulation arrangements for multiple processors and network tests |

`t425_core`, `t425_top` and `t425_memory_top` default to
`ENABLE_OBSERVATION=0`. CPU, logical-write and FP observation outputs are zero
after reset; execution, timers and FP context remain active. `t425_top` also
gates its engine-write observation outputs. `t425_hw` fixes observation to zero.
Trace-consuming simulation harnesses explicitly select
`.ENABLE_OBSERVATION(1)`. Integrations migrating from the earlier enabled
default must add that parameter to retain CPU/write/FP observation streams.

`t425_core` and `t425_top` expose optional FP observation ports. With observation
enabled and the FPU included, `fp_trace_valid_o` marks an FP instruction's CPU commit (issue).
`fp_complete_valid_o` marks its completed result, which may arrive later during
independent integer execution. `fp_complete_pc_o` and `fp_complete_op_o`
identify that instruction; `fp_trace_wdesc_o` identifies its owning process at
completion. Consumers must associate completion with the queued issue rather
than the CPU instruction committing in the same cycle.

At completion, the 64-bit `fp_trace_fa_o`, `fp_trace_fb_o` and `fp_trace_fc_o`
values and `fp_trace_double_o[2:0]` describe the resulting stack. Tag bits 0,
1 and 2 correspond to FA, FB and FC; a set bit selects binary64, otherwise the
value uses its low 32 bits. Hidden NOROUND precision is retained internally.
`fp_trace_round_o[1:0]` encodes nearest (0), zero (1), positive infinity (2)
and negative infinity (3). `fp_trace_error_o` is FP_Error. With observation
disabled, the outputs are zero after reset. The hardware wrappers leave these observer outputs unconnected. See
[FP verification](verification.md#t805-fpu-stack-and-data-movement) for JSONL
capture, cancellation and comparison.

Start with `t425_hw` for a hardware design. Its link ports carry parallel bytes
and acknowledgements. Connect a `link_serial` adaptor to each lane when you
need a serial wire interface. For a host in the same clock domain, connect
[`c012_parallel`](#direct-c012-parallel-host-interface) directly to a lane.

`t425_hw` exposes the native external-memory interface by default. Connect a
memory backend before executing external code or accessing external data.
`t425_top` retains the legacy zero-read placeholder by default for existing
simulation harnesses; select `MEMORY_NATIVE` to use its external ports.
The attached physical-memory path and remaining board work are described in the
[attached controller interface](#attach-the-physical-memory-controller).

## Common configuration parameters

`t425_hw` and `t425_top` expose the following parameters:

| Parameter | Default | Effect and tradeoff |
| --- | --- | --- |
| `DEVICE_ID` | `0` | Product identity returned by `lddevid`; external TVS2 T425C qualification selects `2` |
| `INT_RAM_WORDS` | `1024` | Internal memory capacity in 32-bit words; increasing it uses more RAM resources |
| `INCLUDE_TEST_OPS` | `1` | Enables the undocumented register-test instruction group used by diagnostic software |
| `INCLUDE_T800_OPS` | `0` | Enables additional integer instructions, including MOVE2D, CRC, bit operations and `wsubdb`; does not add a floating-point unit |
| `INCLUDE_T805_FPU` | `0` | Selects T805 FP instructions, arithmetic/conversions, stack and rounding/error state, CPU overlap and priority auxiliary context; requires `INCLUDE_T800_OPS=1` |
| `SELF_TICK` | `0` in `t425_hw`, `1` in `t425_top` | Selects an external timer pulse or the simulation's virtual execution ticks |
| `SYNC_TICK` | `0` | Synchronises an external tick input from another clock domain |
| `ACCURATE_INSTRUCTION_TIMING` | `0` | Adds reference overhead on supported stock paths; `1` enables it |
| `MEMORY_BACKEND` | `MEMORY_NATIVE=1` in `t425_hw`, `MEMORY_LEGACY_STUB=2` in `t425_top` | Selects the external-memory interface; `MEMORY_T425=0` is reserved and currently rejected |
| Algorithm selectors | `0` | Choose the implementations described below |

An omitted instruction group takes the unimplemented-opcode error path. It
does not silently act as a no-op. Enable `INCLUDE_T800_OPS` if your application
or verification firmware uses that group, even when targeting the T425.

The raw `t425_core` also exposes `DEVICE_ID`, default zero, for `lddevid` and
`VIRTUAL_TICK`, default one, for the timer policy. Public wrappers pass
`DEVICE_ID` through and set `VIRTUAL_TICK` from `SELF_TICK`. Named identity
constants live in `rtl/t425/t425_device_ids.vh`; the simulation and TVS runners
accept names such as `--device-id T425C` as well as numeric values. Selecting
an identity changes the reported number without selecting revision behaviour
or an FPU. See [Device identity and diagnostic scope](design/device-identity.md).

### Native external memory

Set `MEMORY_BACKEND=MEMORY_NATIVE` and connect these ports in the processor
clock domain:

| Port | Direction | Meaning |
| --- | --- | --- |
| `ext_mem_req_o` | Output | A captured external transfer is pending |
| `ext_mem_addr_o` | Output | 32-bit byte address |
| `ext_mem_wr_o` | Output | One for a write, zero for a read |
| `ext_mem_wbe_o` | Output | Write byte enables; bit zero selects the least-significant byte |
| `ext_mem_wdata_o` | Output | Write data |
| `ext_mem_ready_i` | Input | Complete the pending transfer at the rising clock edge |
| `ext_mem_rdata_i` | Input | Read data valid at the completion edge |

The wrapper captures each request before exposing it. Address, operation,
byte enables and write data remain stable until completion. The backend may
complete at the first rising edge with request asserted, or hold completion
low for any number of clocks. Apply a write once at its completion edge.
Ignore completion when request is low. The request drops after completion;
a new transfer is captured on a later edge. No combinational response in the
original CPU arbitration cycle is required.

Return the 32-bit word containing `ext_mem_addr_o`; use address bits 31 to 2
for a word array. Requests may carry a byte offset, including ROM entry at
`0x7ffffffe`. Write data and byte enables refer to the lanes of that containing
word, rather than a word starting at the unaligned byte address.

Only one external transfer is outstanding. CPU requests win ties, but cannot
steal an external transfer already owned by the link engine. Internal-RAM
work uses separate ports and can proceed while external memory waits.
Reset cancels the pending handshake; reset the backend's transaction state
with the same reset, while preserving memory contents as your system requires.

An adapter to another clock domain must provide its own request/response
bridge. These ports provide memory transactions, without T425 pin timing,
configuration scans or refresh. A backend that never responds leaves the
request pending. Accurate instruction timing adds no artificial T425 bus
waits to this interface.

### Internal memory

The default 1,024 words provide 4 KB at `0x80000000`. The first `0x70` bytes
contain reserved registers and scheduler state; ordinary user RAM begins at
`0x80000070`. The upper boundary is
`0x80000000 + 4*INT_RAM_WORDS`.

`INT_RAM_WORDS` accepts any whole number from 0 to 536,870,911. The depth
need not be a power of two. The upper bound keeps the exclusive end of the
MinInt-based RAM window within the 32-bit address space; available FPGA RAM
imposes a much smaller practical limit.

The count includes the reserved 112 bytes below `MemStart`. Thus 28 words
provide no CPU user RAM, 29 words provide one user word, and 1,537 words
provide 6,036 bytes of user RAM. Zero retains the separate architectural
register and link banks. It does not emulate every effect of the physical
`DisableIntRAM` pin. You need a real external backend to use zero user RAM
for an application. Review bootstrap software and workspace allocation after
changing the depth; the workspace address does not adjust automatically.

Control reset preserves memory contents. CPU software and engine DMA access
memory through their ordinary ports. CPU tests use ROM or parallel-link boot;
there is no public image-loader port or injected instruction/workspace entry.

Focused simulation checks cover zero, tiny sizes around the reserved page,
odd depths of 257, 1,001 and 1,537 words, the default 1,024 words, and larger
depths of 4,097 and 8,193 words. Use
`scripts/check_fpga.py --memory-only --ram-words 257 1001 1537 4097` to
check representative odd-depth BRAM inference. Tiny arrays may map to
registers or distributed RAM instead. Whole-wrapper FPGA checks use the
default 1,024 words. These checks do not establish a placed-and-routed design
or prove that every addressable depth fits a device.

For Quartus II 13, run the separate Cyclone II mapping check:

```sh
python3 scripts/check_quartus_ram.py --quartus-sh quartus_sh
```

You can instead select an existing tool container with
`--docker-image t425-quartus:13.0sp1`. The script retains sources, hashes,
commands, logs and results in a fresh directory below
`sim/build/quartus-ram/`; `--output-dir` selects another location. It requires
32,768 inferred RAM bits and at most 256 controller registers for the default
1,024-word `mem_core`. Missing tools and mapping failures are errors. This
optional vendor check performs synthesis only; it does not fit the complete
processor or establish timing.

### Timer source

For elapsed-time behaviour, set `SELF_TICK=0` and provide a one-clock pulse
every microsecond on `tick_i`. The high-priority timer advances on each tick;
the low-priority timer advances every 64 ticks. For a same-domain clock of
20 MHz, for example, pulse `tick_i` once every 20 processor clocks.

Keep `SYNC_TICK=0` when the pulse comes from a divider using `clk_i`. Use
`SYNC_TICK=1` when the input comes from another clock domain, and ensure the
input pulse is long enough for the destination clock to sample it. The
synchroniser adds latency; it does not convert an arbitrary narrow pulse into
a reliable event.

`SELF_TICK=1` advances virtual time at execution checkpoints. It supports the
deterministic golden-model trace tests, but it is not an elapsed-time clock
for comparing accelerated instructions or measuring link throughput.

## Algorithm selections

Named integer constants are defined in `rtl/t425/t425_algorithms.vh`. Include
that file inside your module body if you want to use the names in an instance.
Numeric values work without the include. The include has no global guard
because each module needs its own local constants.

For example, use these parameter overrides on your `t425_hw` instance for
stock algorithms with the additional instructions and accurate timing:

```verilog
// Parameter overrides; connect the instance ports in your board wrapper.
t425_hw #(
    .INCLUDE_T800_OPS(1),
    .SELF_TICK(0),
    .SYNC_TICK(0),
    .ACCURATE_INSTRUCTION_TIMING(1),
    .SHIFT_ALGORITHM(0),
    .MUL_ALGORITHM(0),
    .DIV_ALGORITHM(0),
    .CRC_ALGORITHM(0),
    .NORM_ALGORITHM(0),
    .BITCNT_ALGORITHM(0),
    .MOVE2D_ALGORITHM(0)
) processor (/* your port connections */);
```

To keep the same timing policy for other instructions while accelerating
multiplication and division, change `MUL_ALGORITHM` to `2` and
`DIV_ALGORITHM` to `2`. Review the resource table before selecting that pair.

| Parameter | Default value and name | Alternatives |
| --- | --- | --- |
| `SHIFT_ALGORITHM` | `0`, `SHIFTER_SERIAL` | `1`, `SHIFTER_BARREL` |
| `MUL_ALGORITHM` | `0`, `MULTIPLIER_SHIFT_ADD` | `1`, `MULTIPLIER_BOOTH_RADIX4`; `2`, `MULTIPLIER_INFERRED_DSP` |
| `DIV_ALGORITHM` | `0`, `DIVIDER_NONRESTORING` | `1`, `DIVIDER_NONRESTORING_2BIT`; `2`, `DIVIDER_NONRESTORING_4BIT` |
| `CRC_ALGORITHM` | `0`, `CRC_SERIAL` | `1`, `CRC_PARALLEL` |
| `NORM_ALGORITHM` | `0`, `NORMALIZER_SERIAL` | `1`, `NORMALIZER_CLZ_BARREL` |
| `BITCNT_ALGORITHM` | `0`, `BITCOUNTER_SERIAL` | `1`, `BITCOUNTER_PARALLEL` |
| `MOVE2D_ALGORITHM` | `0`, `MOVE2D_T425` | `1`, `MOVE2D_FAST` |

Use only the listed values. The default selections retain the stock execution
algorithms or timing policy. They do not always produce the smallest FPGA
implementation: the parallel bit counter, for example, mapped to fewer LUTs
and flip-flops than the serial block.

Nonzero selections bypass artificial timing padding for the affected
instructions, including with `ACCURATE_INSTRUCTION_TIMING=1`. They still take
the clocks needed by their datapath and instruction completion. Unrelated
instructions retain their selected timing behaviour.

### Execution costs

These counts start at acceptance of the final opcode and end at instruction
retirement. Prefixes, fetch waits, memory contention and interrupt service
add time. The table gives typical supported paths, not a complete timing model.

| Operation | Default with accurate timing | Faster selection |
| --- | --- | --- |
| SHL, SHR | `n+2` clocks, one bit per clock | Barrel: one clock |
| LSHL, LSHR | `n+3` below 32; `n-28` for 32 through 64 | Barrel: one clock |
| MUL | 38 clocks | Booth: 18; inferred DSP: four |
| LMUL | 33 clocks | Booth: 18; inferred DSP: four |
| FMUL | 35 or 40 clocks, depending on rounding | Booth: 18; inferred DSP: four |
| DIV, REM, LDIV | 39, 37 and 35 clocks respectively | Two-bit: 19; four-bit: 11 |
| CRCWORD, CRCBYTE | 35 and 11 clocks respectively | Parallel: one clock |
| NORM | `n+5` below 32; `n-26` for 32 through 63; three for zero | CLZ/barrel: one clock |
| BITCNT | `bit_length(A)+1` for nonzero A; one for zero | Parallel: one clock |
| Aligned internal MOVE2D | `(2*p+23)*r`, where `p` is words per row and `r` is rows | FAST: `2*p*r+r+9` |
| MOVE2DINIT | Eight clocks | FAST: six |

PROD can finish early on the iterative multipliers. The DSP option takes four
clocks even for a tiny operand, so it is not always the quickest choice for
PROD. See [Architecture](architecture.md) for the operand-dependent counts.

With global accurate timing disabled, iterative blocks retain their natural
multi-clock execution. For example, serial MUL takes 33 clocks and serial
division takes 35. Disabling padding does not make them single-cycle blocks.

MOVE2D's fixed counts cover uninterrupted, complete aligned rows in internal
RAM with `SELF_TICK=0`. Partial words, unaligned rows, external ranges and
virtual-tick operation retain the byte path. The FAST selector changes padding,
not the data-transfer algorithm. A 64-byte row takes 55 T425 accurate clocks
or 42 fast clocks; four such rows take 220 or 141 clocks.

There is no BITREV algorithm selector. The implementation retains parallel
reversal and adds the reference 36-clock or `n+4` timing when accurate mode
applies. The [findings and decisions](decisions.md#parallel-bitrev)
record why a serial option was not adopted.

### Approximate FPGA resource tradeoffs

The following standalone mappings used Yosys 0.52 for Xilinx 7-series.
Flip-flop counts exclude registers packed inside DSP blocks. These figures
help compare alternatives; they are not additive whole-core budgets.

| Block | Selection | LUTs | External flip-flops | DSP blocks |
| --- | --- | ---: | ---: | ---: |
| Long shift | Serial | 150 | 72 | 0 |
| Long shift | Barrel | 675 | 0 | 0 |
| Multiplier | Shift-add | 372 | 233 | 0 |
| Multiplier | Booth | 458 | 233 | 0 |
| Multiplier | Inferred DSP | 167 | 163 | 4 |
| Divider | Serial | 201 | 200 | 0 |
| Divider | Two-bit | 269 | 198 | 0 |
| Divider | Four-bit | 404 | 195 | 0 |
| Normaliser | Serial | 91 | 72 | 0 |
| Normaliser | CLZ/barrel | 393 | 0 | 0 |
| Bit counter | Serial | 146 | 65 | 0 |
| Bit counter | Parallel | 58 | 0 | 0 |

Booth and grouped division use more logic to reduce iteration clocks. The DSP
multiplier uses generic Verilog multiplication expressions rather than vendor
primitives; inference depends on your tool and FPGA family. Serial CRC avoids
the long combinational recurrence of the parallel version.

Whole-core sharing and FPGA packing can change these tradeoffs. Fewer
instruction clocks do not guarantee faster elapsed time if the selected
datapath lowers the maximum processor clock. Check synthesis and timing for
your actual configuration. See [Verification](verification.md) for the mapping
scope and other FPGA-family measurements.

## Connect clocks, reset and service pins

`rst_i` is synchronous and active high. Assert it across a rising edge of
`clk_i`. Provide board reset conditioning outside the core. Reset cancels
pending execution and transfers; it does not initialise all RAM or provide a
physical power-on circuit.

Connect `analyse_i`, `errorin_i` and `eventreq_i` to their service inputs.
Tie unused inputs low. `eventreq_i` is an asynchronous request; keep it
asserted until `eventack_o` acknowledges it. `eventwaiting_o` reports a process
waiting on the event channel. `error_o` reports the fatal unimplemented-opcode
state; it is not the processor's sticky Error flag. `errorpin_o` implements the
datasheet Error pin by combining that flag with `errorin_i`.

`halted_o` reports scheduler idle or a halted execution path. It is not a
program-completion handshake; a program waiting for input may be idle and
resume later.

## Connect links and choose a bit rate

Each parallel lane has an eight-bit data bus, valid and acknowledgement in
both directions. Hold valid and data stable until acknowledgement. An offered
byte remains owned by the transport until it is acknowledged. Connect unused
receive-valid and transmit-acknowledgement inputs low.

The parallel interface does not itself select a 5, 10 or 20 Mbit/s serial rate.
For serial links, instantiate `link_serial` and choose:

| Parameter | Default | Constraint |
| --- | ---: | --- |
| `CLKS_PER_BIT` | 4 | At least four processor clocks per serial bit |
| `OVERSAMPLE` | 4 | Positive receiver sample count that divides `CLKS_PER_BIT` |

The serial bit rate is `clock_frequency / CLKS_PER_BIT`. At 40 MHz, a divider
of four gives 10 Mbit/s. At 80 MHz, the same divider gives 20 Mbit/s. These are
divider examples, not validated maximum core clocks. Data framing,
acknowledgements and software feeding the link reduce useful byte throughput.

With a shared 20 MHz clock, the minimum divider of four gives 5 Mbit/s. To use
a faster serialiser clock while keeping the processor at that frequency, you
need a clock-domain bridge for the parallel data and acknowledgement signals.
The wrappers do not supply that bridge.

The serialiser waits for the wire acknowledgement before acknowledging a
transmitted parallel byte. On reception it holds a byte until the engine
accepts it, then sends the wire acknowledgement. Preserve that backpressure
when connecting your own transport.

### Host link adaptors

The C011 and C012 adaptors are separate modules; they are not enabled by a
processor parameter. `c011_serial` selects its host interface with `MODE=1`
for peripheral operation or `MODE=2`, the default, for bus operation. Choose
the mode when you elaborate the design. `c012` supplies its own host
interface. Both expose `CLKS_PER_BIT` and `OVERSAMPLE` with defaults of four,
using the same serial link rate and sampling constraints described above.

### Direct C012 parallel host interface

Use `rtl/adapters/c012_parallel.v` to connect a C012-compatible host register
bus directly to one core link lane. It shares the register front end with
`c011_mode2` and removes both serialisers from the host-to-core path. The
register map and interrupts follow [SGS-Thomson Microelectronics
(1995b)](reference.md#sgs-thomson-c012), sections 5.1–5.8.

The following integration excerpt connects all six Link0 signals. Connect the
remaining `t425_hw` ports for your memory, timer and boot configuration.
`host_d_i`, `host_d_o` and `host_d_oe` are the split host data bus; implement
bidirectional pads or an internal bus connection at the enclosing boundary.

```verilog
wire [7:0] core_to_host_d, host_to_core_d;
wire core_to_host_valid, core_to_host_ack;
wire host_to_core_valid, host_to_core_ack;

t425_hw u_cpu (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .link0_out_d_o(core_to_host_d),
    .link0_out_valid_o(core_to_host_valid),
    .link0_out_ack_i(core_to_host_ack),
    .link0_in_d_i(host_to_core_d),
    .link0_in_valid_i(host_to_core_valid),
    .link0_in_ack_o(host_to_core_ack)
    // Connect the remaining processor ports for your design.
);

c012_parallel u_host_link (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .d_i(host_d_i),
    .d_o(host_d_o),
    .d_oe(host_d_oe),
    .rs_i(host_rs_i),
    .rnotw_i(host_rnotw_i),
    .cs_n_i(host_cs_n_i),
    .input_int_o(host_input_int_o),
    .output_int_o(host_output_int_o),
    .lnk_tx_d_o(host_to_core_d),
    .lnk_tx_valid_o(host_to_core_valid),
    .lnk_tx_ack_i(host_to_core_ack),
    .lnk_rx_d_i(core_to_host_d),
    .lnk_rx_valid_i(core_to_host_valid),
    .lnk_rx_ack_o(core_to_host_ack)
);
```

The adaptor, core and host bus controls must share `clk_i`. Assert their
synchronous, active-high reset together to discard outstanding traffic. An
asynchronous host bus requires a separate clock-domain bridge. This module
does not reproduce the original C012's asynchronous pin timing.

For each host transaction, set `rs_i` and `rnotw_i` before the clock edge that
samples `cs_n_i` low. Keep chip select low for at least one rising clock edge
and high for at least one rising clock edge between transactions. Register
selection is latched at the sampled falling edge of chip select. For writes,
keep `d_i` valid through the rising clock edge that samples chip select high.
For reads, sample `d_o` after the edge that selects the register, while chip
select remains low and `d_oe` is high.

| `rs_i` / byte offset | Read (`rnotw_i=1`) | Write (`rnotw_i=0`) |
| --- | --- | --- |
| `0` | Input data | Invalid |
| `1` | Invalid | Output data |
| `2` | Input status | Input interrupt enable |
| `3` | Output status | Output interrupt enable |

The enclosing host bus decoder chooses the base address and maps its byte
offset to `rs_i`. In each status register, bit 0 is the flag and bit 1 is the
interrupt enable; bits 7:2 read as zero. Input bit 0 means data present;
output bit 0 means output ready. Write `0x02` to enable an interrupt or
`0x00` to disable it, leaving the flag unchanged. Each interrupt is the AND
of its flag and enable. Reset clears both enables and data-present, and sets
output-ready. The data bus drives only during a selected valid read.

Poll output-ready before writing output data. The adaptor holds that byte
and its valid signal until the core consumes it; output-ready remains low
until the core acknowledges it. Poll data-present before reading input data.
A read clears data-present once, and the adaptor acknowledges the core only
after chip select returns high. This keeps the read value stable even when
the core has its next byte ready immediately. On the edge that samples an
acknowledgement, the peer must retire the byte: lower valid or advance to the
next byte. Continuous valid across acknowledged bytes is supported, including
consecutive identical bytes in boot peek replies.

This path has no serial framing or 5, 10 or 20 Mbit/s rate limit. Throughput
depends on the host bus cycles and core consumption; maximum clock frequency
requires separate FPGA placement and timing measurements. Board address
decoding and reset, analyse and error registers for a complete Inmos-style
host card remain integration work.

## Select a boot path

Keep `bootfromrom_i` stable through reset. High selects instruction byte
`0x7FFFFFFE`; the first bus read is the aligned word at `0x7FFFFFFC`, starting
at byte offset 2. The ROM workspace is `MemStart`, at low priority. Low selects
link bootstrap: the engine loads code at `0x80000070` and releases the core
after the count-load sequence. `boot_done_o` reports completion of that load.
Bootstrap software establishes its application workspace.

`memory_init_hold_i` on `t425_core`, `t425_top` and `t425_hw` holds initial
CPU fetch, prefetch and process slice accounting in either boot mode. Tie it
low when no separate memory initialisation is required. Otherwise assert it
from reset until memory is ready; do not reassert it after execution starts.
Global timers, link receive and engine register accesses remain live during
this hold. `t425_memory_top` connects it to CPU-domain memory readiness. Link
load completion and its workspace/channel adoption remain independent.

ROM entry requires a real external ROM backend. The wrapper's zero-read
placeholder cannot provide it. Review workspace and memory requirements for
the chosen boot software as well as the entry address. See the boot and service
sections of [Architecture](architecture.md).

## Validate your configuration

Run the repository gates before integrating changed RTL:

```sh
make smoke
make test
make synth-check
```

`make synth-fpga` checks internal RAM inference on its documented profiles.
It stops before full logic mapping and does not prove device fit or timing.
The FuseSoC descriptor is `rtl/t425/t425.core`. Its default target exposes
`t425_top` with observation disabled by default and virtual ticks; enable
`ENABLE_OBSERVATION` when consuming traces. Its `synth` target uses the
hardware boundary `t425_hw` with external ticks. Both expose all
public parameters. The synthesis target performs Xilinx 7-series RAM inference
before full logic mapping; it does not prove device fit or timing.

```sh
fusesoc --cores-root=rtl/t425 run --target=synth \
  --build-root=sim/build/fusesoc philpem:t425:top
```

The `lint` target elaborates the simulation boundary with Verilator.
Use FuseSoC 2 with the Edalize flow API. `make hdl-check` checks both exported
targets; install FuseSoC, Verilator and Yosys before running it. The Makefile gates remain the
maintained regression and generic synthesis path.

Simulation and external TVS builds expose the selections through these options:

| Option | Accepted values |
| --- | --- |
| `--shift-algorithm` | `serial`, `barrel` |
| `--mul-algorithm` | `serial`, `booth`, `dsp` |
| `--div-algorithm` | `serial`, `two-bit`, `four-bit` |
| `--norm-algorithm` | `serial`, `parallel` |
| `--bitcnt-algorithm` | `serial`, `parallel` |
| `--move2d-algorithm` | `t425`, `fast` |

Both runners accept `--crc-algorithm serial|parallel`. The runners separate accelerated build caches, and TVS
executable provenance checks prevent replaying results with a different
configuration. Use `--help` for the complete command options.

Use an external TVS directory rather than copying the suite into the
repository. See [Verification](verification.md) for commands, result matrices
and timing measurements.

## External memory development

The hardware wrapper exposes the implemented `MEMORY_NATIVE=1` request/ready
backend. Existing `t425_top` and `t425_hw` wrappers continue to reject
`MEMORY_T425=0`; use the explicit `t425_memory_top` wrapper to attach the
implemented T425 configuration, refresh and DMA controller through native ports.

The packaged `mem_t425bus` and `mem_t425_bridge` modules provide a standalone
normal-cycle timing foundation, used by the explicit memory wrapper.
Connect their separate pad input/output signals through a board adapter;
`pad_oe_o[3:0]` controls the four byte lanes. The controller takes a 2×
processor clock and direct T1–T6 durations of 1–4Tm. Its first clock edge after
synchronous reset release must align with a processor rising edge. Both bridge
clocks must run during common reset for at least two edges in each domain.

Hold each request until ready and provide a sampled low before the next request.
The bridge provides the controller's low rearm gap and holds processor ready
for a full cycle. The fastest pin cycle is three processor clocks, while the
tested bridge transaction takes nine clocks including synchronization overhead.
Board timing constraints remain necessary for the bundled payload paths.

Configure the standalone sequencer with these constants. A Tm is half a
processor clock period. These selections change emitted bus timing; they do
not change processor instruction-algorithm settings.

| Parameter | Default | Accepted values and effect |
|---|---|---|
| `T1_TM` through `T6_TM` | 4 each | 1–4 Tm per state. Shorter cycles require faster memory and adequate board setup/hold margins. An odd sum adds one Tm of E. |
| `EARLY_WRITE` | 0 | 0 starts byte write strobes in T4; 1 starts them in T3. Both end at the trailing edge of T5. |
| `S1_TM` | 31 | 0–31 Tm from T2, clipped at the end of T6/E. Zero keeps S1 inactive. |
| `S2_DELAY_TM`, `S3_DELAY_TM` | 30 each | 0–31 Tm: positive values delay assertion from T2; zero uses the special waveform described below. A delay beyond T5 keeps the strobe inactive. |
| `S4_DELAY_TM` | 18 | Same 0–31 Tm range and zero waveform. |

The defaults emit the normal-cycle timings from datasheet table 5.9's
MemAD31 row. Periodic refresh uses the supplied ClockIn ticks; these defaults
do not automatically start an initial refresh block or reset configuration. For read
cycles, supply valid `pad_data_i` by the trailing edge of T5. Address output
uses all four byte lanes in T1/T2; write data uses only the lanes selected by
`wbe_i`, and read data releases every output lane from T3.

The standalone bus provides explicit manual refresh/dummy burst primitives;
the attached scheduler starts its initial eight-cycle block and performs the
strap/ROM scan. External DMA ownership is implemented. Static custom fields and named
presets select standalone reset defaults; its static PINS source is rejected.


Connect `mem_wait_i` to the external wait signal, or tie it low for memory that
never requests waits. High at the eligible processor falling sample extends T4.
After a wait is inserted, low at a falling sample permits T5 on the next rising
edge; reassertion during EW continues waiting. S1 keeps its configured duration,
while the other active cycle strobes extend to the final T5 edge.

The controller samples the declared processor-falling boundary directly on its
2× clock. Board logic must meet the wait pin's setup/hold requirements; an extra
synchroniser changes that sampling contract. Simulation tests establish the
digital waveform, rather than electrical timing margins. CPU-visible latency
includes the existing native adapter and bridge as well as the extended pin
cycle. The CPU core and native bus retain their existing timing and interface.


### Static timing presets and zero strobes

The standalone `mem_t425bus` accepts `MEMORY_CONFIG_SOURCE=2` for custom
parameters and `=1` for a named preset. Source `=0` remains reserved for the
pin/ROM startup scan. These selectors do not enable the production T425 backend.

Include `t425_memory_presets.vh` inside the instantiating module to use the
named constants. For example, `MEMORY_CONFIG_SOURCE=MEMORY_CONFIG_PRESET` and
`MEMORY_PRESET=MEMORY_PRESET_MEMAD8` select the fast SRAM preset. The table 5.9
presets are physical IDs 0–15 and 31; direct IDs 16–30 are rejected. Preset
selection overrides all custom T-state, strobe, write-mode and refresh fields.
The default custom parameters match preset 31. Static selection skips the
authentic pin/ROM scan and its reset delays.

Each T-state duration is 1–4 Tm. S1 is a 0–31 Tm low duration from T2; zero
leaves it inactive. S2–S4 accept 0–31: positive values delay assertion from T2
and release at final end-T5. Zero selects the special waveform in table 5.3
note 7 and figure 5.19: low through T1–T5, high for the first actual T6 Tm,
then low for any remaining T6/E. Idle and reset are high by this implementation's
portable ownership convention. That idle level is not a measured silicon claim.

`REFRESH_ENABLED` selects periodic operation for custom fields: 0 disables it,
1 enables it. `REFRESH_CLOCKIN_PERIODS` defaults to 72 and accepts 18, 36, 54
or 72 when enabled. A disabled interval is ignored. Preset selection overrides
both fields; presets 8 and 9 disable refresh. A shorter pin cycle increases the
attached memory's setup/hold demands; choose it from the board's memory timing
budget. The CPU's native bus handshake remains unchanged.

### Periodic refresh ports

| Port | Direction | Contract |
|---|---|---|
| `clockin_tick_i` | Input | One-controller-cycle pulse per 5 MHz reference period, synchronous to the 2× controller clock. Keep it low in reset. |
| `not_mem_rf_o` | Output | Active-low refresh strobe, from the second R interval through T6/E. |
| `refresh_pending_o` | Output | Pending refresh, published on a processor rising boundary and consumed at refresh T1. |

The board wrapper owns the reference tick schedule. For a 20 MHz processor /
40 MHz controller, pulse every eight controller edges; for 22.5/45 MHz, every
nine. Non-integer ratios require an exact rational schedule. This input is an
enable, not a separate or fabric-generated clock. Tie it low only when testing
normal-cycle timing without a reference source; deployed periodic refresh
requires the declared 5 MHz schedule.

Periodic refresh waits for a captured normal cycle to finish, then takes two R
intervals and the configured T1–T6/E cycle. It never asserts normal `ready_o`.
Hold normal request and payload stable while waiting for the external bus;
internal RAM operation does not use this ownership path. Refresh drives its
row address in the second R through T2, then releases all byte lanes. D0=1,
D1=0, MemAD2–11=row, MemAD12–30=1 and MemAD31=0. Read/write-byte strobes
remain inactive. S0–S4 and wait/EW timing are shared with normal cycles; zero
S2–S4 remain inactive during R by a documented ownership convention.

The counter model starts reference cadence and the ten-bit row at zero.
Reference cadence reloads at each deadline; overdue events coalesce into one
pending cycle. Rows wrap at 1024 and advance on completed refresh. A deadline
at refresh T1 is consumed by that starting cycle. These are implementation
conventions, not measured silicon counter behaviour. Reset cancels and reseeds
this model. Initialisation, configuration and Analyse retention are provided by the
attached scheduler described below. External DMA ownership is implemented; backend0 stays
rejected in the existing wrappers.

## Attach the physical memory controller

Use `t425_memory` behind the existing native ports, or `t425_memory_top` to
compose the core, startup hold and memory attachment without loader or trace
ports. The latter forwards the `t425_hw` core options and fixes its internal
core backend to `MEMORY_NATIVE`. Existing `t425_top`/`t425_hw` still reject
`MEMORY_T425=0`; the new wrapper does not change that selector.

| Memory parameter | Default | Contract |
|---|---|---|
| `MEMORY_CONFIG_SOURCE` | `MEMORY_CONFIG_PINS=0` | Pin strap/ROM scan in the attached scheduler; `PRESET=1` and `PARAMETERS=2` select direct static fields. The standalone pin controller still rejects PINS0. |
| `MEMORY_PRESET` | `31` | Named physical preset ID 0–15 or 31. Direct invalid selections fail elaboration; invalid physical straps 16–30 select default 31. |
| `POST_CONFIG_CLOCKIN_PERIODS` | `0` | Explicit unquantified post-delay model default, measured in supplied ClockIn events. |
| `T1_TM`…`T6_TM` | `4` each | Physical Tm durations 1–4 in PARAMETERS mode. |
| `S1_TM` | `31` | S1 low duration; zero disables S1. |
| `S2_DELAY_TM`, `S3_DELAY_TM`, `S4_DELAY_TM` | `30`, `30`, `18` | Leading delays; zero has the qualified first-T6 special waveform. |
| `EARLY_WRITE` | `0` | Late write by default; direct presets override this field. |
| `REFRESH_ENABLED`, `REFRESH_CLOCKIN_PERIODS` | `1`, `72` | Selected periodic refresh and one of 18, 36, 54 or 72 ClockIn periods. Presets 8 and 9 disable refresh. |

Direct modes skip the strap and 36-read scans, apply their fields together and
retain the initial eight physical or quiet cycles. They have shorter startup
than PINS mode. Timing-field loads are a controller ownership interface;
software cannot reprogram these fields through the CPU.

`t425_memory` names the processor clock `cpu_clk_i`; `t425_memory_top` retains
`clk_i`. Both use `tm_clk_i` at twice processor rate and `clockin_ce_i` for an
exact synchronous event per 5 MHz ClockIn period. Board clock logic supplies the
clock relationship, phase/reset alignment and rational event schedule. Neither
module creates clocks or contains a PLL. `tick_i` on the composed wrapper remains
the separate processor timer input.

| Port group | Contract |
|---|---|
| `power_rst_i`, `rst_i`, `analyse_i` | Active-high power initialisation, ordinary raw reset and Analyse configuration reuse. Both clocks must run and sample reset for at least two edges. |
| `mem_req_i`, `mem_addr_i`, `mem_wr_i`, `mem_wbe_i`, `mem_wdata_i`; `mem_ready_o`, `mem_rdata_o` | Native transaction ports on `t425_memory`, synchronous to the processor clock. The composed wrapper connects them internally. |
| `mem_config_i`, `mem_wait_i` | Pin configuration and wait inputs with their documented sampling apertures. |
| `pad_data_i`, `pad_data_o`, `pad_oe_o` | 32-bit input/output and per-byte output enables. A board adapter provides actual pads or inout pins. |
| `not_mem_rd_o`, `not_mem_wrb_o`, `not_mem_s_o`, `not_mem_rf_o` | Read, byte-write, S0–S4 and refresh strobes. |
| `memory_ready_o` | CPU-domain synchronised startup readiness; drives the independent initial CPU hold. |
| `retained_config_valid_o`, `retained_config_invalid_o`, `config_wait_limit_o`, `config_active_o` | Tm-domain status levels. Board consumers must synchronise them or use a constrained related-clock sampling contract. |
| `boot_done_o` | Composed wrapper's existing link count-load completion; independent of memory readiness. |

The model's release anchor is the first Tm edge sampling raw reset low. A
ClockIn event coincident with that edge is ignored; subsequent events start the
144 count. Strap transitions occur at internal-window events 64, 66, …, 126 and
are sampled on the next Tm edge. This digital convention requires board review.
MemConfig for external reads is sampled directly at actual end of T5; an extra
synchroniser must not silently move that aperture. The native bridge retains
its bundled-data clock constraints and adds response latency. Pin-cycle length
does not establish processor-visible access latency.

The attachment implements logical configuration, normal cycles and refresh.
External DMA ownership is included. Board PLL/pads/constraints and physical
timing qualification remain separate work. A configuration read lasting more than 14 active ClockIn
events raises `config_wait_limit_o`; it is not clipped and no native success is
fabricated. The physical bound and its event-phase quantisation require board
qualification ([SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425),
section 5.7.2, printed page 35).


### Controller ownership API

The low-level `mem_t425bus` control ports belong to its `clk_i` domain, at
one edge per Tm. They are not CPU configuration registers or a multi-bit
clock-domain crossing interface. `t425_memory` supplies these controls
internally; a different owner must provide the same transaction discipline.

| Port | Contract |
|---|---|
| `config_load_i`, `config_fields_i[46:0]` | Present a complete candidate; keep it stable until an edge with load and ready high, then deassert load. |
| `config_ready_o` | High outside reset when no transaction or R prefix is active; independent of candidate validity. |
| `config_loaded_o`, `config_error_o` | One-cycle success or invalid-candidate event after idle acceptance. Busy loads produce neither event. |
| `manual_refresh_req_i` | Hold until final done, then supply a sampled low before another request. It rearms independently of normal `req_i`. |
| `manual_refresh_dummy_i`, `manual_refresh_count_i[3:0]` | Latched at launch; select quiet timing or physical refresh, and a count of 1–8. |
| `manual_refresh_error_o`, `refresh_done_o` | Invalid count 0 or 9–15 gives an error pulse without a launch or done. Valid bursts produce one final done pulse. |
| `periodic_enable_i` | Low clears/freezes periodic cadence and debt. Re-enabling begins a fresh full interval; it permits manual service and does not abort accepted work. |
| `busy_o` | High during an accepted normal cycle or refresh R/T/E ownership. |

The packed candidate contains decoded physical durations, rather than the
36-bit ROM stream's extra-period encoding:

| Bits | Field and bounds |
|---|---|
| `46:44`, `43:41`, `40:38`, `37:35`, `34:32`, `31:29` | T1–T6, each 1–4 Tm. |
| `28:24` | S1 duration, 0–31; zero disables S1. |
| `23:19`, `18:14`, `13:9` | S2–S4 delay coefficients, 0–31; zero selects their special T6 waveform. |
| `8`, `7` | Early write and refresh enable, respectively. |
| `6:0` | Refresh interval: 18, 36, 54 or 72 ClockIn periods when enabled. Ignored when disabled. |

An accepted valid load replaces every field atomically, clears periodic
cadence/debt and preserves the refresh row. Invalid candidates preserve the
old fields. Deassert load after acceptance rather than waiting for the success
pulse: a held load can be accepted repeatedly and repeatedly restart cadence.
Synchronous reset restores validated static/preset defaults. Analyse retention
belongs to the attached scheduler, which reloads its retained fields after reset.

An accepted configuration load takes priority while the bus is available.
Manual service and pending periodic refresh outrank a new DMA grant. An enabled
DMA claim blocks new normal requests; an actual grant also blocks configuration
loads, even if DMA admission is disabled. An accepted transfer finishes before
another owner runs.
Normal payloads remain stable until `ready_o`; configuration and refresh never
supply normal completion. Physical manual cycles obey MemWait/EW, advance the
row on each completion and are allowed with periodic refresh disabled. Quiet
cycles consume the same configured R/T/E duration, release pads and strobes,
ignore MemWait and preserve the row. They do not consume periodic debt.

A captured burst has no idle gaps or intervening normal/periodic transfers.
The attachment disables periodic scheduling during scans and initialisation,
requests one eight-cycle physical or quiet burst, and enables periodic service
after initialisation, including a DMA grant which still holds bootstrap. These
are explicit ownership/cadence conventions; they do not resolve the unknown post-configuration delay or qualify physical timing.

### Connect an external DMA owner

Connect `dma_req_i`, `dma_granted_o` and `refresh_pending_o` on `t425_memory`
or `t425_memory_top`. Tie `dma_req_i` LOW when you do not use external DMA.
These ports arbitrate the external pins; they do not request a CPU/link-engine
transfer and DMA cannot access internal RAM.

| Port | Meaning |
| --- | --- |
| `dma_req_i` | External MemReq level, sampled at the local falling-boundary aperture |
| `dma_granted_o` | External pin ownership, asserted only after bus release |
| `refresh_pending_o` | Driven refresh debt; remains visible during grant |
| `dma_enable_i` (standalone bus) | Enables new DMA admission; LOW cannot revoke an existing grant. The attachment holds it LOW during scan and initialisation |
| `dma_pending_o` (standalone bus) | Latest sampled request OR active grant; used to reserve startup handover |

`dma_granted_o` and `refresh_pending_o` originate in the controller domain;
constrain their related-clock sampling or synchronise a downstream status
consumer. `memory_ready_o` keeps its existing CPU-domain synchronisation.

Supply request setup/hold around the specified aperture. The digital model
samples at the falling edge; it does not provide a generic asynchronous
synchroniser with the same exact timing. An idle HIGH sample raises grant
at +4Tm. The T425 specifies idle address release at +3Tm; this attachment
already releases idle pads and does not reflect internal addresses on them.
After a LOW sample, grant falls at +2Tm and activity resumes at +3Tm. Release your own drivers before the resume boundary.
Accepted cycles finish through any E extension. The model grants on the first
eligible falling boundary after completion, once HIGH has qualified through
two previous falling samples. The source guarantees immediate takeover with
four-Tm notice before end of T6, but does not define every late-request fallback;
late requests and short reassertions use this same qualification pipeline.
Outstanding refresh, including a deadline coincident with an initial grant,
completes before new DMA ownership.

During grant the controller drives no pad byte or transfer strobe;
RefreshPending remains driven. Respond to refresh debt by releasing ownership
or refreshing the memory yourself; debt does not force grant removal.

A request held through reset is served after configuration and the eight
physical/quiet initial cycles, before bootstrap. Startup memory readiness
waits for that owner to release. Runtime grants leave readiness HIGH and do
not stop internal execution. Reset during external ownership requires your
board to release its drivers safely. See [SGS-Thomson Microelectronics (1996a)](reference.md#inmos-t425),
§5.6 and figures 5.12–5.16, printed pages 28–31.
