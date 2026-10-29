# Memory-controller verification

## CPU/engine memory arbitration

Internal user RAM is `mem_core`, with CPU data accesses on port A and instruction
fetch sharing port B with engine DMA. The engine has priority over fetch. A
same-word access involving a write on both physical ports is serialised in
favour of the CPU; the engine retries when ready is withheld.

`tests/test_mem_core_protocol.py` exercises the public memory ports at depths
3, 29, 257 and 1024 words. It checks all 16 byte masks on both ports,
concurrent writes to different words, collision retries, engine/fetch
ownership, read-data holding through idle and write cycles, consecutive fast
reads, and reset retention. Existing geometry tests cover disabled and
single-word RAM. The byte-bank WRITE_FIRST results are internal; these tests
check the unchanged request/ready and last-read behaviour exposed by
`mem_core`.

External requests share the single-outstanding `mem_arb` port. The arbiter grants CPU
priority on a same-cycle tie and holds ownership until backend ready, so an
in-flight transfer is never pre-empted. The default simulation backend is `mem_ext`,
which acknowledges transfers and returns zero on reads. Hardware integrations
can select the native interface or the attached T425 memory wrapper. The core normally
freezes in `StEngPump` during engine service, so the arbiter's priority behaviour needs
a direct block-level test.

`tests/test_mem_arb.py` (with `tb/tb_mem_arb.cpp` and `tb/tb_mem_arb.v`) tests the arbiter directly: it drives both masters
against a two-clock backend and checks that the CPU wins a same-cycle tie, that
an engine-only transfer completes, and that a late CPU request cannot pre-empt
a granted engine transfer.

## Memory reset and collisions

`tests/test_memory_reset.py` exercises the memory backends without an image load first. It starts
control state nonzero, resets pending transfers, and checks that accepted
writes survive reset. This prevents Verilator's usual zero startup from hiding
missing control resets.

The memory collision tests cover fast and routed CPU accesses against engine
reads/writes, plus a CPU store against fetch. They require a withheld response
on collision and the correct data after retry, independent of FPGA-specific
read-during-write behaviour.

## FPGA memory mapping gate

`make synth-fpga` runs a bounded Xilinx xc7 memory-mapping check. Whole-wrapper checks cover
the default, optional-instruction and synchronised-tick branches at 1024 words.
Focused memory probes cover 0, 1, 29, 257, 1001, 1537 and 4097 words.
An explicit `--memory-only` run can also probe 1024 words. `--ram-words`
accepts any integer depth in the architectural range; `FPGA_ARGS` can request
a larger configuration matrix.

Post-map optimisation removes unused register-bank read-mux padding. Detailed
connectivity checks remain asserted and reject combinational loops. The gate
fails on missing tools, timeouts, unresolved memories, insufficient BRAM
capacity or absent BRAM at depths of 256 words or more. Smaller arrays may
map to distributed RAM or registers. Reports identify their
scope and stop before ABC; unmapped logic counts are not LUT estimates or
timing results. Board placement, routing and external-bus validation remain
separate work.

## Arbitrary coupled RAM geometry

`tests/test_memory_geometry.py` checks 15 RAM depths from zero through 8,193
words, including tiny and non-power-of-two arrays. Ordinary CPU writes prepare
the final word for coupled CPU, engine and instruction-fetch reads. Checks
retain control-reset preservation and non-aliasing with word zero.

A whole-top fixture configures 1,537 words and writes its final word through
real boot-link POKE transactions. PEEK checks low/high non-aliasing before a
count-loaded trampoline executes the final internal instructions and observes
the next external fetch. Reset-time combinational probes check the core's last
valid byte, exact external boundary and reserved low-page decode. Genuine
boot-link peeks check the engine's last internal byte and first external byte:
request addresses, routing selects and returned bytes must agree. Core decode
probes force addresses only; engine checks and execution use ordinary link and
memory transactions. Warm reset preserves the installed words.

Yosys elaboration probes accept zero and odd depths, reject negative and
overflowing sizes, and check that valid configurations contain no unresolved
parameter-error module. Focused xc7 mapping at 0, 1, 29, 257, 1,001, 1,537 and
4,097 words passed; their BRAM counts were respectively 0, 0, 1, 1, 1, 2 and 5.
The mapping check stops before ABC and does not establish device fit or timing.

## Native external-memory checks

Run `make test-one T=tests.test_native_memory` to exercise real memory through
the public external ports. The functional model supplies ROM and byte-writable
RAM with variable completion delays. Checks cover ROM entry, external link
bootstrap and CPU accesses without substituting an internal backend. These
checks establish transaction behaviour, not electrical T425 bus timing.

`make test-one T=tests.test_native_store_order` checks word, byte and multi-state TALT workspace stores
while a slow external prefetch is pending. The following load must observe
the stored value, and the model checks exactly one effect per write. The
short word-store and longer byte-store programs expose different instruction
positions where the former sequencer lost a write pulse.

## Standalone memory controller and bridge

`tests/test_mem_t425bus.py` checks emitted pin timelines for default 24Tm,
fastest 6Tm and mixed durations with E. It covers all sixteen byte masks,
captured payload stability, address output enables, read release, early and
late writes, S0–S4, end-T5 data sampling, reset cancellation and held-high
request replay protection. Invalid timing constants fail elaboration. Zero S2–S4 coefficients are
supported and have their own waveform matrix below.

`tests/test_mem_t425_bridge.py` checks variable response latency, payload
ownership, request retirement, common reset and three synchronous 2× phase
offsets. Two unrelated simulated clock ratios exercise logical handshakes;
they do not qualify physical asynchronous timing. A separate fixture measures
nine processor clocks from capture to response consumption for the fastest
three-clock pin cycle.

`tests/test_t425_memory_integration.py` connects the public `MEMORY_NATIVE`
ports to the bridge and controller in a testbench. A pin ROM runs code entered
at byte `0x7ffffffe`, fetched from word `0x7ffffffc`, with both 6Tm and 24Tm
cycles. It checks instruction traces, read turnaround and T1 alignment with
processor rising edges. This demonstrates the normal-cycle composition;
it does not enable backend 0 or qualify configuration, refresh, DMA,
authentic post-reset sequencing or physical board timing.


### MemWait and EW verification

`make test-one T=tests.test_mem_t425_wait` checks independent pin timelines for
all three figure 5.9 cases, early/late writes with all sixteen byte masks, longer
T4/T5/T6 settings and waits exceeding the strobe counter's range. It verifies
fixed-duration S1, stretched S0 and delayed S2–S4, final T5 read capture, actual
E alignment, held-high request replay prevention and reset during an indefinite
wait. A high first presented at nominal T4 end must not replace the preceding
eligible sample; a low there must not cancel an already required W.

The public-native ROM composition also inserts long waits into external reads.
Correct entry/jump/LDC traces must still arrive through the unchanged core bus,
with no early response while the pin cycle is active. Separate no-wait cases
retain the existing six-Tm and 24-Tm pin-cycle checks. These tests do not qualify
electrical setup/hold or physical configuration-read elapsed-time qualification.

### Static presets and zero delayed strobes

`make test-one T="tests.test_mem_t425_presets tests.test_mem_t425_zero"` checks
independently specified pin waveforms. The preset matrix covers all 17 table 5.9
rows, with reads and all sixteen write masks. It checks state duration, address
and data output enables, write/read strobes, read sampling and held-request
replay prevention. Invalid direct source/preset choices must fail elaboration.

The zero-strobe matrix covers 64 configurations and 1088 transfers: each zero
lane independently, all three zero, early/late writes, T6 lengths 1–4, waits,
odd E and every byte mask. It checks the high first-T6 Tm separately from
remaining T6/E, plus idle/reset release. These are digital waveform tests;
periodic refresh has the separate tests below; authentic pin/ROM initialisation
remains a later gate.

### Periodic refresh verification

`make test-one T=tests.test_mem_t425_refresh` checks independently observed
pins with a synchronous reference schedule. It covers all four intervals,
both reference-tick phases, rising-boundary pending publication, a deadline
coinciding with refresh T1, disabled SRAM presets, the two R intervals,
address release after T2 and the Rf pulse through T6/E.

A normal read held across three reference deadlines must complete before
refresh; those deadlines coalesce. A normal write offered during refresh
completes afterwards, once. Long refresh waits exercise fixed S1 duration,
positive and zero delayed strobes, final T6/E phase and the absence of native
ready or read-data mutation. The row monitor checks 1025 completions, including
ten-bit rollover. Reset cancels an active refresh and restores the model seeds;
a later normal transfer must still complete.

Normal-cycle, preset, zero-strobe and bridge fixtures explicitly tie
`clockin_tick_i` low to retain their original scope. The new test supplies
reference events rather than treating a stopped tick input as a clock model.
Strict lint and synthesis cover refresh-enabled timing and refresh-disabled
preset 8. These tests establish the stated seed/cadence conventions and logical
pin waveform, not physical timing or undocumented silicon counter internals.
The periodic fixture keeps initialisation/configuration separate; the attached
configuration fixture below covers those ownership paths. External DMA has its
own ownership fixtures described below.

### Attached configuration and boot verification

The configuration fixture drives MemConfig causally from the multiplexed pins
and configuration ROM. It covers all 17 presets, invalid strap fallback, tied
HIGH/LOW and inverted D0 selection, all 36 ordered addresses, both 144 event
windows and preset precedence. Four independent table 5.10/figure 5.19 streams
check inversion, LSB-first packing, zero strobes and corrected early/late write
polarity. Three ClockIn schedules include a release-coincident event. Field
activation is atomic; a queued native read/write cannot receive scan completion.

Initialisation checks eight zero-gap physical refresh cycles, each with its
R prefix, address output enables and strobe timing. Disabled refresh uses the
same elapsed eight-cycle block with all pads/strobes inactive. Analyse tests
reuse valid fields without scans or initialisation, cancel pending work on raw
reset, retain a previous complete configuration during reconfiguration, and
report power-reset invalid retention without memory readiness.

The composed boot fixture reads an actual pad ROM at containing word
`0x7ffffffc`, commits the first instruction from byte `0x7ffffffe`, then executes
LDC42. An internal link image finishes count-load while memory readiness is
low; the CPU emits no early commit, then executes after readiness. Separate
startup-hold tests preserve workspace adoption and suppress both demand and
speculative fetch. These are functional pin and instruction checks, not board
setup/hold or complete authentic elapsed reset timing evidence.

Runtime timing and manual refresh loads are tested at idle ownership edges;
invalid field/count requests cannot mutate fields or fabricate completion.
Synthesis covers dynamic pin-source fields and the composed hardware wrapper,
plus static SRAM preset8. Existing native tests and the full trace/corpus suite
remain required. Board acceptance additionally needs clock constraints, reset
phase alignment, pad timing and a resolved post-configuration delay.

The focused boot drivers are `tests.test_t425_memory_boot` and
`tests.test_t425_memory_boot_boundary`. The boundary driver uses full PINS
configuration with a 30-word internal RAM and a 12-byte link image. Its first
eight bytes enter internal addresses `0x80000070–0x80000077`; the last four become
physical SRAM byte writes at `0x80000078–0x8000007b`. The boundary byte remains
owned and unacknowledged during configuration. After readiness, four writes
retire exactly once, count-load completes with Wptr `0x8000007c`, and CPU traces
verify boot-link C adoption and instruction execution across the boundary.
This provides a functional integration witness for queued external bootstrap
traffic and the separate memory/link/CPU release conditions.

### Analyse ROM startup slice accounting

`make test-one T=tests.test_analyse_startup_slice` runs a valid Analyse lifecycle
through the native ROM interface: execute code, move the workspace, halt at a
descheduling jump, then reset while Analyse remains high. It compares immediate
release with a hold containing 4096 external timer enables. Both cases preserve
the table 3.3 A/B snapshot, install the ROM workspace and start at the correct
ROM byte. Held startup must issue no fetch, trace or write and consume no
process slice, while global hi/lo clocks advance by 4096/64 in this model.

After release, the entry jump must reach its target with the same instruction
latency as immediate release, no extra saved-Iptr write and no GotoSNP trip.
Before the repair the held case wrote `0x7fffff00` to `0x8000006c` and took
19 cycles to the first LDC42, compared with 11 for immediate release. The test
keeps clock advancement and process slice consumption separate; it does not
infer silicon timer initialisation from those model counter values.

### External DMA verification

`tests.test_mem_t425_dma` checks standalone external pin ownership in
`tb/tb_mem_t425_dma.sv`. `tests.test_t425_memory_dma` checks attached startup
ownership in `tb/tb_memory_dma_boot.sv`. Run both focused suites with:

```sh
PYTHONPATH=tools python3 -m unittest tests.test_mem_t425_dma tests.test_t425_memory_dma -v
```

The fixtures distinguish request sampling from grant,
check idle +4Tm grant and LOW +2Tm removal/+3Tm resume, and require quiet
pads/strobes during ownership. Accepted cycles retain their payload, complete
once and cannot be mistaken for a DMA grant. Early notice is measured before
end of T6, including odd cycles with E; later notice follows the declared model.

Refresh pending before grant completes first. Refresh due while granted remains
driven without revocation, then runs after release before new normal work.
Attached startup performs configuration and the eight physical/quiet cycles
before held-reset grant; bootstrap waits for release. Runtime internal work
continues during grant. These are digital ownership checks; board acceptance
still needs request setup/hold, driver turnaround and safe reset behaviour.

Optional memory RTL selects this short suite alongside the existing
configuration, refresh, startup and boot witnesses. Explicit wait/zero/preset
fixture edits still select their complete modules. The full integration test
gate takes about 25–32 minutes locally; use the focused suite during development
and complete the required full gates before committing.
