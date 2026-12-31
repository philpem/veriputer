# Subsystem repair contracts

## Internal RAM portability

`mem_core` uses a shared 32-bit array with four byte write enables by default.
ISE 14.7 can pack the default 4 KB storage into one RAMB36. Quartus II 13
selects four `mem_tdp_byte` banks through its built-in `ALTERA_RESERVED_QIS`
define; its inference does not accept the shared-array template. Keep
`mem_tdp_byte` in every source closure that includes `mem_core`.

Both storage forms use separate clocked port processes and unconditional
WRITE_FIRST results. Preserve public last-read holding in `mem_core` when
changing either template. The common controller excludes colliding writes
and masks undefined raw read results from inactive ports. Zero initial
contents, retention through reset, byte masks and response latency apply to
both forms.

Run `python3 scripts/check_quartus_ram.py` with Quartus on `PATH`, or select
an existing image with `--docker-image`. This standalone mapping gate checks
the default RAM capacity and a register budget; the generic Xilinx inference
gate alone does not catch the Cyclone II failure. Use the public-port protocol
and reset tests to check behaviour separately from resource mapping.

Verilator inspectors call `peek_word(index)` to read storage on demand.
Avoid reconstructing a full word array on every storage change: that creates
simulation work proportional to RAM depth. The function is read-only, is
excluded from hardware, and provides no image-loading path.

### Comparing storage forms in Vivado

Use the same PR revision, top module, part, parameters, constraints and
synthesis settings for two clean builds:

| Build | Verilog defines | Internal storage |
|---|---|---|
| Default | Leave `T425_RAM_BYTE_BANKS` undefined | One word-wide array |
| Byte banks | Add `T425_RAM_BYTE_BANKS` to the existing defines | Four byte-wide banks |

The override applies to every `mem_core` in the build. It tests whether the
previous byte-bank implementation or the new word-wide form maps better in
Vivado. Selection is by presence: defining `T425_RAM_BYTE_BANKS=0` still
selects byte banks. Remove the define to restore word-wide storage. Quartus
always selects byte banks, including when the override is absent.

Record the Vivado version, source revision, effective defines and parameters,
hierarchical LUT/register usage, RAMB18/RAMB36 counts and synthesis warnings.
Compare RAM usage in the `mem_core` hierarchy as well as the complete design;
whole-design LUT counts can include unrelated logic. Inference and simulation
checks with ISE, Quartus, Yosys and Verilator do not establish which form
Vivado will prefer. Vivado qualification remains pending.

## Parallel host adaptor maintenance

`rtl/adapters/c012_parallel.v` reuses `c011_mode2` as its C012 register front
end. Preserve the held-valid byte-lane handshake: acknowledge host output
only when the core consumes the byte, and release core input only after the
host data-read cycle has ended. The delayed receive acknowledgement prevents
the next byte from changing an active host read. Keep the shared clock and
reset contract explicit when adding bus wrappers. Preserve the receive-offer
gap inside the bridge: boot peek replies may advance the byte on
acknowledgement while keeping physical valid high.

Keep hardware source inventories in `Makefile`, `scripts/rtl_sources.py` and
`rtl/t425/t425.core` consistent when changing adaptor dependencies. The direct
adaptor needs `c011_mode2`, with no serialiser dependency. Include its
standalone elaboration in syntax, lint and synthesis checks; run the normal
code-change gates after changing RTL, tests or build integration. The
[adaptor verification](../verification/links.md#direct-parallel-host-adaptor-tests)
checks both lane ownership and host-to-core integration.

## Repair contracts

These entries record the behaviour protected by each repair regression. The
tracked tests provide the executable checks for these contracts.

### Repair: fetch

Prefetch completion cannot override a same-cycle store invalidation. The successor-word self-modifying-code regression checks the executed result independently of trace agreement.

### Repair: mul

Signed mul checks the sign-corrected high product word, including a zero high word with a negative low word. Unsigned lmul and wrapping prod remain unchanged.

### Repair: div

Division error detection uses the original signed operands: MinInt / +1 is valid; MinInt / -1 and divisor zero set Error.

### Repair: shr

[Inmos (1988)](../reference.md#inmos-acwg), section 5.3.7, specifies zero-filled shifts. `shr` is logical in both model and RTL. Counts at least 32 return zero as the project convention beyond the formally specified range.

### Repair: lsum

`lsum` returns the 33-bit sum carry directly. An exact total of 2^32 has carry 1; the transcription’s strict-greater-than test does not match the carry contract in
[Inmos (1988)](../reference.md#inmos-acwg).

### Repair: ispy-ack

An unequal-index link must return ACK from its connected receive port. Check
both directions independently of the CPU. All five topologies require exact
full maps after the soft-input and START polling repairs. Preserve the
reference hard ALT State.s offset at Wptr - 12 and the independent soft ALT
wake regression when investigating the remaining discovery behaviour.

### Repair: timer

Timer expiry uses the same modulo-2^32 ordering as timer queue insertion. A tin spanning clock rollover waits until its deadline; valid intervals are below half a timer period.

### Repair: slice

SliceCount advances from the selected timer tick while a process runs.
External-tick slices no longer depend on instruction or copy latency;
`SELF_TICK` retains virtual quanta. Public scheduler traces compare register
and divide workloads at two tick rates.

### Repair: memory-reset

Clear response and ownership state on synchronous reset. Preserve memory contents; test reset before setup writes and after accepted CPU or engine transactions.

### Repair: memory-collision

Mixed-port accesses to one word are undefined when either port writes. Include fast reads in arbitration and stall conflicting fetches or DMA.

### Repair: link-lanes

Byte stores and input DMA must preserve the other bytes of a channel word. Pass CPU byte enables through to the link register bank and merge each lane.

### Repair: link-completion

`step_i` starts work; the owning DMA must still retire once memory is ready.
Deliver the byte, advance its cursor and acknowledge input exactly once.

### Repair: link-command

[Brüstle (n.d.)](../reference.md#inmos-microcode) LinkIn and LinkOut finish a selected memory operation before
returning to their PRI ALT. Retain overlapping commands and the DMA payload.
LinkInData precedes an input command; commands precede new transport work.

### Repair: link-event

A pending ReadyRequest waits for AckReady rather than keeping the pump active. Prevent the same guard from re-entering before its event is acknowledged.

### Repair: hard-alt

Hard-channel ReadyRequest reads and updates State.s at Wptr - 12, matching
[Brüstle (n.d.)](../reference.md#inmos-microcode) HandleChannelRequest and the other ALT paths. A blocked hard-link
ALT wakes and selects its input guard.

### Repair: event-alt

T425 section 6 requires ALT readiness without acknowledging the event. Keep guard enable separate from EventWaiting and consume only with the selected input.

### Repair: move-wakes

[Brüstle (n.d.)](../reference.md#inmos-microcode) Move, from line 1019, saves the copy cursor for interruption;
FinalStep, lines 847-860, completes a soft rendezvous. Service timer, link and
event wakeups at copy checkpoints, resume exact bytes and commit IO once.

### Repair: analyse-bootstrap

T425 section 3.8, Table 3.3, passes the halted Iptr and workspace descriptor to
the bootstrap. Retain that snapshot, mask reset flags and hold ROM entry while
Analyse stays high. Preserve low-page memory; software initialises timer heads.

### Repair: event-fetch-adoption

Adopt a prefetched word only when the current opcode is allowed to execute. An event service at a word-end prefix must resume that prefix rather than skip it.

### Repair: diss-fetch-route

[Brüstle (n.d.)](../reference.md#inmos-microcode) diss, lines 1589-1597, calls IsThisSelectedProcess, lines 775-787.
Route diss through its selection sequencer before adopting the next word.

### Repair: serial-retirement

A synchronous producer retires valid on the ACK edge. Do not capture its old byte again on that edge; verify exact wire-frame and retirement counts.

### Repair: serial-parser

The wire parser must keep receiving ACK tokens while parallel RX waits for its consumer. Keep parsing separate from the held receive byte.

### Repair: serial-ack

Determine ACK ownership when its token starts. Idle or queued-byte ACKs must not complete a later transmission; preserve ACKs overlapping active DATA.

### Repair: boot-serial-retirement

Remove the old serialiser workaround that changed data during ACK. Use the
registered reply index and check four distinct bytes, the final retirement and
transfer of a queued command to the next owner. Four reply bytes need only a
two-bit index.

### Repair: boot-handover

A boot re-arm must not replace an outstanding memory request. Stop new launches, retire accepted work once and clear obsolete channel requests. Keep pending wire data unacknowledged while draining. On explicit START, release the retained port shadow so the next bootstrap can poll the still-held byte, as specified by [Harriman (1988)](../reference.md#harriman), section 2.

### Repair: lint-failures

Stop the lint recipe on the first failing command so a later successful check cannot hide an earlier RTL error.

Keep latch warnings fatal with `-Werror-LATCH`, even when other warnings use
`-Wno-fatal`. Every generic synthesis profile must reject remaining latch
cells explicitly: Yosys `check -assert` accepts legal latches. The negative
controls in `tests/test_latch_gates.py` exercise both Makefile gates with an
intentional latch; preserve those checks when changing the tool commands.

### Repair: required-yosys

A required synthesis check must not silently succeed without its tool. Honour
the selected YOSYS executable and report missing tools as errors.

### Repair: required-builds

Keep optional-tool skips, but fail throughput and occam tests when an installed tool cannot build their required program or RTL model.

### Repair: handover-activity

A losing bootstrap byte is captured only on the handover edge. Present its candidate independently of memory ready to break the combinational path from boot completion through engine activity and CPU requests back to ready. Normal RX remains disabled during boot; retained ownership and ACKs are unchanged.

### Repair: hardware-validation

Keep RAM writes on ordinary memory ports so RAM can infer block memory. Retain bounded Xilinx BRAM checks and CI coverage. The resource reports precede ABC and are not LUT or timing estimates.

### Repair: current-word

[Brüstle (n.d.)](../reference.md#inmos-microcode) BuildNextInstruction, lines 1097-1117, reads each instruction byte.
Reload the current buffered word at the next undecoded byte after an aliasing
store drains. Retain consumed prefix state and prevent stale decode strobes.
This enforces the project trace model; [Inmos (1988)](../reference.md#inmos-acwg) 11.1 does not specify a silicon
self-modification interlock. Nonalias stores retain their cycle counts.

### Repair: link-reset-wire

[Brüstle (n.d.)](../reference.md#inmos-microcode) LinkOut, lines 282-291, resets logical ready/requested state.
Preserve the transport ownership of an already offered byte until its ACK. The
parallel API has no capture or cancellation signal, so offers are irrevocable.
This is an explicit interface policy, not a measured silicon cancellation
guarantee. Cover reset during DATA, ACK wait, queued offer and DMA retirement;
a new output must survive the old ACK.

### Repair: engine-wake-pc

[Brüstle (n.d.)](../reference.md#inmos-microcode) j/cj update IptrReg (1166-1177); Run saves that register (560-576,
479-490), and the main loop handles channel tokens between instructions
(2176-2182). Save the actual branch continuation instead of its fallthrough.
Preserve the saved copy cursor for interrupted moves.

### Repair: core-command

A link port can defer a CPU token until accepted DMA or input data retires.
Keep one command outstanding and wait for `cmd_done` before using its reply.
Submit each token only when its state advances, preventing repeated commands
while a memory transfer holds that state. Pause decode during the wait and
allow StatusEnquiry followed by Enable without a spare cycle. [Brüstle (n.d.)](../reference.md#inmos-microcode)
resetch HandShake (1524-1539), enbc (1617-1629), and disc (1654-1666) require
the handshake or status reply before continuation.

### Simulated host read deadlines

Keep deadline accounting in `tb/ispy_read_protocol.h` shared by all three
ISPY socket harnesses. Use declared nominal processor cycles, including
reset clocks, for semantic expiry. Keep the host's monotonic wall watchdog
separate and terminate each demand-read reply even after partial expiry.
Never restart a read deadline when a byte or frame arrives. Test exact-cycle
boundaries, queued excess bytes and execution-speed independence alongside
legacy socket clients and complete ISPY maps.

## Functional-block timing choices

Algorithm selectors use module-local named constants from
`rtl/t425/t425_algorithms.vh`. Include that header inside each module body and
add `-Irtl/t425` to Verilator and Yosys source commands. The header
intentionally has no global include guard: each module needs its own local
constants. Verilog-2001 permits the parameter defaults to reference those local
constants.

`SHIFT_ALGORITHM=SHIFTER_SERIAL` and `CRC_ALGORITHM=CRC_SERIAL` are the stock
zero defaults. `SHIFTER_BARREL` and `CRC_PARALLEL` select faster
implementations. Both parameters pass through `t425_top`, `t425_hw`, `soc2`,
`ispy2` and every `ispy_net` node. The previous `CYCLE_ACCURATE_SHIFT` API is
superseded. Keep timer-source selection independent of algorithm selection.

Give further blocks their own selectors and independent reference-derived
clock tests. Do not claim whole-processor timing accuracy from these blocks.
Default synthesis covers stock hardware; the optional core configuration covers
both accelerated implementations, and a standalone serial CRC synthesis pass
retains the CRC datapath that the default disabled T800 feature gate removes.

### Multiplier completion


The multiplier's `done_o` describes the impending final iteration edge, and
`product_o` exposes the final sum before that edge. Start is combinational from
accepted decode, guarded by the same dispatch conditions as shift/CRC. Retain
operand shadows for signed high-word correction and FMUL rounding; the unit
latches its own operands directly. Starts during an active request are ignored.
Do not register either launch or completion again: doing so adds clocks to
LMUL's 33-clock interface. Keep instruction padding in the core, outside the
bit-iteration unit.

### Aligned MOVE and trace writes

Aligned MOVE uses the coupled RAM port only in real-time mode. The top passes
`SELF_TICK` to the core's `VIRTUAL_TICK` parameter; retain the legacy byte path
for virtual scheduling. Read/write pairs remain atomic, and copy checkpoints
yield to an active engine pump. An engine waiting for link input must not block
the copy merely because it is busy. Advance saved source/destination/count only
after the write, and invalidate instruction buffers on actual word stores.

`wr_copy_word_o` is trace metadata, not another memory operation. Every JSON
harness must expand marked word writes into four ascending byte tuples and
update its mirror per lane. Other word stores retain word tuples. Never infer
this from the instruction committed on that edge: resumed MOVE writes belong to
a later instruction under the established trace contract. Synthesis covers the
virtual byte path in the default core and the real word path in the optional
`SELF_TICK` =0 configuration.

### Deferred instruction timing

Accurate instruction timing is an explicit whitelist controlled by
`ACCURATE_INSTRUCTION_TIMING`. Count elapsed edges from accepted final decode;
the final padding edge is itself the architectural commit. `StPad120` holds
A/B/C and Error actions until then. Select TESTERR's count from old Error and
FMUL's count from the actual rounding decision. Keep reset, HaltOnError's
0-to-1 transition and timer progression identical to the native paths.

Prevent final-byte prefetch adoption from overriding a routed timing state; EQC
must leave `dec_reg_only` when accurate mode is enabled. Stock shifter/CRC
units already meet their counts, and accelerated choices must bypass padding.
Keep virtual MOVE timer policy intact; its word path remains real-time only.
Default synthesis covers native timing, while the optional accurate mode,
real-time MOVE and accelerated unit configuration retains the new logic.

## Maintaining scheduler timing

Accurate scheduler budgets are priority/queue/path dependent. Use the clean
internal-memory contract in
[Architecture](../architecture/scheduling.md#scheduler-priority-and-queue-timing-contract)
and preserve the published ENDP 13-clock count versus recovered Rev C
11/12-clock discrepancy; recovered control paths are reference inference, not a
silicon timing capture. Keep prefixes, refill, commit and idle entry separate.
Native mode stays accelerated, and asynchronous callers and resumable contexts
require their own tests. Document new discrepancies with their discriminating tests and
gate each repair independently. Do not add native external-bus waits to
imitate the optional T425 pin controller.

### Continuation checkpoints


For bounded continuation timing, keep checkpoint execution and first read
request separate from next-byte acceptance. The resume pad must issue no
RAM request and no virtual timer quantum. MOVE's entry flag blocks the
unaligned source read until the following edge; reset clears it and the
private resume selector. Preserve the deferred high opcode's trace fields
while restoring the low timer frontend. Unsupported continuation flags
retain the routed fallback rather than inheriting ordinary restore budgets.

## Maintaining arithmetic selectors

`MUL_ALGORITHM` is forwarded through all processor wrappers and network nodes.
Its named values are `MULTIPLIER_SHIFT_ADD=0`, `MULTIPLIER_BOOTH_RADIX4=1` and
`MULTIPLIER_INFERRED_DSP=2`. Use `--mul-algorithm serial|booth|dsp` with
`scripts/run_sim.py` or `scripts/run_tvs1.py`; non-default builds use a
separate cache suffix and TVS provenance records the selector. Synthesis must
cover all three generated implementations. Non-zero algorithms skip artificial
timing padding for their affected instructions in both instruction timing
modes. The DSP option uses portable HDL inference; see the [DSP pipeline constraints](../architecture/arithmetic.md#inferred-dsp-multiplication). Resource mapping and clock frequency require separate measurement.

### Divider selectors

`DIV_ALGORITHM` follows the same forwarding and timing policy as
`MUL_ALGORITHM`. Its values are `DIVIDER_NONRESTORING=0`,
`DIVIDER_NONRESTORING_2BIT=1` and `DIVIDER_NONRESTORING_4BIT=2`; CLI names are
`--div-algorithm serial|two-bit|four-bit`. The two-bit build suffix is
`_div2bit`, independent of the multiplier suffix. The four-bit build has its
own cache suffix, `_div_four_bit`. TVS provenance verifies all three
selections. The divider preserves its existing restart-on-start behaviour even
while busy; the core issues one start pulse per operation. This differs from
the multiplier's ignore-while-busy protocol.

### DSP pipeline and mapping checks

The inferred DSP multiplier is selected with `MUL_ALGORITHM=2` or
`--mul-algorithm dsp`; simulation and TVS builds use a separate `_dsp` cache.
The selector uses the same no-padding policy as Booth. Preserve the distinction
between resettable validity/result state and unreset private datapath registers
when modifying it: resetting every pipeline register can prevent DSP packing.

Run `python3 scripts/check_arithmetic_fpga.py` to compare standalone multiplier
and divider mappings for Xilinx 7-series and Lattice ECP5. The script retains
source snapshots, source/tool hashes, synthesis scripts, logs, mapped netlists
and Markdown/JSON resource tables. `--output` changes the artefact directory;
`--jobs 1` limits synthesis concurrency. This is a full mapping comparison,
separate from the bounded BRAM gate in `scripts/check_fpga.py`. It does not
run placement or routing and does not report physical maximum clock frequency.

## Maintaining explicit write selection

Keep the narrow write-source defaults at the start of the main clocked
process and the destination's nonblocking case after every original write
site. Source IDs are local labels: when adding a source, update its final case
and check its width. Do not turn the architectural write into a blocking
assignment, move it to another clock edge, or move a task-local expression
outside its input's lifetime. Check late overrides, reset priority and held
values when changing a write site.

For link-bank changes, preserve priority independently for each byte lane,
including writes to different word addresses. The public `bank` mode in
`tb/tb_link_engine.cpp`, selected by `tests.test_link_engine`, checks masked CPU
writes against real boot and DMA traffic, initialization and reset retention.
The bank's reset-independent storage is intentional.

## Maintaining shifts and bit operations

`SHIFT_ALGORITHM` also controls LSHL/LSHR. Their serial word-skip unit shares
the core's serial completion state with SHL/SHR, using the saved opcode to
select outputs. Counts above 64 stay on the direct compatibility path. Avoid
computing both dynamic 64-bit barrel directions for the serial option: the
barrel hardware belongs only in its generate branch. TVS accepts
`--shift-algorithm serial|barrel`, checks it in replay provenance, and gives
barrel models a separate `_barrel` cache. The FPGA comparison includes both
long-shift choices.

### Normalisation

NORM uses `--norm-algorithm serial|parallel` in simulation and TVS. The
parallel choice maps to `NORMALIZER_CLZ_BARREL=1` and adds `_norm_parallel` to
its cache. All hardware wrappers and serial boot forward `NORM_ALGORITHM`;
replay provenance verifies it. Compute the serial reference target from its
final count, not a separate leading-zero detector at decode. The serial
completion state shares the existing deferred result/trace path with shifts.
Reset must cancel the unit and any pending reference-overhead packet.

### Bit count

BITCNT uses `--bitcnt-algorithm serial|parallel` in simulation and TVS. The
parallel choice maps to `BITCOUNTER_PARALLEL=1` and adds `_bitcnt_parallel` to
its cache. All wrappers forward `BITCNT_ALGORITHM`; TVS replay provenance
verifies it. Serial BITCNT shares the serial completion state, gated by the
T800 instruction option. Its final bit contributes to the result before
retirement, avoiding an extra completion clock. Zero uses direct decode. The
parallel population-count tree belongs only in its generate branch.

### Bit reversal

Keep BITREVWORD and BITREVNBITS on the current parallel datapath with accurate
padding. The core has no BITREV algorithm selector. Check native one-clock
execution separately from BITREVWORD's 36-clock accurate count and
BITREVNBITS's `n+4` count for zero through 32. Preserve out-of-domain
compatibility values without extending the reference timing claim. See the
[findings and decisions](../decisions.md#parallel-bitrev) for the
decision.

## MOVE2D filter restoration

MOVE2D resume must restore the private filter latch from status bits 11:10.
High-priority handlers may execute MOVE2D and replace that latch before the
interrupted process resumes.

## Aligned MOVE2D maintenance

MOVE2D shares the aligned MOVE read/write states. `SELF_TICK=0` selects the
core's `VIRTUAL_TICK=0` path; keep virtual-tick copies on the byte loop. Check
whole-row eligibility before issuing word reads. Filter masks come from the
latched source word, and a zero mask must suppress both the physical write and
`wr_valid_o`. Advance the MOVE2D cursor even when its filter skips every lane.
Keep read/write pairs atomic and update row state only after the transfer.

`wr_copy_word_o` also marks filtered MOVE2D stores. Harnesses must expand only
the enabled `wr_be_o` lanes, in ascending address order, updating their mirrors
per lane. Preserve the metadata for resumed writes even when they attach to
the next instruction's record. Instruction-buffer invalidation follows actual
stores, including partial masks; skipped words do not invalidate code.

Keep MOVE and MOVE2D accurate padding separate from native transfer state.
Aligned MOVE takes `2*w+8` clocks with accurate timing and `2*w+2` natively;
both profiles share the same two-edge word transfer and commit machinery.
MOVE2D's uninterrupted aligned-row contract with
`MOVE2D_ALGORITHM=MOVE2D_T425` is T425 table 11.21's `(2*p+23)*r`; native
timing is `2*P+r+9`. MOVE2DINIT keeps
three ordered parameter stores and delays its final store/commit only for the
accurate eight-clock count. Reset must suppress direct word strobes, trace
outputs and stale padding. A high-priority MOVE2D may change the live filter,
so restore it from the suspended process's status before the next low-priority
word. Preserve the existing byte fallback and saved-cursor layout when changing
shared copy states.

`MOVE2D_ALGORITHM` uses `MOVE2D_T425=0` and `MOVE2D_FAST=1` from
`t425_algorithms.vh`. Gate both initialisation and row padding on the T425
selector and accurate timing together. FAST omits this padding in either global
timing mode. Forward the selector through every core, network, hardware and
serial-boot wrapper. Simulation and TVS expose `--move2d-algorithm t425|fast`;
FAST uses a separate build cache and TVS replay provenance records the
selection.

## Standalone T425 memory timing modules

Keep `mem_t425bus` and `mem_t425_bridge` in the package RTL fileset, with
separate strict Verilator lint and Yosys synthesis tops. They are not yet
instantiated by `t425_top`; synthesis of the main core alone would remove
them and leave their implementation unchecked.

Direct controller bounds are T1–T6=1..4Tm, EARLY_WRITE=0..1, S1=0..31 and
S2–S4=0..31. Constant invalid-configuration branches must fail elaboration
and Yosys hierarchy checking. Zero S2–S4 follows the special waveform in
table 5.3 note 7 and figure 5.19, correcting the contradictory §5.2 prose.
Keep its first actual T6 period distinct from the rest of T6/E. For ROM configuration, table
5.10 contains ROM bits; MemConfig receives their inverse. Late write is the
ROM bit, while high MemConfig means early write, despite the contradictory
sentence in §5.7.2 on page 35.

Preserve controller reset phase and both domains' common-reset contract.
Do not connect a one-Tm ready pulse directly to a processor-domain arbiter,
or remove the controller's low rearm gap. Before enabling backend 0, add
physical board qualification. The explicit attached wrapper provides external
DMA and configuration, the initial eight refresh/dummy burst and reset/link readiness.
Periodic refresh and its two R periods are supported. The post-scan delay is not quantified by the current reference corpus.
Expose any chosen delay as a documented model convention until further
evidence establishes its authentic duration. Pin waveform tests and synthesis remain separate
from board setup/hold and clock validation.

## Attached configuration ownership

Keep native transaction ownership separate from configuration and refresh.
The runtime 47-bit controller load is accepted only at a fully idle edge; it
suppresses launch on that edge and applies all fields atomically. It belongs
to the memory scheduler, not a CPU software configuration interface. Normal
ready, manual refresh done and configuration load status are separate channels.

Use power reset only for retained fields/valid initialisation. Ordinary raw
reset cancels the controller and bridge tokens but retains the last complete
selected configuration for Analyse. A partially scanned stream must not replace
it. Analyse without prior valid configuration leaves readiness low and reports
a diagnostic. Soft START must not restart physical configuration.

Pin-source configuration must retain the 144+144 ClockIn counts, actual driven
pin transitions, all 36 default-timed reads and preset precedence. Capture
MemConfig at actual end of T5, invert each bit and decode LSB first only after the
full stream. ROM high means late write; physical MemConfig high means early.
This corrects the isolated page 35 prose using table 5.10, figure 5.20 and the
tied-ground example ([SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425),
printed pages 34–38). Preserve this corrected reading and its regression
when changing the scanner.

Initialisation is one held manual request for eight cycles. The controller must start the
next first R interval at the previous terminal processor rising edge, with no native or
periodic interleaving and one final done. Quiet cycles use the same duration,
suppress pads/strobes and ignore wait. After the final done, sample request low
before publishing memory readiness. A series of eight independently rearmed
requests would add gaps and does not implement this burst contract.

The CPU startup hold is independent of link count-load and only applies before
execution begins. Raw reset continues to reach link receive logic; internal
engine RAM and reserved-register accesses remain available while held.
`memory_ready_o` crosses as a sticky level through two CPU synchroniser stages;
other attachment diagnostics are Tm-domain levels. Preserve the bridge's stable
bundled paths and common-reset contract. Do not add fabric clocks or blanket
pin synchronisers to claim board timing equivalence.

`POST_CONFIG_CLOCKIN_PERIODS=0` is a documented simulation/model default.
Neither the datasheet nor the reviewed family references quantify the
configuration-dependent delay. Keep that limitation, refresh counter model
conventions and physical DMA qualification limits explicit in documentation
and release claims.

### Analyse ROM wait is boot time

Keep `!analyse_rom_wait` in the process slice-accounting predicate. A reset
ROM descriptor is valid before bootstrap executes, so `wptr != NOT_PROCESS`
alone does not establish a running process. When reused memory is already
ready, the distinct Analyse pin hold still suppresses bootstrap execution.
Do not remove that exclusion when adding another startup hold.

The global hi/lo clock update remains independent. Do not gate all ticks with
Analyse: an ordinary running process may continue until its permitted Analyse
descheduling halt, and its execution time still counts. Ordinary instruction
memory waits also retain their process accounting. This repair excludes only
the existing ROM startup wait predicate; it changes no timer rate or memory
protocol.

Use §3.8's explicit bootstrap wait and the project's existing idle/boot slice
contract together. The implication that startup consumes no process slice is
a model accounting decision, corroborated by the independent immediate-release
comparison, rather than an undocumented silicon seed assertion. Run the
Analyse startup slice regression after editing these gates.

### Maintain external DMA ownership

Keep accepted normal/manual/refresh cycles indivisible. Outstanding refresh
precedes initial grant; new refresh debt during grant stays visible and cannot
revoke it. Quiet grant/recovery means pad OE zero and inactive Rd/WrB/S/Rf,
with RefreshPending still driven. `busy_o` includes grant; configuration cannot
load fields while DMA blocks ownership. Preserve the normal low-request rearm
and stable pending payload: a DMA grant never acknowledges a native request.

The attachment alone gates `dma_enable_i` during scan and initialisation. Its
startup handover waits for sampled request/grant before publishing readiness.
Do not lower readiness during Run DMA or add a global CPU hold: internal CPU
and link transfers remain live. Scope `dma_pending_o` to latest sampled request
OR grant, independently of a newly offered native transaction.

Keep the F0 aperture model and inclusive edge counts explicit. Four-Tm notice
is relative to end of T6 rather than a following E interval. Late notice and
reassertion during recovery need a deterministic documented model policy;
physical setup/hold and reset-time driver release remain board obligations.

Before an RTL commit, run smoke, full test, synthesis and strict documentation.
Full regression duration depends on hardware configurations, tool versions
and cache state; historical timings are not a planning guarantee. Routine CI
selects short
pin/ownership witnesses; full TVS/ISPY and synthesis remain release/on-demand.

The configured BootDMA handover starts periodic cadence even while CPU
startup readiness is LOW. Do not gate that cadence solely with memory
readiness: refresh debt must remain observable during a held-reset grant.
An actual grant blocks normal transfers and configuration loads independently
of `dma_enable_i`; lowering admission permission cannot revoke ownership.
A deadline coincident with an initial grant wins refresh priority. New debt
during an existing grant remains pending until the external owner releases it.

## Maintaining FPU helper optimisations

Keep the exponent guards, signed nine-bit bound and caller positions 31/63
consistent when changing integer checks. Preserve MinINT inclusion, positive
exclusive bounds, fractional acceptance and post-rounding checks. In shift-jam,
each selected fixed-distance stage must retain discarded information before
the next shift. Numerical bits and completion cycles are separate assertions.

Preserve both synthesis-exclusion guards on the simulation references and their
unknown-input overrides. Run the manual four-state fixture from the repository
root with Icarus and `vvp` on PATH:

```sh
python3 tests/fixtures/fp-helper-xz/check.py
```

It compiles the current modules, compares independent wide-math references and
requires mismatches from unguarded synthesis-view negative controls. Temporary
builds honour `TMPDIR`. The fixture is a manual supplement to the existing
numerical and whole-core suites; it introduces no CI tool dependency or skip.
