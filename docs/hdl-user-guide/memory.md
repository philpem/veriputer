# Physical-memory integration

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
qualification ([SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425),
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
board to release its drivers safely. See [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425),
§5.6 and figures 5.12–5.16, printed pages 28–31.
