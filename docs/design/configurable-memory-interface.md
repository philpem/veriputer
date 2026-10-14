# Configurable T425 external memory

The native request/ready interface is implemented in `t425_top` and exposed by
`t425_hw`. The hardware wrapper selects it by default; the simulation top
retains its legacy zero-read placeholder unless you select `MEMORY_NATIVE`.
A standalone normal-cycle T425 pin sequencer and clock bridge are implemented;
the production wrappers still reject `MEMORY_T425=0`. Periodic refresh is
implemented in the standalone sequencer. An attached scheduler now provides
pin/ROM configuration, initial eight-cycle refresh/quiet bursts and Analyse
configuration retention and external DMA; board validation remains planned. The
[HDL user guide](../hdl-user-guide.md#native-external-memory)
describes the native handshake.


## Attached configuration milestone

`t425_memory` attaches behind the existing native ports; `t425_memory_top`
composes it with the core and an independent initial execution hold. Runtime
fields are loaded by the controller owner at an idle boundary, without a CPU
software configuration interface. Existing wrappers retain their backend enum
and reject `MEMORY_T425=0`. The explicit attached wrapper uses `MEMORY_NATIVE`
internally and supplies the pin controller separately.

PINS mode counts 144 ClockIn events, then uses a 144-event window with
64 leading, 64 scan and 16 trailing events. It
drives all 32 pins high-to-low in two-event steps, and samples causal MemConfig.
All 36 addresses from `0x7fffff6c` through `0x7ffffff8` are read in order with default 24Tm timing.
The controller captures MemConfig at actual end T5; inversion recovers ROM bits
and whole fields are assembled LSB first. Valid presets and default strap
fallback override the external stream. The selected fields become active only
after the complete scan. Direct PRESET/PARAMETERS modes skip these scans.

One manual request for eight cycles produces consecutive physical or quiet initial cycles
under exclusive ownership, then request-low rearm precedes memory readiness.
Power reset initialises the retained valid state; ordinary Analyse reset reuses
complete prior fields, while invalid retention reports a fault and holds startup.
Early link receive/count-load remains available with CPU execution held. See the
[HDL user guide](../hdl-user-guide.md#attach-the-physical-memory-controller)
for ports, parameters and clock/status contracts.

`POST_CONFIG_CLOCKIN_PERIODS=0` is explicitly a model default. The reviewed
source does not quantify the post-configuration delay. Logical scan counts,
zero-gap initialisation and functional ROM boot therefore do not establish
complete authentic elapsed reset or board timing. DMA is implemented. PLLs, pads, constraints and
physical acceptance remain separate. The later sections retain the wider Phase 8
planning context; these limitations still apply.

## Implemented timing foundation

`mem_t425bus` takes direct T1–T6 durations and emits normal read/write pin
timing, byte output enables, S0–S4 and E. `mem_t425_bridge` preserves request
and response ownership between the processor and 2× controller clocks. A
native-port testbench composition runs pin ROM programs at 6Tm and 24Tm;
this does not enable the authentic backend or implement its reset sequence.
The bridge's measured fastest access is nine processor clocks, including six
of bridge overhead beyond the three-clock pin cycle.

The first released controller edge must align with a processor rising edge;
common reset requires both bridge clocks running for at least two edges per
domain. Board adapters own clock generation, pads and timing constraints.
Zero S2–S4 follows table 5.3 note 7 and figure 5.19, correcting §5.2: low
through T1–T5, high for the first actual T6 Tm, then low through remaining
T6/E. Idle/reset high is a documented portable convention. S1=0 is inactive.
MemWait/EW, direct fields, presets, periodic refresh and the attached
configuration/initialisation owner and external DMA are implemented. Resolve
the quantitative post-config delay before claiming authentic reset timing.

## Next controller integration

Keep the CPU core and native/internal request/ready bus timing unchanged.
The core remains reusable in an SoC with its own memory adapters. Attach the
optional T425 memory block through that bus to provide ROM configuration and
boot sequencing, plus SRAM/DRAM pin timing. It owns the external T-state
sequencer and returns a response through the existing handshake when the
attached memory cycle completes.

A six-Tm external pin cycle lasts three processor periods. CPU-visible access
latency also includes request capture, clock bridging and response delivery;
these are separate measurements. There is no requirement to force the entire
native transaction into three clocks. The earlier direct-arbiter bypass and
terminal-lookahead proposal is withdrawn. Adapter overhead may be reduced
within the existing bus contract, preserving stable payloads, latched ownership,
exactly-once completion and reset behaviour.

Verify pin duration and native request-to-response latency separately, including
all byte masks, pending CPU/engine requests, reset cancellation and rearm gaps.
Configuration/reset sequencing may control CPU boot readiness through the
integration wrapper, while retaining the required early link-receive readiness.
It must not redefine the core's runtime memory interface.

The implemented MemWait/EW path reproduces all three timelines in datasheet figure 5.9: wait
sampling can begin before T4, waiting/alignment can continue after reassertion,
and the waiting cycle's T5 starts on a processor rising edge. S1 retains its
configured duration while S0 and the positive delayed strobes follow the
extended end of T5. A blanket two-flop MemWait synchroniser changes the specified
sample aperture and needs a separate timing contract.

Refresh adds two R periods before T1 (figures 5.11–5.12), keeps read/write
strobes inactive, and permits MemWait. Its 18/36/54/72-period interval uses
ClockIn, independently of processor frequency. Test internal execution and
internal link transfers while refresh owns the external pins. Resolve the
refresh counter's initial value, rollover and reload point, the precise
RefreshPending start marker and post-configuration delay before claiming an
authentic reset/refresh sequence. See datasheet sections 5.4–5.7 and table 5.11.

## Keep protocol and configuration separate

Use two independent selectors. A timing source describes how the T425 controller obtains
its fields; a backend describes how requests reach memory. They should not share one
algorithm enum, because an AXI memory interface cannot reproduce T425 electrical strobes
simply by selecting the same timing coefficients.

| Proposed selector | Selection | Behaviour |
|---|---|---|
| `MEMORY_BACKEND` | `MEMORY_NATIVE` | Export the existing request/ready interface for a custom BRAM, SRAM, SDRAM or AXI adapter. No T425 pin timing or configuration scan. |
| `MEMORY_BACKEND` | `MEMORY_T425` | T1–T6 controller with explicit data output enables, strobes, wait, refresh and DMA arbitration. |
| `MEMORY_CONFIG_SOURCE` | `MEMORY_CONFIG_PINS=0` | Pin/ROM scan, all 36 default-timed reads and eight physical/quiet cycles; the post-delay remains an explicit unquantified model setting. |
| `MEMORY_CONFIG_SOURCE` | `MEMORY_CONFIG_PRESET=1` | Load a named datasheet table 5.9 preset directly; do not require a strap or configuration ROM. |
| `MEMORY_CONFIG_SOURCE` | `MEMORY_CONFIG_PARAMETERS=2` | Load validated static timing fields for the actual board memory, including SRAM with refresh disabled. |

`MEMORY_CONFIG_PINS=0` includes both authentic preset straps and authentic external-ROM
configuration. In this mode the strap result has priority: all 36 external reads still
happen, but their contents are ignored when a preset was selected. A direct ROM-only
source may be useful for an FPGA with no strap pins; defer adding another enum until there
is an actual integration need.

The simulation top retains `MEMORY_LEGACY_STUB` for existing harnesses, while `t425_hw`
defaults to `MEMORY_NATIVE` and exposes its ports. The implemented pin-facing wrapper
composes `t425_top(MEMORY_NATIVE)` with an
attachable `t425_memory` block using `MEMORY_CONFIG_PINS`. This keeps the
existing native interface available to other adapters. Backend 0 remains
reserved until a complete production interface is separately enabled. The legacy
placeholder is a simulation compatibility choice, not a hardware memory backend.

The attached controller retains eight initialisation cycles in
direct preset/parameter modes, using quiet dummy cycles when refresh is
disabled. It skips unused strap and ROM scans. This is a documented reset
convention, rather than an authentic elapsed-time claim. The standalone bus does not start
an initialisation block automatically;
its owner requests the manual burst explicitly.

## Integration scenarios

Backend values are `MEMORY_T425=0`, `MEMORY_NATIVE=1` and `MEMORY_LEGACY_STUB=2`.
Production wrappers reserve and reject the T425 selection; use the explicit
attached wrapper for the implemented controller. Standalone timing-source values are
`MEMORY_CONFIG_PINS=0`, `MEMORY_CONFIG_PRESET=1` and `MEMORY_CONFIG_PARAMETERS=2`.

| Scenario | Backend and timing source | Contract |
|---|---|---|
| Authentic T425 board | T425 strobes; authentic strap/ROM configuration | Preserve the scan, preset precedence, inverted ROM configuration stream, refresh, waits and DMA pin behaviour. Board timing needs physical validation. |
| T425 strobes without configuration ROM | T425 strobes; named direct preset | Use a table 5.9 preset without strap or ROM scans; document the shorter reset sequence. |
| Custom asynchronous SRAM | T425 strobes; custom timing fields | Select setup/hold and early/late writes for the memory part; disable refresh explicitly. |
| FPGA external BRAM | Native request/ready | Complete requests using the actual memory latency; no T425 electrical timing claim. |
| AXI or SDRAM controller | Native request/ready through an adapter | Hold requests until completion, with explicit ordering and clock-domain contracts. The memory controller owns SDRAM refresh and bus-specific initialisation. |
| Memory simulation | Functional model with configurable request/ready latency | Exercise real memory contents, variable delays and contention without claiming a pin-level electrical model. Use the separate pin-level model when verifying T425 strobes. |
| ROM boot | Either backend; any timing source | Execute in place from the ROM mapping. Boot source is independent of configuration source: direct presets can still boot from ROM, and authentic configuration can precede link boot. |
| Zero or tiny core-coupled RAM | Any real external backend | Counts at or below 28 words provide no user RAM; retain the existing reserved-state interfaces unless a separately verified disable mode changes their address semantics. Workspaces and code can be external. |
| Larger or non-power-of-two core-coupled RAM | Any backend | Use exact count-based decode and derived index widths; route the first address beyond the configured end externally without aliasing. |

Native requests complete at the attached adapter's actual latency; the
interface does not require a fixed two-clock response. T425 pin timing is a
separate controller choice: its fastest preset drives the pins for three processor periods, with slower
presets and waits increasing pin duration. CPU-visible latency additionally
includes the adapter and clock bridge. Do not pad every native access to three clocks
merely because accurate instruction timing is enabled.

## Reference contract

The source is [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425).
The source PDF is fetched outside version control. The following citations use datasheet
sections and printed pages.

- Section 3.7, page 9: 144 `ClockIn` periods before the scan, another 144-period scan
  window, then 36 external configuration reads regardless of the strap result,
  configuration-dependent delay and eight refresh cycles or equivalent quiet delay.
- Section 3.8, page 9: Analyse-reset retains the previous memory configuration, skips
  configuration and the initial eight-refresh block; ordinary reset and power-on must be
  distinct from this retention path.
- Section 5.7.1, page 32, table 5.9: 17 valid presets. The fastest has six 1Tm states,
  totalling 3 processor clocks. The default has six 4Tm states, totalling 12 processor
  clocks. Invalid strap selections fall back to the default. Two presets are specifically
  for static RAM and have refresh disabled.
- Section 5.7.2, pages 34–38, table 5.10: 36 bits, least significant bit first within each
  field, addresses `0x7fffff6c` through `0x7ffffff8` in steps of 4. The table gives **ROM
  bits**; the value arriving on `MemConfig` is their inverse. Model the inverter or decode
  pin-level data explicitly, rather than treating ROM bit 0 and `MemConfig` as
  interchangeable.
- Section 5.4, page 24: waits extend T4 in normal, configuration and refresh cycles. EW
  aligns T5 to the rising processor-clock edge only when waits were added.
- Section 5, pages 15–16 and figures 5.19: Tm is half a processor-clock period; append E
  for an odd total so the next T1 starts on a rising edge.
- Section 5.5: refresh is non-preemptive and can be postponed by an external access; its
  counter is measured in `ClockIn` periods, independently of the CPU clock rate. Section
  5.6 describes external DMA request/grant and tristating.
- Sections 3.6 and 4: ROM boot is execute-in-place at the most positive end of memory. The
  first fetch word is `0x7ffffffc`; the initial jump starts at byte `0x7ffffffe`. User
  RAM starts at `0x80000070`.

The [existing Phase 8 design note](phase8-mem-bus.md) incorporates the ROM-bit inversion
and warns against restarting a still-high completed request. The controller must issue one
acknowledgment per captured request and cooperate with the arbiter's latched ownership
rather than start another transaction from the old payload. The exact post-configuration
delay is not yet quantitatively extracted from the datasheet figures; do not guess it or
claim exact reset timing before resolving it.

## Clock and pad boundary

The standalone foundation uses a dedicated synchronous 2× controller and a
request/response bridge with an explicit reset phase contract. The existing
processor, timer and link domains retain their clocks. A uniform 2× fabric
clock with processor enables remains an alternative only after auditing every
pipeline, memory completion and timer/link interface. An asynchronous
integration additionally needs physical CDC qualification; logical handshake
simulation alone does not establish it. Do not introduce fabric-generated clocks or
mixed-edge procedural drivers as a shortcut. The CPU must remain free to execute
internal-RAM work while refresh or external DMA owns the external bus.

Represent the multiplexed 32-bit address/data bus with input, output and per-byte
output-enable signals inside the controller. Only board adapters use `inout`. Byte writes
must tristate disabled lanes; address-phase output enables and read turnaround need
independent checks. Model synchronous pad timing first, then test asynchronous `MemWait`,
`MemReq`, reset and `MemConfig` sampling at their documented phases. Blanket two-flop
synchronisers can shift externally specified sampling deadlines, so each input needs its
own timing contract.

Derive the 5MHz reference tick and 1µs timer tick from a declared clock configuration.
Non-integer processor/reference ratios need an exact rational tick schedule. Vendor PLLs
and pad DDR resources belong in board wrappers; portable RTL must not silently assume a
particular FPGA.

## Reset and link readiness

The *IMS T425 datasheet*, section 3.5, says links can receive the first bootstrap byte
within two processor cycles after Reset goes low. Section 3.7 delays bootstrap execution
until memory configuration and the initial eight refresh cycles or equivalent quiet delay
have finished. Receive readiness and CPU execution readiness therefore need separate
controls.

The proposed wrapper keeps the engine and link front ends on raw reset and
uses an independent `memory_init_hold_i` for initial CPU execution. Existing
link boot hold retains its W/C adoption contract. A control byte can be
accepted before configuration finishes; an external payload write waits for
its native completion. Internal loading and reserved-register accesses remain
available while CPU execution stays held. Preserve byte ownership and
acknowledgement ordering across controller readiness.

Verify bootstrap traffic sent during configuration, a payload targeting internal RAM, and
a payload crossing the internal/external boundary. Configuration owns the external bus
while scanning, so pending external bootstrap writes must wait without losing buffered
bytes. ACK must respect retained byte ownership; its relationship to memory commitment
needs the reference audit. Ordinary runtime refresh must not stall unrelated internal-RAM
execution or transfers. Tests should distinguish initialisation holds from normal
external-bus ownership.

The separate ROM-entry byte correction selects `0x7ffffffe`, while the containing first
fetch word remains `0x7ffffffc`. The attached pin-ROM fixture verifies execution through
that entry byte. The
configuration-dependent post-scan delay remains unquantified; the documented
CPU/Tm clock contract still requires physical board constraints and qualification.

## Generic core-coupled RAM

The existing `INT_RAM_WORDS` is a quantity of 32-bit words, including the reserved low 112
bytes. Keep one count parameter rather than enumerating RAM presets. An arbitrary positive
integer should work, including non-powers of two; zero removes user RAM while the existing
core-register bank remains. Negative values and sizes that wrap the address window should
fail elaboration clearly. Support counts from 0 through `0x1fffffff`, subject to
synthesis resources. This bound keeps `0x80000000+INT_RAM_WORDS*4` representable as a
non-wrapping 32-bit end address; derive it symbolically from the address-space boundary
rather than as an unexplained literal. It is an address-decode limit, not a claim that an
FPGA can provide that much RAM.

Use full-width range comparisons before indexing the array; a rounded-up address width
must not expose spare addresses beyond a non-power-of-two depth. At depth 1, use a minimum
1-bit physical index and return to external memory for every user address. Index widths,
loader widths and testbench mirror arrays must be derived from the count rather than fixed
10/12-bit slices. The implemented loader widths now expand with the count, retaining
minimum widths of 10 bits at the top and 12 bits in `mem_core`. The generic RAM repair
verifies odd depths, loader aliases and the internal/external fetch boundary; see the
[HDL user guide](../hdl-user-guide.md).

Cover depths 0, 1, 27, 28, 29, 31, 32, 33, 255, 257, 1000, 1023, 1024, 1025, 1536 and 4097
and a larger practical synthesis geometry. Check the final valid word, first invalid word,
aliases differing above the index bits, partial writes, fetch/prefetch, engine transfers,
scheduler context accesses and rows crossing the internal/external boundary. Depths at or
below 28 words have no user RAM because of the reserved bank; state that explicitly.
`ENTRY_WPTR` does not grow automatically with RAM, and boot workspaces can be external.

The authentic `DisableIntRAM` pin requires a separate semantic audit. Datasheet section 4
says internal addresses map to external RAM and the pin is held stable after reset. Today
software-visible accesses to the reserved low bank are answered by `link_engine` and
`core_regs`; scheduler state also has dedicated register paths. The datasheet statement
establishes address remapping, but does not by itself prove that every private scheduler
register must physically move to external RAM. Establish the distinction between ordinary
memory operations, software-visible reserved-state accesses, hard-channel operations and
hidden execution state from the microcode and discriminating tests. Do not assume either
that gating `mem_core` is sufficient or that the entire register bank must be redesigned.

Audit coupled CPU decode, demand/prefetch paths, engine paths and MOVE/MOVE2D fast paths.
Then document exactly which addressable accesses change under `DisableIntRAM`, while
retaining implementation-private state where the reference permits it. Keep this
reset-stable pin separate from `INT_RAM_WORDS=0`: the latter currently removes user RAM
while retaining the reserved-state interfaces.

## Staged work and acceptance

1. Repair packaging and qualify the frozen core profile first. Make RAM generic in its own
   separately gated repair. Record exact profile parameters and source fingerprints for
   results.
2. Expose a selectable external request/ready backend without changing the current native
   default. Add variable-latency and back-to-back CPU/engine tests, proving stable
   payloads and exactly one response per request. Update synthesis source manifests.
3. Implement and independently test default T1–T6 read/write timing and pad output
   enables, using a pin-level SRAM/ROM model. Cover every byte-enable mask and bus
   contention.
4. Add validated direct presets and custom fields, E/EW, wait and refresh. Test all 17
   presets and representative custom odd totals, early/late writes, wait during refresh
   and refresh postponement. Use explicit assertions of pin events against a reference
   timeline, rather than comparing two copies of the same controller algorithm.
5. Add authentic strap/ROM configuration, Analyse retention, DMA grant, reset ordering and
   initial refresh/quiet delays. Test inverted configuration streams, preset precedence,
   all 36 addresses, retention across reset and early link-receive readiness. Exercise
   bootstrap bytes during configuration, including pending internal writes and an
   external-boundary crossing.
6. Integrate ROM execute-in-place and link boot. Run programs with external
   workspace/data, internal-to-external copies, IRQ/scheduler/link contention and
   ROM-to-RAM execution; capture committed instruction traces and compare software-visible
   results with golden memory modelling.
7. Add reference-audited internal-RAM disable and any clock wrapper required for pin
   equivalence. Re-run boundary cases for arbitrary RAM depths and verify refresh/DMA
   cannot stall unrelated internal work.
8. Produce a board-specific adapter and constraints; place and route, verify pad
   setup/hold and clock relationships, then run ROM boot, SRAM tests and compiled occam on
   hardware. AXI/SDRAM adapters are separate integrations with native request/ready
   semantics, rather than fake T425 pin compatibility.

Run `make smoke`, `make test`, `make synth-check` and strict MkDocs before every commit.
Add controller tops to lint and synthesis coverage. Run targeted temporal/boundary checks
during iteration, then final TVS1 and ISPY matrices on the frozen reference profile. Board
acceptance remains separate from Verilator and Yosys results.

## Decisions to settle before controller implementation

- Which initial hardware target and memory part determine actual setup/hold requirements and clock topology?
- Which software-visible reserved-state accesses are external under `DisableIntRAM`, and
  which internal execution-state paths remain private? Establish this before selecting the
  first disable milestone.
- Does a non-authentic direct preset need authentic reset elapsed time, or is documented
  shorter reset sufficient?
- How is the configuration-dependent post-scan delay derived, and what power-on mechanism
  initialises retained configuration without clearing it on Analyse-reset?
- Do integrations need pin-level internal-address reflection? The existing design note
  deliberately omits it; this is compatible at the software level, but not full pin-trace
  equivalence.

Default recommendations are the native backend for portable integrations, the authentic
configuration path for the new pin-facing wrapper, named direct presets for boards without
configuration ROMs, explicit custom fields for SRAM timing, and no runtime software
reprogramming in the first implementation.



## Periodic refresh milestone

The standalone bus adds `clockin_tick_i`, `not_mem_rf_o` and
`refresh_pending_o`. The tick is a controller-domain enable supplied once per
5 MHz reference period by board clock logic. No fabric clock is generated;
non-integer ratios need an exact rational schedule. Custom fields and preset
metadata now select actual periodic operation at 18/36/54/72 reference periods;
presets 8/9 disable it.

A captured normal cycle finishes first. Pending refresh then owns the external
bus for R,R and configured T1–T6/E; normal requests remain stable until their
own ready. The second R drives address and refresh indicators, address lanes
release after T2, Rd/WrB remain inactive and Rf stays low through T6/E.
Refresh produces no native completion or new read-data value. Internal work
has no new global stall input.

Zero counter seeds, ten-bit completion increment/wrap, deadline reload and
one-pending coalescing are documented model conventions. They are distinct
from the source-backed interval fields and pin windows. The attached scheduler
supplies the initial eight physical/quiet cycles and reset configuration.
Existing wrapper backend0 remains rejected; the explicit composed wrapper uses
its native attachment instead.

## External DMA attachment

External DMA is implemented by the same pin controller; it does not enable
the original wrappers' reserved backend0. The explicit attachment exports
`dma_req_i`, `dma_granted_o` and driven `refresh_pending_o`. Configuration and
the initial eight-cycle burst keep controller `dma_enable_i` LOW. Startup
handover then waits while latest sampled request OR grant is pending before
entering Run. Runtime grants leave memory readiness and internal execution
unchanged; queued native payloads wait without fabricated completion.

Idle HIGH sampling at F0 gives grant +4Tm. The source specifies address
release +3Tm; the attachment already releases idle pads, with no internal
address reflection. LOW sampling
gives grant removal +2Tm and possible activity +3Tm. The board must satisfy
the aperture immediately before F0 and external driver turnaround. Four-Tm
advance notice is measured before end T6 even with E; later samples use the
model's conservative recovery policy. Outstanding refresh precedes initial
grant; newly due refresh stays driven and pending during grant and cannot
force revocation. Rd/WrB/S/Rf and all pad OEs remain inactive while granted.
These rules follow [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425), §§5.5–5.6 and
figures 5.12–5.16, printed pages 26 and 28–31; they do not qualify board timing.
