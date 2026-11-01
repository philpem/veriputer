# Links and networks

## Two-core tests

Use the optional `soc2` harness (Phase 4b) for programs that exchange data over a
cross-wired parallel link. Its two images live together so the single-core
discovery never picks one up on its own:

- `tests/channels/soc2_exchange/core0.asm` sends 8 bytes on Link1.
- `tests/channels/soc2_exchange/core1.asm` receives them on Link2.

`rtl/simulation/soc2.v` joins the two cores port-to-port (core0 Link1 to core1 Link2) with no glue,
and `tb/tb_soc2.cpp` records one trace per core. Assemble both images, then run the
pair on a shared clock and compare each trace against `tools/golden_trace2.py`.
The runner builds a canonical stream for each core and sends it through the
unused host Link0 endpoints. The direct Link1/Link2 connection stays parallel;
complete startup records remain in both trace comparisons:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/channels/soc2_exchange/core0.asm -o sim/build/soc2_core0.bin
python3 tools/tpasm.py tests/channels/soc2_exchange/core1.asm -o sim/build/soc2_core1.bin
python3 scripts/run_sim.py --top soc2 --golden \
    --prog  sim/build/soc2_core0.bin --prog2 sim/build/soc2_core1.bin \
    --entry 0x80000070 --entry2 0x80000070 \
    --steps 400 --workdir sim/build/soc2_exchange
```

`tests/test_soc2.py` drives this under `make test`. The golden pair co-steps round-robin: machine 0,
then machine 1, skipping any halted machine, and ending when both halt. One
step is one committed instruction or one idle iteration, and idle iterations
emit no trace records, so each core's record sequence is independent of the
interleaving. Engine DMA writes stay off the CPU write channel, so the receiver
reads the payload back into its workspace to make the transfer visible in its
trace.

The same cross-wire also bootstraps a core. `tests/channels/soc2_boot/` holds a sender (`core0.asm`) and a tiny
payload (`core1.asm`): core0 boots through its host link and sends `[N, code...]` through its hard output
channel on Link1. Core1 starts in link-boot mode with no RAM image, so its
engine boot receiver count-loads the stream to MemStart and runs it there. The
harness option `--boot-core1` enables core1's boot receiver; `tests/test_soc2_boot.py` drives it:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/channels/soc2_boot/core0.asm -o sim/build/soc2_boot_core0.bin
python3 tools/tpasm.py tests/channels/soc2_boot/core1.asm -o sim/build/soc2_boot_core1.bin
python3 scripts/run_sim.py --top soc2_boot --golden \
    --prog  sim/build/soc2_boot_core0.bin --prog2 sim/build/soc2_boot_core1.bin \
    --entry 0x80000070 --steps 400 --workdir sim/build/soc2_boot
```

The golden oracle `tools/golden_trace_soc2_boot.py` attaches a sink to core0's Link1 transmitter,
acknowledges each byte, and feeds the completed stream to a `BootReceiver` on core1, so
the two per-core traces diff as before. The sink also checks that the bytes
which actually crossed the link equal core1's intended image, so a passing run
proves the transfer rather than two unrelated programs both running.

Boot, serial-adaptor, C012, TVS and ISPY drivers do not privately initialise
timer heads. Programs arrive unchanged through their original boot routes.
`tests/test_c012_parallel.py` and `tests/test_ispy_transport.py` additionally
write heads and RAM through the real POKE protocol, perform a real reset, then
PEEK the retained values. ISPY checks its final memory dump against those actual
writes; reserved-register writes are observed separately from RAM DMA without
adding hardware ports.

The hard-channel corpus dispatch in `tests/network_boot_corpus.py` uses real
peer CPUs. Its four-link case uses `tb/four_link_pair.v`: two genuine ROM boots,
all four lanes directly connected, and all eight original local workers.
Software posting order and completion tokens establish the communication
sequence. The test compares every CPU/write record and checks all 16 readback
words, 16 payload bytes per lane in each direction and one additional outgoing
completion byte per lane. ROMs, both full traces, memory dumps and accepted-byte
logs remain under `sim/build/cpu-boot-traces/soc2/`.

## Serial link tests

`rtl/t425/links/link_serial.v` (Phase 4c) implements the serialiser that converts between the core's
parallel link lane and the Inmos bit-serial wire. Its framing, acknowledgement,
and backpressure rules are checked at bit resolution against an independent
Python oracle, `tools/serial_link.py`, rather than at instruction level.

The wire protocol follows [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), section 7. The
quiescent line is low. A data byte is sent as a high start bit, a one marker
bit, eight data bits least-significant-bit first, and a low stop bit. An
acknowledge is a high start bit followed by a zero bit. The marker bit selects
the frame length: one starts an 11-bit data frame, zero a 3-bit acknowledge
frame.

The wire timing is defined by two parameters:

- `CLKS_PER_BIT` sets the bit rate as a division of the reference clock. A
  40MHz reference with `CLKS_PER_BIT = 4` gives 10Mbit/s; `CLKS_PER_BIT = 10`
  gives 10Mbit/s at 100MHz.
- `OVERSAMPLE` sets the sample spacing and must divide `CLKS_PER_BIT`.
  Values of at least three select a three-sample majority centred on the bit,
  with spacing `CLKS_PER_BIT / OVERSAMPLE`. Values one and two select the
  existing single-sample path. The complete majority window lies inside each
  bit, allowing the receiver to recognise the next start edge immediately
  after a full stop bit.

`tb/tb_link_serial.cpp` is a bit-level harness with two builds. The single build drives one
serialiser from a per-cycle stimulus file and dumps its pre-edge outputs, so
the golden model can be replayed and diffed cycle for cycle. The pair build
(`tb/link_serial_pair.v`) cross-wires two serialisers at the pins and drives both parallel TX
sides, auto-acknowledging received bytes.

`tests/test_link_serial.py` builds both harnesses and checks:

- Bytes complete framing round trips in both directions with per-byte
  acknowledgement.
- Two serialisers exchange identical bytes through a pin loopback and
  complete each transfer.
- The receiver rejects a missing stop bit, a spurious start glitch, a flipped
  marker bit and an ACK in place of data. It produces no spurious byte and
  resynchronises before the next valid frame.
- Adjacent DATA/ACK and ACK/DATA pairs complete without extra idle clocks,
  including while an incoming byte remains unconsumed. Every reference-clock
  offset within a bit period is exercised with payloads `00`, `55`, `80` and
  `FF`; assertions check the byte, one TX retirement and the outgoing frames.
  The additional parameter pairs are (5,5), (9,3), (12,4), (12,6) and (15,3).
- Isolated one-clock glitches at every payload-bit centre are outvoted by the
  other two samples for each majority-sampled configuration above.
- The oversampling and bit-rate combinations include 40MHz / 10Mbit/s with
  `CLKS_PER_BIT = 4`, and 100MHz / 10Mbit/s with `OVERSAMPLE = 10`.

The main sweep runs over `CLKS_PER_BIT`/`OVERSAMPLE` pairs of (4,4), (4,2),
(4,1), (6,3), (12,3), (8,4), (8,8), (8,1), (10,10), (16,8), (16,16) and (40,8).
The loopback runs over (4,4), (4,1), (6,3), (12,3), (8,8), (8,1), (10,10) and
(40,8). The build directory is `sim/build/link_serial/`, and the Verilator models are cached per
parameter set under `obj/`.

## C011/C012 link adaptor tests

The Phase 5 adaptor wraps the Phase 4c serialiser in an IMS C011/C012 link
adaptor. The C011 has two modes, and the C012 is the C011 in Mode 2. Mode is a
static pin on the real part, so the design chooses it when elaborated, not at
run time. `rtl/adapters/c011_serial.v` is the complete adaptor: it instantiates `link_serial` and one of two front
ends, selected by its `MODE` parameter. `rtl/adapters/c011_mode1.v` is the Mode 1 peripheral interface
(I0-7/IValid/IAck and Q0-7/QValid/QAck); `rtl/adapters/c011_mode2.v` is the Mode 2 bus interface (the
register file, D0-7, RS0-1, RnotW, notCS and the two interrupts). `rtl/adapters/c012.v` is a thin
pin wrapper over the Mode 2 core that adds the bidirectional D0-7 bus and the
LinkSpeed pin.

`tools/c011.py` is an independent, cycle-accurate model of the two front ends, written from
the behaviour in [SGS-Thomson Microelectronics (1995a)](../reference.md#sgs-thomson-c011) rather than from the RTL. `tb/tb_c011.cpp` drives one front end
from a per-cycle stimulus file and dumps its pre-edge outputs, so the golden
model can be replayed and diffed cycle for cycle. The front ends are tested
without the serialiser, which the earlier serial-link tests already cover on
its own, so a failure points at the front end rather than the wire.

`tests/test_c011.py` covers:

- the Mode 1 input handshake: IValid, the DATA frame, the returned
  acknowledgement, then IAck
- the Mode 1 output handshake: a DATA frame, QValid, QAck, then the outgoing
  acknowledgement
- Mode 2 register reads and writes for all four registers, including Invalid
  selectors
- data-present and output-ready transitions, including InputInt and OutputInt
- the reset state
- a round trip between Mode 1 and Mode 2 adaptors over a bit-serial engine
  (`tb/c011_pair.v`)

The round-trip build writes to `sim/build/c011/`; the front-end models are cached under `obj/c011_*`.

The [host adaptor interface](../hdl-user-guide/integration.md#host-link-adaptors)
describes the chosen status-register write rule and static LinkSpeed handling
where the datasheet leaves those details unspecified.

### Direct parallel host adaptor tests

`tests/test_c012_parallel.py` tests `rtl/adapters/c012_parallel.v` without
serial framing. The standalone harness `tb/tb_c012_parallel.cpp` checks
transmit backpressure and stable data, receive acknowledgements issued only
after a host read ends, and consecutive identical bytes with either one
valid-low clock or continuous valid between them. A held chip-select read checks that the next core byte
cannot change the data bus before deselection. Further scenarios cover a
256-byte bidirectional stream, status and interrupts, and reset with traffic
pending followed by new traffic.

`tb/c012_parallel_boot.v` connects the same adaptor to Link0 of a real
`t425_top`. Its harness, `tb/tb_c012_parallel_boot.cpp`, uses host register
polling to poke and peek RAM and count-load `tests/boot/boot_exec.asm`.
Assertions check returned words, untouched RAM, CPU hold before loading,
first instruction at `MemStart` and the program's expected stores. This
exercises boot service replies and executable loading through the host bus.

Run the focused tests with:

```sh
make test-one T=tests.test_c012_parallel
```

`make test` includes these regressions. `make lint` elaborates the direct
adaptor, and `make synth-check` synthesises it independently with its shared
register front end. These checks establish simulation behaviour and generic
synthesis, without establishing placed FPGA timing or a physical host-card
interface. See the [parallel host bus contract](../hdl-user-guide/integration.md#direct-c012-parallel-host-interface).

Set `SIM_WAVES=1` to build the harness with FST tracing; the runner then writes `sim/build/<test>/waves.fst`,
which GTKWave opens directly:

```
SIM_WAVES=1 make test
gtkwave sim/build/smoke_direct/waves.fst
```

## Hardware event channel (Phase 7c)

The T425 hardware event channel (`EventReq`/`EventAck`/`EventWaiting`; [SGS-Thomson Microelectronics, 1996a](../reference.md#inmos-t425), section 6) has
instruction, pin and guard tests:

- **Golden unit tests** (`tests/test_event_channel_golden.py`): an `in` on hc 8
  parks the process, stores its descriptor and raises EventWaiting; EventReq
  high wakes it (word cleared, EventAck high, EventWaiting low); EventAck
  follows EventReq low; `enbc` on the event channel does not raise
  EventWaiting.
- **Trace corpus** (`tests/asm/sec_event.asm`, `; eventreq=1`): the RTL trace
  matches the golden model record-for-record across the park and wake.
- **Pin test** (`tests/test_event_pins.py`, `tests/pins/event_pins.asm`): the
  real `t425_top` is driven with EventReq initially low, then high, then low
  again; the harness records every EventWaiting/EventAck change (`--pins-out`) and
  the test asserts the figure 6.1 handshake.

`tests/test_event_alt.py` checks both priorities, readiness before and during enable, parked guards,
a competing skip guard, and held-request rearm. ALT readiness does not
acknowledge the event: the pin checks require Ack only after a consuming input.
The instruction tests also check the shared State.s wake path rather than
treating the event word as an ordinary soft channel.

Event at `0x80000020` is a core service channel, not a ninth link-engine channel or
ordinary software rendezvous. EventWaiting describes a blocked input, not an
enabled ALT guard. Reset ignores a held request until it goes low. A consuming input
acknowledges the next request; an ALT guard alone does not.

## ISPY host-link transport (Phase 7f)

`INMOS-ispy` is the Inmos network spy: host tools for booting and diagnosing transputers
over a link. Its byte-level link layer wraps device `read`/`write` calls, so a
simulated core connects through its parallel byte lane.

`tb/tb_ispy.cpp` is a Verilator harness for `t425_top` that exposes Link0's parallel byte lane (`link0_in_*`
/ `link0_out_*`) over an AF_UNIX `SOCK_STREAM` socket. It speaks a small framed protocol: `D`
carries host to DUT bytes, `d` carries DUT to host bytes, and `R`, `A`, `E` and
`Q` reset, pulse Analyse, query the Error pin and quit. The harness prints
`LISTEN <path>` before it accepts, so a test can synchronise.

`tb/verilatorlink.c` implements ispy's LINK API (`OpenLink`/`ReadLink`/`WriteLink`/`ResetLink`/`AnalyseLink`/`TestError`) on top of the same
protocol, so ispy's own tools can be built against it with `LINKMODULE=verilatorlink` without changing
the submodule.

`tests/test_ispy_transport.py` drives the transport as a host link tool would: it resets the core, pokes a
word through the boot receiver and peeks it back (both directions of the lane),
then count-loads a program and checks the first commit trace record is at
MemStart.

`tests/test_ispy_topologies.py` requires exact full maps for all five topologies: `single`, `line`, `ring`, `ring3` and
`all`. The cyclic maps pass with correct hard ALT State.s notification at Wptr -
12, the soft-input wake repair and START polling of already-received bytes. A
zero exit status alone does not establish complete discovery.

Full module loading overlaps five independent simulator/client pairs while
keeping the three public unittest methods, their assertions and class fixtures
serial. Each pair has private socket/trace paths. All workers finish before
cleanup; failfast also releases resources for cases left unrun. Direct class
or method selections retain their existing work. Clock/read-timeout policies
are unchanged. Host arrival and final disconnect can vary timer values,
scheduler writes and terminal trace length between runs. The
[harness decision](../decisions.md#test-harness) explains the retained coverage.

Discovery has two independent execution bounds. The simulator still stops at
200 million processor cycles. The test's host watchdog expires after 180 seconds
without an advancing cycle heartbeat, rather than after 180 seconds for the
whole discovery run. CPU contention can slow a progressing simulation beyond
the former wall-time limit. A stalled simulator still fails, and an RTL loop
that keeps clocking reaches the cycle limit. Neither bound changes the exact
map assertions or the simulated-time `ReadLink` deadlines.

The optional `ispy_net_sim --progress-out PATH` diagnostic appends a cycle count
after connection, every 65,536 clocks and on normal termination. It is separate
from instruction traces and does not require an instruction to retire. The
watchdog reads complete records and renews only when the count increases;
client output and repeated counts do not renew it. Timeout artifacts retain
this file alongside the traces and client output. Protocol queries retain the
separate transport watchdog described below.

A controlled scheduling check alternated 60 ms of simulator execution with
60 ms of process suspension. Ring3 discovery completed its exact three-node
map in 448.9 seconds and 17,454,647 cycles, using the production 180-second
no-progress watchdog. A separate run with a 200,000-cycle limit stopped at
exactly that count with the expected failure exit status. Deterministic watchdog
tests also cover missing or partial heartbeat records, repeated and decreasing
counts, and a simulator that advances before stalling.

The scheduler repair clears stale `ch_run_after` state when a soft input parks in `StChanW`.
Previously, a worker could resume without its feeder running and rendezvous
with its own descriptor. Independent timed and untimed regressions in `tests/test_soft_channel_alt.py` fail
before this change and pass after it. Earlier full `ring3` results used an
incorrect State.s offset at Wptr + 12; the current result uses the reference
`HandleChannelRequest` offset -12.

Timer-queue deletion also reloads the surviving head's Time.s before installing
the next deadline. `tests/test_timer_delete_deadline.py` wakes one of two queued ALT receivers through a channel:
the other timer must remain asleep until its own deadline. Before the missing
`StDistD5` read was restored, it ran at clock 6 instead of 201.

`TALTWT` also reads State.s after clearing the selection word. The independent
ready-guard regression in `tests/test_taltwt_ready.py` verifies that an already-ready guard skips
parking and leaves the documented Ready value in Creg. A missing `StTaltwt2` memory
read previously used stale bus data.

Software `START` must also poll bytes already received on the link inputs in
ascending link order ([Harriman (1988)](../reference.md#harriman), section 2). A retained
nonwinning byte stays unacknowledged during the first bootstrap. On START, its
port shadow releases ownership to the next bootstrap while the sender continues
holding the wire byte. `tests/test_start_buffer.py` checks two successive boots, the selected link,
execution and exact-once wire ACKs.

Before the START repair, node 1's helper received 27 bytes: 24 bytes from the
earlier bootstrap and three identity bytes. Its comparisons against 3 and 24
both failed. This describes the observed stream; it does not assign a timing
cause. The START repair prevents that old bootstrap block from being delivered
to a later normal-input helper.

The network harness also supports controlled timing experiments. Build the
usual model with `scripts/run_sim.py --top ispy_net --topology ring --build-only`. Pass `--link-delay 28` to the printed executable to delay each offered
byte by 28 processor clocks, including both host directions. Bytes remain owned
by their source until ACK; this adds latency without a queue. Zero delay
preserves the direct connection. `--link-trace-out links.jsonl` records consumed bytes with their cycle,
source node and link, bounded by `--max-link-events` (default 100000).

The `run_sim.py --top ispy_net` command defaults to elapsed processor-clock timers. `--ispy-timer external` selects this
policy explicitly; `--ispy-external-tick` remains its legacy alias. Its harness `--tick-period 20` supplies one
tick per 20 clocks, corresponding to a nominal 20MHz processor and 1
microsecond timer tick. Keep `--clock-mhz` equal to `--tick-period` for this interpretation. `--ispy-timer virtual`
selects instruction/copy/idle quanta instead, using a separate `_virtual_tick` cache.
Direct Python calls to `scripts.run_sim.build()` retain their existing RTL parameter defaults. The
legacy single-node `--top ispy` harness needs runtime `--clk-mhz 20` for elapsed-clock timers;
legacy `--top ispy2` remains virtual-only. Use `ispy_net --topology single` or `line` for the corresponding
elapsed-clock network. Vary timer policy independently of byte delay: delayed
transfers alone do not establish serial-link equivalence or a particular speed
ratio. The harness prints a `TIMING` JSON record with the configuration and cycles.

Host `ReadLink` deadlines use simulated processor time. `OpenLink` first negotiates
demand-read protocol version 1 with the simulator. Each read sends its
requested byte count and timeout duration; the simulator buffers output,
returns up to that count and terminates the reply with completion or expiry.
The LINK API timeout is in tenths of a simulated second: timeout 40 allows 4
simulated seconds, or 80 million processor cycles at 20MHz. Nonpositive API
timeouts retain the previous 10-second default. One deadline covers the whole
read; receiving partial data does not extend it. Bytes at the deadline are
included. Expiry returns the partial count or zero, rather than a negative
result that ISPY could misinterpret.

All three ISPY harnesses accept `--clock-mhz MHz` to declare the nominal processor frequency
used for read deadlines. The single-node harness uses its existing positive `--clk-mhz`
setting, or 20MHz when unset; the two-node harness defaults to 20MHz. `ispy_net`
defaults to its `--tick-period` value (20). An explicit `--clock-mhz` overrides these defaults. This
frequency is independent of measured wall-clock throughput and of
instruction-driven versus external RTL timer policy. The read cycle counter
includes reset clocks and never resets during a connection.

`T425_HOST_WATCHDOG_MS` sets a separate wall-clock watchdog, default 300000 milliseconds, for a
complete read or protocol query. Partial frames and bytes do not restart it. It
detects a hung simulator, socket failure or unusable transport, reports a
transport fault and closes the connection; it does not report simulated expiry.
The former `T425_READ_TIMEOUT_MS` workaround is removed. Keep the harness cycle
limit and the topology test's no-progress watchdog as independent bounds.

The negotiated extension uses `V`/framed `v` for version 1, `r` followed by a
little-endian 32-bit count and 64-bit timeout in microseconds, framed `d` data
and framed `t` with status 0 (complete) or 1 (expired). `P`/framed `p` queries
readiness without consuming bytes. Legacy raw clients that omit negotiation
retain the original unsolicited `d` frames. Clients using the C LINK adapter
require the new simulator capability; rebuild both sides together.

The recorded negotiated-read matrix passed all 32 cases with no timeout
overrides. Each row below requires the exact complete map, T425a parts and zero
exit codes from both processes. External timers use period 20; the separate
wall watchdog uses its 300-second default. At most three independent harnesses
run concurrently.

| Topology | Instruction-driven timers, delays 0/14/28/56 | External timers, delays 0/14/28/56 |
|----------|---------------------------------------------|----------------------------------|
| `line` | All four pass | All four pass |
| `ring` | All four pass | All four pass |
| `ring3` | All four pass | All four pass |
| `all` | All four pass | All four pass |

The longest
case took 110.228 seconds of wall time; no semantic timeout depends on that
runtime. That stage passed 354 regression tests, including 16 deadline/protocol
tests and five actual RTL checks. The initial external matrix's host timeouts were misleading: even its
fourfold per-read allowance could expire before a simulated response, after
which the host mishandled negative read returns. Those controls isolated the
RTL repairs; the negotiated protocol now establishes the same complete
discovery using simulated-time read deadlines. The tested byte delays do not
reproduce the earlier missing-edge failure.

At zero delay, captured gaps between consumed network bytes have a minimum of
six and a median of nine processor clocks. At a nominal 20MHz, an 11-bit
serial data token takes 11 clocks at 20 Mbit/s or 22 clocks at 10 Mbit/s; ACK
traffic may overlap. These observations do not establish a fixed speed ratio
between the parallel and serial interfaces.

## Link ownership and command checks

`tests/test_boot_wire_handover.py` connects the engine to real serialisers and tests delayed ACKs, active
DATA, offers not yet captured and new normal output on every port. Software
reset cases cover DATA, ACK wait, queued offers and deferred DMA. Boot tests
also check progress on unrelated ports.

`tests/test_link_rearm_ack.py` connects every output port in turn to a real
parallel boot receiver. It asserts re-arm with ACK already high, raises ACK
within the re-arm cycle, and delays ACK until new producer data is queued.
Each case requires exactly one control byte and two payload bytes, the exact
receiver RAM writes, and no replay. A host timeout bounds combinational
non-convergence; the first two cases also fail Verilator's convergence check
on the previous RTL.

`tests/test_engine_wake_pc.py` checks RunRequest and ReadyRequest after taken `j` and `cj` at all four byte
alignments. The saved Iptr must contain the branch target, and the low-priority
process must not run its fallthrough.

`tests/test_core_link_commands.py` checks delayed command completion and state holds caused by memory
transfers. It requires one token per operation and prevents stale replies or
early instructions from passing the wait.

## Parallel-link receive launch experiment

`tests/test_link_throughput.py` drives the standalone engine through complete 256-byte receive, transmit
and simultaneous transfers. Its synchronous memory model checks stable
outstanding requests, exact addresses and byte enables, and input ACK only when
the corresponding write retires. Additional cases stall memory, pause transport
steps, withhold output ACK and reset an outstanding receive before starting a
fresh transfer. A separate CPU ResetRequest check verifies that the command
waits for the captured write to retire while transport pumping is paused.

With an always-serviced engine and two-clock memory, capturing an incoming byte
and launching its write on the same step reduces the receive gap from four
clocks to three (1,024 to 768 clocks for 256 bytes). Transmit remains four
clocks per byte; simultaneous traffic remains five clocks per byte in each
direction. These isolated measurements exclude processor scheduling. The
accurate-instruction, elapsed-timer single-node ISPY measurement rises from 2.8
to 4.3MB/s at nominal 20MHz. ISPY includes scheduling overhead and prints
rounded rates; this comparison does not establish physical serial throughput.
Reproduce the isolated engine measurements with `tests/test_link_throughput.py`.

The branch experiment passed all 17 accurate-instruction, elapsed-timer ISPY
cases: a single-node control and line, ring, three-node ring and fully
connected networks at delays 0/14/28/56. Each case requires exact full map
agreement and zero exits from both processes.

The branch passed the required gates: 165 smoke tests, 409 full regression
tests, synthesis and strict documentation. The historical external full TVS1 acceptance
belongs to its recorded scheduler revision; this experiment does not
claim a new full TVS1 replay.
