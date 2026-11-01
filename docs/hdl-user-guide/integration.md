# Core configuration and integration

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
[FP verification](../verification/fpu.md#t805-fpu-stack-and-data-movement) for JSONL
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
[attached controller interface](memory.md#attach-the-physical-memory-controller).

## Common configuration parameters

`t425_hw` and `t425_top` expose the following parameters:

| Parameter | Default | Effect and tradeoff |
| --- | --- | --- |
| `DEVICE_ID` | `0` | Product identity returned by `lddevid`; external TVS2 T425C qualification selects `2` |
| `INT_RAM_WORDS` | `1024` | Internal memory capacity in 32-bit words; increasing it uses more RAM resources |
| `INCLUDE_TEST_OPS` | `1` | Enables the undocumented register-test instruction group used by diagnostic software |
| `INCLUDE_T800_OPS` | `0` | Enables additional integer instructions, including MOVE2D, CRC, bit operations and `wsubdb`; does not add a floating-point unit |
| `INCLUDE_T805_FPU` | `0` | Selects T805 FP instructions, arithmetic/conversions, stack and rounding/error state, CPU overlap and priority auxiliary context; requires `INCLUDE_T800_OPS=1` |
| `FPU_USE_DSP` | `1` | FPU multiplier resources: `1` portable inferred DSP tiles, `0` explicit LUT-only tiles with the same sequencing; independent of integer `MUL_ALGORITHM`. See [FPU architecture](../architecture/fpu.md#fpu-timing-implementation) for qualification limits. |
| `SELF_TICK` | `0` in `t425_hw`, `1` in `t425_top` | Selects an external timer pulse or the simulation's virtual execution ticks |
| `SYNC_TICK` | `0` | Synchronises an external tick input from another clock domain |
| `ACCURATE_INSTRUCTION_TIMING` | `0` | Adds reference overhead on supported stock paths; `1` enables it |
| `MEMORY_BACKEND` | `MEMORY_NATIVE=1` in `t425_hw`, `MEMORY_LEGACY_STUB=2` in `t425_top` | Selects the external-memory interface; `MEMORY_T425=0` is reserved and currently rejected |
| Algorithm selectors | `0` | Choose the implementations described below |

An omitted instruction group takes the unimplemented-opcode error path. It
does not silently act as a no-op. Enable `INCLUDE_T800_OPS` if your application
or verification firmware uses that group, even when targeting the T425.

The raw `t425_core` also exposes `DEVICE_ID`, default zero, for `lddevid` and
`VIRTUAL_TICK`, default one, for the timer and execution policy. The
[policy table](../architecture/core.md#execution-policies) describes its copy,
transport and timer-walk dependencies. Public wrappers pass
`DEVICE_ID` through and set `VIRTUAL_TICK` from `SELF_TICK`. Named identity
constants live in `rtl/t425/t425_device_ids.vh`; the simulation and TVS runners
accept names such as `--device-id T425C` as well as numeric values. Selecting
an identity changes the reported number without selecting revision behaviour
or an FPU. See [Device identity and diagnostic scope](../design/device-identity.md).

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
PROD. See [Architecture](../architecture.md) for the operand-dependent counts.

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
applies. The [findings and decisions](../decisions.md#parallel-bitrev)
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
your actual configuration. See [Verification](../verification.md) for the mapping
scope and other FPGA-family measurements.

## Connect clocks, reset and service pins

`rst_i` is synchronous and active high. Assert it across a rising edge of
`clk_i`. Provide board reset conditioning outside the core. Reset cancels
pending execution and transfers; it does not initialise all RAM or provide a
physical power-on circuit.

Connect `analyse_i`, `errorin_i` and `eventreq_i` to their service inputs.
Tie unused inputs low. `eventreq_i` is an asynchronous request; keep it
asserted until `eventack_o` acknowledges it. The production `t425_hw` and
`t425_memory_top` wrappers pass it through two `ASYNC_REG` registers. Assertion
and release reach the core after two sampling edges; the core acts on that
registered level on a subsequent edge. Direct `t425_top` or `t425_core`
integrations must supply a level synchronous to `clk_i`, or add this boundary
externally. A third register masks synchroniser startup after reset, preserving
a request held high across reset as distinct from a fresh post-reset request.
This does not establish the datasheet's complete Event latency.
`eventwaiting_o` reports a process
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
| `CLKS_PER_BIT` | 4 | 4 to 5041 processor clocks per serial bit |
| `OVERSAMPLE` | 4 | Positive receiver sample count that divides `CLKS_PER_BIT` |

The serial bit rate is `clock_frequency / CLKS_PER_BIT`. At 40 MHz, a divider
of four gives 10 Mbit/s. At 80 MHz, the same divider gives 20 Mbit/s. These are
divider examples, not validated maximum core clocks. Data framing,
acknowledgements and software feeding the link reduce useful byte throughput.

Invalid divider or oversampling values fail elaboration. The upper divider
bound keeps the frame timeout and sample positions representable by the
existing 16-bit counters; it adds no hardware for valid configurations.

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
(1995b)](../reference.md#sgs-thomson-c012), sections 5.1–5.8.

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
sections of [Architecture](../architecture.md).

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
repository. See [Verification](../verification.md) for commands, result matrices
and timing measurements.
