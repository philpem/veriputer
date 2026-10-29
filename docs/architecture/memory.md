# External-memory controller

## Standalone external pin timing foundation

`mem_t425bus` implements normal T425 external read and write cycles with direct
constants for T1–T6, early or late writes, S0–S4 and four byte output enables.
Its defaults match the MemAD31 row of datasheet table 5.9: six 4Tm states,
S1=31, S2=30, S3=30, S4=18 and late writes. Reads release every lane at T3
and capture data at the end of T5. Writes drive enabled lanes from T3 through
T6. An odd total adds E to the T6 hold.

The controller clock runs at twice the processor frequency, with one positive
edge per Tm. Synchronous active-high reset establishes its alternating phase;
the first controller edge after reset release must correspond to a processor
rising edge. Board clock and reset logic must preserve that relationship.
`mem_t425_bridge` carries one request and response between those domains using
synchronised tokens and held bundled payloads. Both clocks must run during
common reset for at least two edges in each domain. Independent domain reset
is unsupported; reset aborts pending work.

The controller requires a sampled low request after completion before rearming.
The bridge supplies that gap and exposes a full processor cycle of ready. Its
processor input also requires a sampled low before another request. Integration
fixtures exercise this contract through the public native ports. The fastest
six-Tm pin cycle lasts three processor clocks; measured capture-to-consume
latency through the bridge is nine clocks in the tested 2× configurations,
including six clocks of bridge overhead. This is not a processor-visible
three-clock access claim. Bundled payload paths still need board timing
constraints and physical clock-domain review.

Existing `t425_top` and `t425_hw` wrappers still reject `MEMORY_T425=0`. The explicit
`t425_memory_top` attaches configuration and the initial refresh/quiet block
through native ports. External DMA ownership is implemented. Periodic refresh is supported by the standalone
controller when supplied with reference ticks. S1=0 is inactive;
S2–S4=0 follow table 5.3 note 7 and figure 5.19: low in T1–T5, high for
the first actual T6 Tm, then low through remaining T6/E. This corrects the
contradictory §5.2 prose. Idle/reset high is a portable ownership convention. See the
[HDL user guide](../hdl-user-guide.md) for integration requirements.


### External wait sampling

`mem_t425bus.mem_wait_i` extends the attached memory cycle without changing
the CPU's native bus handshake. The controller uses the last processor-falling
sample strictly before nominal end-T4 to decide initial wait insertion. A high
sample inserts at least one W period, even if the pin is low at nominal end-T4.
During waiting, each falling sample controls whether the next processor rising
edge starts T5; a high sample during EW continues the wait. Without an inserted
wait, T5 may start on either processor edge. This digital interpretation follows
section 5.4 and reproduces all three timelines in datasheet figure 5.9.

The nominal position pauses in T4 while actual strobe age advances and saturates.
S1 therefore expires after its configured duration, while S0, read/write strobes
and delayed S2–S4 follow the extended end of T5. Reads capture at that final T5
edge. T6/E completion uses actual processor phase, including inserted waits.
No finite counter limits wait length. The native response is delivered once
through the existing bridge after the pin cycle completes.

### Periodic external refresh

`clockin_tick_i` is a controller-domain clock enable: one sampled pulse per
5 MHz ClockIn period. The board clock wrapper supplies it alongside the
existing 2× processor clock; the controller generates no clocks. For a 20 MHz
processor, each reference period contains eight Tm edges; at 22.5 MHz it
contains nine. Other declared ratios need an exact rational tick schedule.

The selected preset or custom fields enable refresh at 18, 36, 54 or 72
reference periods. Presets 8 and 9 disable it. A periodic deadline sets one
coalescing due flag. `refresh_pending_o` becomes high at the next processor
rising boundary and stays high until refresh T1. A captured normal access
finishes first; pending refresh then takes idle external-bus ownership.
Incoming normal requests must retain their payload until their own completion.
Refresh emits neither native ready nor a new native read-data value.

The refresh prefix occupies two R intervals. The first releases pads and keeps
strobes inactive; the second drives the refresh address and takes
`not_mem_rf_o` low. MemAD2–11 carry the row, MemAD12–30 are high, MemAD31 is
low, D1 is low and D0 high. Address output enables release after T2. Read and
write-byte strobes stay high; S0–S4 and MemWait/EW follow the normal timing
rules. The refresh strobe remains low through T6/E, giving a no-wait pulse of
Tmx+Tm. Zero S2–S4 are inactive during R by the portable ownership convention.

The reference counter starts at zero and reloads at each deadline independently
of bus service. Multiple missed deadlines coalesce into one pending refresh.
The ten-bit row counter starts at zero, wraps at 1024 and increments on refresh
completion. A deadline coinciding with refresh T1 is consumed by that cycle.
These seed, reload, rollover and coalescing choices are documented model
conventions; the datasheet does not establish those internal details.
Synchronous reset cancels pending work and restores both counter seeds.

The controller has no CPU or internal-RAM stall control. Only an external
request waits for refresh ownership. The standalone bus does not automatically
start the initial eight refresh/dummy cycles. Its attached owner supplies that
burst, configuration sequencing and Analyse retention. External DMA ownership
is implemented; physical board validation remains separate work.

## Attached memory configuration and boot

`t425_memory_top` connects `t425_top(MEMORY_NATIVE)` to `t425_memory` and its
programmable pin controller. The existing native transaction contract is
unchanged. Configuration, initial refresh and periodic refresh own the external
pins; internal RAM and reserved-register interfaces bypass this ownership.
The controller accepts runtime timing fields from its configuration owner at an
idle boundary. There is no CPU software configuration register interface.

Pin-source startup counts 144 ClockIn events, then an internal window of
64 leading events, 64 scan events and 16 trailing events. All 32 multiplexed
pins begin high and fall successively at two-event intervals. MemConfig follows
the board's connection to those driven pins. The model samples it one Tm edge
after each transition; it does not sample a separate resistor vector.
The controller then reads all 36 configuration addresses with default 24Tm
timing, even when a preset was selected. MemConfig is captured at the actual
end of T5, inverted to recover the ROM bit, and assembled least-significant bit
first. A valid preset or default strap result wins over the external stream.
The complete selected fields are applied atomically before normal traffic.
These counts and precedence follow [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425),
sections 3.7 and 5.7, printed pages 9 and 32–38.

After the declared post-configuration delay, one manual request owns eight
consecutive refresh cycles. Each includes R,R and the selected T1–T6/E timing;
refresh-disabled configurations use eight equally timed quiet cycles and ignore
MemWait. No periodic or native transfer can interleave. The final request-low
rearm precedes memory readiness. The source does not quantify the
configuration-dependent post-delay: `POST_CONFIG_CLOCKIN_PERIODS=0` is an
explicit model default, not authentic elapsed reset timing.

Power reset initialises retained configuration and its valid flag. Ordinary
reset aborts transactions but keeps the last complete selected fields. Analyse
reset reuses valid fields and skips both scans and the initial eight cycles;
without prior valid fields it reports a fault and leaves execution held.
A normal reset interrupted during scanning preserves the previous retained
configuration. This follows section 3.8, printed page 9; power initialisation
and invalid-retention diagnostics are explicit board/model contracts.

The raw reset reaches the core and link engine together. A separate
`memory_init_hold_i` inhibits initial CPU fetch and prefetch in both boot modes.
Early link receive and internal count-load remain available; link workspace
adoption can finish while CPU execution is held. External bootstrap writes
retain their native request until startup permits completion. `boot_done_o`
reports link count-load; `memory_ready_o` reports memory startup. They are
separate conditions. Soft START re-arms link boot without repeating the physical
memory configuration sequence.

### Analyse ROM startup and process slices

A valid Analyse reset can leave the core waiting at ROM entry after memory
configuration is ready. The reset descriptor already contains the ROM workspace,
but the bootstrap process has not begun executing while Analyse remains high.
The slice-accounting predicate excludes `analyse_rom_wait`, alongside the
existing boot and halted-state exclusions. Global timer clocks still advance
from external ticks independently of that process-accounting gate.

Previously a long Analyse ROM wait accumulated two slice periods and sent the
first entry jump through the scheduler, with an extra write to the bootstrap
workspace's saved instruction pointer. Bootstrap still reached its target in
the observed case, but the startup delay incorrectly consumed the process's
slice. The exclusion removes that write and scheduler trip without changing
normal execution, timer rates or native memory timing.

Datasheet §3.8 explicitly delays ROM bootstrap until Analyse falls. Treating
that interval as non-executing process time follows the existing idle/boot
slice contract; it is not a claim about a recovered silicon counter seed.

### External DMA ownership

External DMA now owns the physical address/data pins through `dma_req_i` and
`dma_granted_o`. It is separate from the existing CPU/link-engine memory
transfers. The controller finishes an accepted cycle and outstanding refresh
before granting the external requester. During grant, byte output enables are
zero and Rd, WrB, S0–S4 and Rf remain inactive. RefreshPending stays driven:
refresh due during grant waits for release and never forces revocation.

The controller samples the request on its local processor falling boundary,
modelling the aperture immediately before that edge. An idle HIGH sample
grants at +4Tm. The source specifies idle address release at +3Tm; this
attachment already releases idle pads and does not reflect internal addresses. A LOW sample removes grant at +2Tm;
external activity can resume at +3Tm. The four-Tm advance guarantee is measured
before end of T6, even when an E interval follows. Later samples and recovery
reassertion use the documented model policy rather than an exact silicon
latency claim. These requirements follow [SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425),
§§5.5–5.6, printed pages 26 and 29–31.

The attachment keeps DMA disabled during configuration and the eight-cycle
initialisation burst. It then holds startup memory readiness while a sampled
request or grant is pending, so held-reset DMA precedes bootstrap. Once normal
Run ownership starts, runtime DMA does not lower memory readiness: internal
CPU/link work continues and only external transactions wait.
