# CPU boot and compiled programs

## Booting a CPU test from simulation ROM

The shared ROM harness executes through the CPU's native external-memory
interface, with `BootFromROM` asserted.
For example:

```
PYTHONPATH=tools python3 scripts/run_rom.py --source tests/boot/rom_smoke.asm \
    --workdir sim/build/rom-smoke --steps 20 --golden
```

`tools/cpu_boot.py` assembles the source at its actual ROM address and builds
a 64 KiB image at `0x7FFF0000..0x7FFFFFFF`. The reset vector at `0x7FFFFFFE`
jumps through a trampoline to startup code. Startup uses ordinary instructions
to select the workspace, write empty timer-queue heads, and clear A/B/C before
falling through to the test. The default workspace is `0x80001000`, just above
internal RAM; allocate downwards or use negative workspace offsets for data.
Payload source must be contiguous, without `.org` directives. Relative branches
and labels are assembled at the payload's actual address.

`tb/cpu_boot.v` connects the processor to `tb/sim_rom.v`. The host installs the
ROM image while reset is held; it never writes internal RAM or reserved CPU
registers. CPU writes to ROM and reads outside the modelled window fail
explicitly. `--read-latency` changes native ROM wait cycles, independently of
the attached T425 pin-bus controller. CPU reset cancels a pending ROM response
and preserves the installed image.

The runner saves **every** committed instruction, including startup, in
`rtl.jsonl`. `--steps` counts test-body instructions from the known payload
entry, or stops when that process becomes idle. `--golden` executes the same
image from the ROM reset vector and compares the entire startup and body;
`golden.jsonl` contains the oracle records. `mem.json` is the observed word
mirror, including the loaded ROM and CPU writes. The golden register bank
starts with the RTL's elaboration-time zeros; the startup stores, rather than
the model's convenience constructor defaults, establish empty timer queues.
`tests/test_rom_boot.py` checks those writes and independently checks payload
results, wait-state equivalence, rejected ROM writes and unmapped reads.

The shared integer harness also supports parallel-link boot into internal RAM:

```
PYTHONPATH=tools python3 scripts/run_link.py --source tests/boot/rom_smoke.asm \
    --workdir sim/build/link-smoke --steps 20 --link 3 --golden
```

The host sends a real count-load primary, followed by a software loader and the
payload on the selected link. The primary captures the boot channel, establishes
a temporary workspace and empty timer queues, and receives the second stage at
`0x80000F00`. That stage receives the final payload at `MemStart`, installs the
requested workspace, clears A/B/C and jumps to the payload. No CPU preload or
boot-protocol poke initialises the RAM or timer queues. All four incoming links
are covered; on-chip transport remains parallel.

The current loader reserves the top 256 bytes during bootstrap, leaving a
maximum payload of 3,728 bytes below `0x80000F00`. The final workspace needs at
least 32 bytes above the aligned payload end. This reservation bounds bootstrap
storage; it does not reduce the hardware RAM configuration. Temporary loader
code and context remain in RAM after boot, so tests must explicitly establish
any data they require. Source payloads use their actual signed assembly origin
at `MemStart`; the raw-image API preserves already-assembled bytes.

`tb/tb_cpu_boot.cpp` drives either boot path and keeps one integer trace observer.
For link boot, both the primary and payload start at `MemStart`; the second
visit marks payload entry. `--steps` applies after that boundary. A missing
stream tail times out while the loader waits, rather than passing after the
primary's first instruction. The runner saves the stream in `boot.btl`, and the
complete instruction trace remains in `rtl.jsonl`.

`--byte-delay` adds idle cycles between offered bytes and exercises ACK
backpressure. Those cycles can advance virtual timer quanta while the CPU waits.
The existing golden stream peer pumps transfers atomically, so its full-trace
comparison does not model arbitrary boot-delay timer readings. The link tests
compare non-time-sensitive traces and separately assert that delayed boot
preserves elapsed timer time. Timer-sensitive migrations must account for this
entry phase; they must not reset clocks or discard mismatches implicitly.

### Migrating existing instruction tests

The `run_sim.py --cpu-boot link` route accepts an already assembled
binary rather than reassembling or relocating its source. For example:

```
PYTHONPATH=tools python3 tools/tpasm.py tests/asm/sec_alu.asm \
    -o /tmp/transputer-sec-alu.bin
PYTHONPATH=tools python3 scripts/run_sim.py --top t425_top --cpu-boot link \
    --prog /tmp/transputer-sec-alu.bin --entry 0x80000070 --steps 80 --golden \
    --workdir sim/build/sec-alu-link
```

The route preserves device identity, T800 instruction selection, arithmetic
configuration and final memory assertions. It writes the transmitted `boot.btl`
and compares complete `rtl.jsonl` and `golden.jsonl` streams, including startup.
`--steps` counts payload instructions after verified entry. The route accepts
MemStart and the debugger entry at `0x80000080`. Debugger entry uses a small
vector while preserving the body's raw bytes and addresses. The final loader
jump qualifies entry before service pins become active, so an address shared
with the primary cannot consume the body budget early. Unsupported loopback
controls fail explicitly. FP capture uses the dedicated FP-enabled general-driver
route described below.

`tests/test_sim_t425.py` owns explicit selections for ordinary instructions,
scheduler and timer programs, and the reviewed reset/service-pin cases. The
channel corpus uses software setup and real peers; `four_link_concurrent`
uses a separate two-core ROM fixture with all four parallel lanes connected.
A separate reviewed extension selection boots `sec_t800_move2d` with T800
instructions enabled. Quick checks use the same selection and prewarm the matching
link-boot model variant, including T800 profiles.

The START corpus case uses `--boot-runs 2`: the host offers the second stream
only after an actual START retirement. RAM and the START handoff's register
values survive into that bootstrap; both complete startup traces are retained.
The repeated-boot route requires inactive service pins, both complete transfers
and a final halt. A truncated warm stream must fail.

Cold Analyse uses a count-loaded straight-line setup with Analyse asserted
through real reset. Setup contains no descheduling instruction, preserving the
body's intended first halt boundary. This prepends setup to the raw body and
therefore requires explicit `--relocatable-payload` acknowledgement. Use it only
when the body tolerates relocation; the runner does not repair absolute code
references. Analyse is asserted through reset, so the existing RTL and
reset-latched golden reading agree for this qualified case. The live-pin
interpretation remains unresolved; the migration does not change
`tools/golden.py` to conceal a live-pin/reset-latch disagreement.

Eight arithmetic CPU suites (29 CPU configurations) use their existing C++ scoreboards with the shared
parallel-boot helper. Their raw payload files retain the original PC alignment
and independent expected results. A generated `.boot` sidecar supplies the
matching count-load stream; these are test outputs, not tracked references.
The helper verifies stream/payload agreement, normal entry state and complete
receipt before handing control to the accepted-decode measurement loop.

Accepted-decode latency, unchanged pending registers, retirement results,
error and halt behaviour, and reset cancellation remain independent assertions.
External tick accounting includes bootstrap cycles. A reset test reboots the
same processor and preserves the intended RAM/mirror history; it must not
zero hardware clocks or assume pristine RAM at payload entry. Each reset epoch
retains its complete startup and body trace under the ignored
`sim/build/cpu-boot-traces/run-XXXXXX/epoch-N/` directory, relative to the
current working directory (normally the repository root). A unique `run-XXXXXX`
directory is allocated per host process; its epoch counter spans batch cases
and resets.
This keeps profiles and repeated executions separate. Each directory contains
`payload.bin`, `boot.btl`, `source.txt` (quoted original image and executable
paths) and `trace.jsonl`. The helper prints the artifact directory to stderr
and flushes each committed record, so failure paths retain completed work.
`CPU_BOOT_ARTIFACT_DIR` selects another artifact root. Pending writes without a
retirement are not emitted as fictitious instructions. All eight fixtures
create matching sidecars, including batched and restart images.

The ordinary MOVE matrix in `tests/test_move_words.py` uses the generated
instrumented general driver with real parallel-link boot. Its 28 cases run
under both timer policies. Full startup/body traces remain in
`sim/build/test_move_words/cases/`, with the transmitted stream and golden
trace. Independent MOVE accepted-decode latency, physical word strobes and
word-path suppression checks remain. Pin/link wakes, timer preemption and
reset-cancellation probes initialise their copy source and reserved-bank setup
through ordinary instructions,
with complete startup/body traces retained. Pin/link wakes preserve partial-copy
and cursor-save assertions, timer wakes retain the continuous offered tick
calendar, and reset cases retain word-read/write strobe cancellation checks.

Edge classes select link boot through `tests/core_edge_utils.py` and retain
body-indexed assertions after a checked full bootstrap. Timer, ALT, register-byte,
CALL/RET/LEND and branch/prefetch probes preserve their independent assertions;
explicit micro-operation fault stimuli remain where software cannot create
the required collision or stall.

The general `tb/tb_t425.cpp` driver accepts `--link-stream` and selects its
parallel boot lane with `--boot-link 0..3` (default 0). This lets control-bundle
and FP tests keep their existing executable family and internal observation
probes. Link mode excludes direct preload and unsupported loopback/service-pin
combinations; FP capture is supported on an FP-enabled build. Startup remains
part of the complete CPU trace.

### FP CPU harness boot

The stack, numerical, predicate, sequence and preemption fixtures execute
real link startup before their FP programs.
`--max-instructions` counts payload retirements; FP issue/completion indices
remain global across startup and warm bootstrap. The existing observer queue
checks completion PC, opcode and owner workspace. A final pending job drains
without an extra CPU retirement, including when no CPU trace file is requested.
The version 1 FP schema is unchanged.

For a small FP program, create and assemble the input before running the same
public trace-diff route with both instruction gates enabled:

```sh
cat > /tmp/transputer-fp.asm <<'ASM'
ldc 0x9c
fpentry
fpldzerosn
fpldzerosn
fpldzerosn
fptesterr
stopp
ASM
PYTHONPATH=tools python3 tools/tpasm.py /tmp/transputer-fp.asm \
    -o /tmp/transputer-fp.bin
PYTHONPATH=tools python3 scripts/run_sim.py --top t425_top --cpu-boot link \
    --prog /tmp/transputer-fp.bin --entry 0x80000070 --steps 100 \
    --t800 --t805-fpu --golden --workdir sim/build/fp-link-example
```

This retains `boot.btl`, full integer traces and `rtl_fp.jsonl` /
`golden_fp.jsonl`, and checks both streams. Shared FP suites preserve their
existing software-initialised comparison boundary; constructor values are not
silicon reset guarantees. Their raw pre-initialisation observations remain
available under `sim/build/cpu-boot-traces/fp/` with replay commands and outputs.

The four dedicated SV fixtures use `tb/fp_parallel_boot.vh` and
`tests/fp_sv_boot.py`. They transmit the explicit 3472-byte code/data window
`0x80000070..0x80000dff`, leaving the real loader/context region at
`0x80000f00..0x80000fff`. External timer ticks remain low as in the original
fixtures. The helper checks the loader exit, full payload DMA mirror and an
unmeasured first LDC before the existing timing scoreboards run. It retains
canonical CPU traces, reset/write/FP events, global completion identities and
memory snapshots at each boot boundary. Integer bootstrap must leave the FP
bank unchanged. Native-memory tests retain their exact FP transfer counts.

Activation tests boot on Link3 so their runtime Link0 peer remains independent.
START cancellation sends a second real stream without overwriting its retained
RAM flag or input data. The atomic golden division cannot represent a job that
hardware cancels before completion: the cancellation fixture therefore checks
literal retained operands and each zero-load transition, then compares complete
FP frames with golden after full stack initialisation. It also checks owner,
opcode, indices and controls throughout; no frames are discarded.

Lifecycle reset tests retain their 250-cycle cancellation/retention interval
while the receiver waits without a stream, then receive a full second bootstrap.
All startup remains captured. Standalone FPU module tests and observer protocol
stubs remain independent unit coverage.

Throughput and current-word coherence tests use `test_cycles` from
`tb/tb_cpu_boot.cpp`: the inclusive interval from the first payload retirement
to the last, alongside `test_records`. This is a retirement window, not total
boot time or the execution latency of the first instruction. Throughput still
compares two body instruction counts to assert its steady-state rate.
Coherence tests retain fast/routed variants and literal result assertions.
Their full streams and traces remain under `sim/build/throughput/` and
`sim/build/current-word-coherence/`; the unsigned identity link test retains
its artifacts under `sim/build/device-id-link/`.

## Boot-from-link tests

The boot tests (Phase 4d) check boot-from-link over the parallel link interface
and, from Phase 4d-2, end to end over the bit-serial wire. The boot receiver
lives in the link engine, not in CPU microcode: `rtl/t425/links/link_boot.v` is instantiated inside `rtl/t425/links/link_engine.v`
and owns a link's RX lane, the peek-reply TX lane, and the engine RAM port
until the load completes. `t425_top` holds the core in `StStart` while boot
reception is in progress and releases it at MemStart (0x80000070) once the
engine signals completion.

The link engine is split into two levels. `rtl/t425/links/link_port.v` is one physical link: its TX/RX
lanes plus the DMA state and handshakes for its two hard channels (out channel
`hc = LINK_IDX`, in channel `hc = 4 + LINK_IDX`), with the channel numbers and ALT scan positions derived
from its `LINK_IDX` parameter. `link_engine` instantiates four of them and keeps only the
cross-link coordination: it routes the CPU token to the addressed link,
arbitrates the single engine RAM port (one out send read and one in consume
write per transport pass, lowest link index wins), and scans the eight
channels' pending events in channel order. The extraction preserves behaviour:
the same tests pass before and after.

Each core has one central boot receiver. The first bootstrap message may arrive
on any link, as specified by [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), section 3.5. The first control byte that
arrives commits the core to that link; all further address and data bytes
travel on it. No priority among links is published, so the RTL uses a
deterministic first-arrival scheme (the earliest byte wins; a same-cycle tie
goes to the lowest link index). While boot is committed to one link, a byte
arriving on any other link is retained (latched) with no acknowledge and is
later consumed by a normal `in` from that link, exactly as the datasheet
requires.

The protocol follows [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), sections 3.5 and 3.6. The first byte on the
chosen link is the control byte:

- A value greater than 1 gives the number of bytes to load. The receiver
  writes the following bytes to MemStart, then the core starts there as a
  low-priority process. It sets A=B=0, C to the bootstrapping link's
  input-channel word, and the workspace immediately above the loaded code.
- A value of 0 requests a poke. The receiver accepts four little-endian
  address bytes and four little-endian data bytes, then writes the word.
- A value of 1 requests a peek. The receiver accepts four little-endian
  address bytes, then sends the addressed word back in little-endian order
  on the same link's output lane.

Any number of pokes and peeks may precede the count-load, all on the committing
link.

`tb/tb_boot.cpp` is the iserver-like host peer: it drives the RX lane and the peek-reply TX
lane, performs the control-byte protocol, then lets the core run and records
the commit trace. It does not inject an image or timer-queue heads through a private RAM port.
Booted software initialises any timer queues it uses, so the test exercises
the actual link-loading path. With `--race-win`/`--race-lose` it drives two peers at once to
exercise the cross-link arbitration.

`tools/boot.py` is the host-peer and boot-receiver golden model, and `tools/golden_boot_trace.py` runs it and emits
the CPU trace in the harness format. `tests/test_boot.py` drives both and checks:

- The golden model handles count-load, poke, peek, workspace rounding and
  little-endian peek replies.
- A count-loaded program executes with the same RTL and golden trace,
  including its writes.
- A peek reads back a poke on the same link.
- Peeks also work on Link2 and return zero for an untouched location.
- In a race between links 3 and 0, the first link-3 byte boots the core.
  The engine retains the losing link-0 byte without acknowledging it until
  a normal `in` consumes it. The loaded `tests/boot/boot_race.asm` reads the
  byte back so its value appears in the trace.

Run a boot trace-equivalence check directly with:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/boot/boot_exec.asm -o sim/build/boot_exec.bin
python3 scripts/run_sim.py --top boot --golden \
    --prog  "$PWD/sim/build/boot_exec.bin" \
    --entry 0x80000070 --steps 12 --workdir sim/build/boot_exec
```

Boot DMA writes are engine-side, so they never appear on the CPU write channel.
The host peer seeds the harness's RAM mirror with the bytes it sent, so the
write-channel old values match the engine's real writes.

### Top-level serial boot (Phase 4d-2)

`tb/tb_boot_serial.v` closes the loop between the parallel boot path and the Phase 4c serialiser:
it instantiates the real `t425_top` with `link_serial` on physical Link0, and a second `link_serial`
acting as the host peer's wire front end, the two cross-wired at the serial
pins. The C++ peer (`tb/tb_boot_serial.cpp`) drives the host serialiser's parallel side with the
same sections 3.5 and 3.6 control-byte protocol as `tb_boot`, so every bootstrap byte
really crosses the wire as Inmos start/data/stop frames before the engine loads
it. The run is selected with `--top boot_serial`; with `--golden` the CPU runner compares the commit
trace against `tools/golden_boot_trace.py`. Identical records show that this serial transfer lost or
duplicated no bytes.

`tests/test_boot_serial.py` checks:

- A count-loaded program executes over the wire with the same trace as the
  golden boot model and a parallel boot of the same image.
- A poke/peek round trip returns varied bit patterns from core to host.
  This catches duplicate reply bytes; an
  all-zero or all-one payload would miss it.

Run one directly with:

```sh
mkdir -p sim/build
python3 tools/tpasm.py tests/boot/boot_exec.asm -o sim/build/boot_serial_exec.bin
python3 scripts/run_sim.py --top boot_serial --golden \
    --prog "$PWD/sim/build/boot_serial_exec.bin" \
    --entry 0x80000070 --steps 12 --workdir "$PWD/sim/build/boot_serial_exec"
```

### Booting a real occam `.btl` end to end (Phase 4d-2b)

The `--raw-prog` mode streams a whole file onto the link with per-byte flow control.
Streaming a real `.btl` runs the Inmos loading protocol itself: the engine boot
receiver count-loads the 240-byte primary bootstrap to `MemStart`, the CPU starts it
with `C` set to the boot link's input-channel word (`Link0In`, `0x80000010`),
and the primary bootstrap loads the rest of the image through the hard
in-channel.

`tests/test_occam_btl.py` compiles `tests/occam/compute.occ` with the
D7205A toolset and checks program-level equivalence. The
[reference and tool download page](../reference.md#install-the-optional-occam-toolchain)
explains installation and CI coverage. The resulting `.btl` is
a generated build output, not a checked-in test input:

- The RTL halts after the same number of instructions as the golden model:
  11231 for `compute.btl`.
- Final on-chip RAM matches the golden model word for word, including the
  eight results from `compute.occ`. Loader DMA bypasses the CPU-write mirror,
  so the harness reads actual user RAM through the Verilator-only
  `mem_core.peek_word(index)` inspector. The inspector reads the selected
  storage form on demand and is omitted from synthesis.
- Every commit record matches in pc/fn/op/A/B/C/Wptr and write *new* values.
  The test excludes write *old* values because loader DMA bypasses the CPU
  write channel.
- If the pahihu t4 emulator is installed, its final processor state matches
  the golden model. The emulator boots at `MemStart = 0x80000048`, contrary
  to the datasheet's `0x80000070`, so the test reruns the golden
  model at the emulator's base. It compares `IPtr`, `WPtr`, `AReg`, `BReg`
  and the four queue pointers exactly.

The emulator has no non-interactive memory-dump path: `save_dump` only fires on a real
`Error` flag, and the `sp_core` SP request needs analyse mode plus an iserver client. The
final-memory comparison is therefore RTL against the golden model; the emulator
cross-check covers the register and queue-pointer state.

With the occam toolchain installed as described above, build the raw stream
and run it directly:

```sh
scripts/build_occam.sh compute
python3 scripts/run_sim.py --top boot_serial --workdir "$PWD/sim/build/btl" \
    --raw-prog "$PWD/sim/build/occam/compute.btl" \
    --entry 0x80000070 --steps 20000
```

Simulation ROM boot and the general CPU driver have separate Verilator object
directories (`obj/rom_boot`, `obj/t425_top`); builds reuse immutable cached models.
