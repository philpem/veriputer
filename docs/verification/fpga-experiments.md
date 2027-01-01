# FPGA experiment outcomes

These historical screens explain why candidates were parked or rejected.
They are source-specific measurements, not qualification of current hardware.
Local raw experiment archives were retired during maintenance cleanup.

## Parked prefetch comparison probe

A separate experiment distributed prefetch-word comparisons ahead of the original priority address muxes, including the nested control-address selection. It preserved the original expression for unknown simulation selectors. Both hardware-view leaf proofs, priority and X/Z negative controls, 7,273 directed cases and 24 focused tests passed. It was measured independently against PR #29; it is excluded from the link-completion source and has not received full regression or TVS qualification.

Under the same 20 ns constraint, Virtex-6 changed from 24,827 to 24,999 LUTs and 19.972 to 19.954 ns; Cyclone V changed from 13,582 to 13,673 ALMs and 31.62 to 31.52 MHz. Memory and DSP use were unchanged. These single fits show no useful gain for this profile, so the RTL remains a parked experiment. They do not establish the maximum achievable frequency under a tighter constraint or a combined result with the link-bank tap.

This limited probe was parked without full release qualification. The [FPGA implementation decision](../decisions.md#fpga-implementation) explains why its measured trade-off was not adopted.

## ENDP eligibility screening — parked

This research probe demonstrates screening before full qualification. Baseline
main `4c35fc31` has core SHA-256 `53cdd4b2d743e5b2c5de2aa632ab2aa81aaaeac6f046d7fd0d24375dc0502fc9`.
The uncommitted ENDP-only core was
`445840f42ccf0d7f68e2d91c878e0d5d762c0b0294242790aab7c373141ae8f3`;
it contains neither held PR34 routing nor PR28 bank changes.

Only the `endp_decode_read` consumer replaces general scheduler eligibility
with an ENDP-specific predicate. It retains accurate-mode/secondary-opcode,
clean-status, PC/next-PC, engine/port, A/A+4 and own-front/sentinel/range checks.
General `sched_arm`, every other caller, address arithmetic, state updates and
RAM arbitration are unchanged. Unknown opcode simulation uses the exact old
composite expression outside hardware. A full-source inverse restored the
baseline bytes.

The source-bound binary check passed in explicit-SYNTHESIS and pragma-only
views. Independent A+4 and own-front-minus8 mutations produced four actual
captured-flag/fast-read consumer counterexamples. Finite simulation passed
1,555 vectors, including 530 X/Z cases and two forced fallback witnesses.
Typed shared cutpoints and an arbitrary common accepted-ENDP enable bound
these checks: they are not whole-CPU induction, exhaustive four-state coverage,
RAM-content/latency proof or complete capture-state induction.

Smoke passed 372 tests. The alias, Analyse/reset/stall and fetch-coherence
methods listed in the [screening policy](../maintenance/fpga.md#screen-before-full-qualification)
passed on baseline and candidate: 36 alias rows, 32 safety scenarios and three
store-position programs. All alias rows were byte-identical, including
accepted-opcode→commit and →successor intervals. Baseline runtime was 53.543 s;
candidate runtime was 69.383 s. These figures measure the selected tests,
including their build behaviour, not the full regression.

One matched physical point per platform retained the existing parts/grades,
images and settings. The T425/C012/B008 profile uses accurate timing, 4 KB,
no external memory and T800/FPU/observation disabled. The PR32 physical parent
is retained as an FPU0 hardware-equivalent reference: current main differs only
in two numerical units proven absent in that hierarchy. No fresh baseline fit
or current enabled-FPU measurement is claimed.

| Metric | Retained parent | ENDP probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,252 |
| V6 occupied slices | 7,431 | 8,488 |
| V6 Fmax point | 62.613 MHz | 62.555 MHz |
| V6 margin at 16 ns | 29 ps | 14 ps |
| C5 fitted ALMs | 13,803 | 13,885 |
| C5 worst restricted Fmax | 41.79 MHz | 42.91 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −3.303 ns |

V6 uses 625 fewer LUTs but 14.22% more slices without a clock improvement.
C5 costs 82 ALMs (+0.59%) for a 2.68% single-fit clock point and still fails
50 MHz; its worst hold slack is +0.166 ns. RAM remains one RAMB36 on V6 and
four 1024×8 M10Ks/32,768 bits on C5, with zero DSPs and unchanged MIF bytes.
V6 reports no setup/hold/switching errors. Existing warning classes and C5
Critical Warnings remain; they are not a clean-warning or board-timing result.
The V6 control-set count remains 179, so an increase in that count does not
explain the poorer packing. The actual packing cause is unresolved.

Park the probe without production adoption or a code PR. Its results do not
justify the full qualification cost: no full 1,013-test regression, nineteen
profile synthesis campaign or five-suite TVS acceptance was run for this
source. The unchanged required landing gates remain available for a worthwhile
finalist. Single-fit points do not establish robustness, a frequency ceiling
or board I/O closure. The local raw-report archive was retired during maintenance cleanup. The
conclusions above describe this historical experiment and do not transfer
acceptance from another source.

## Store/prefetch comparison screening — parked

A second independent probe on main `4c35fc31` specialised the same-word
comparison used by fast-store prefetch for the default 1024-word internal RAM.
Candidate core SHA-256 was
`b2c16158f56438f8683c278ff480a104c3a75c069b5f79aaef6743fa7604460b`.
For a store already inside that window, the words are equal only when the
prefetch prefix is `0x80000`, its ten word-index bits match the store, and its
low address bits are zero. Prefetch eligibility uses the negation of that
equality: external and unaligned prefetch addresses remain different words.
Prefetch addresses remain arbitrary. Other geometries and unknown addresses retain the original
full-width comparison; original range, ownership and state guards are unchanged.

Source-bound checks passed in explicit-SYNTHESIS and pragma-only hardware
views. Two mutations of the upper-prefix/low-bit predicates produced four
counterexamples across the two hardware views at actual prefetch-issue
consumers. Finite full-arithmetic simulation
passed 1,405 checks, including 362 X/Z cases. A separate derived-address leaf
passed 131 checks, with 42 negative-control differences and two forced fallback
witnesses. Those leaf witnesses do not establish upstream four-state
reachability. Typed shared controls and a derived symbolic geometry bound the
proof; it is not whole-CPU induction or exhaustive four-state verification.

Smoke passed 372 tests. The three ENDP-screen methods plus
`tests.test_native_store_order.NativeStoreOrdering.test_word_store_waits_for_prefetch`
passed in 79.208 s, including the nondefault zero-internal-RAM fallback and
reset/store/prefetch ordering checks. The existing exact-source baseline
screen was revalidated; all 36 candidate alias rows were byte-identical.
No full regression, nineteen-profile synthesis or five-suite TVS acceptance
was run for this research source.

The parts, grades, constraints, retained FPU0 reference and profile are the
same as the preceding ENDP comparison. Each probe is independent:

| Metric | Retained parent | Prefetch probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,367 |
| V6 occupied slices | 7,431 | 7,871 |
| V6 Fmax point | 62.613 MHz | 62.523 MHz |
| V6 margin at 16 ns | 29 ps | 6 ps |
| C5 fitted ALMs | 13,803 | 13,829 |
| C5 worst restricted Fmax | 41.79 MHz | 40.63 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −4.612 ns |

Park the probe. V6's 510 fewer LUTs come with 5.92% more occupied slices and
no clock gain; C5 costs 26 more ALMs and loses 2.78% Fmax at this single fit
point. RAM remains one RAMB36 on V6 and four M10Ks/32,768 bits on C5, with
unchanged initialisation bytes and no DSPs. V6 reports zero timing errors;
C5 still misses 50 MHz and has +0.159 ns worst hold slack. These results
demonstrate why LUT counts alone and a single vendor are insufficient gates.
They do not establish a performance ceiling or board I/O timing closure.

## Native T425 store successor adoption

A direct `STL` at the last byte of the current word compares the word-aligned
local address with the prefetched successor. Native builds with the FPU
disabled use this comparison. The broader trial reduced routed clock speed
in accurate T425 and native T805, so those profiles keep the original shared
comparison. Source-bound equivalence and the booted TN27 comparison preserve
the same accepted stores, retirement traces and cycles.

The matched fits compare with `910725f` and use 4 KiB internal RAM,
external ticks, stock arithmetic selectors and observation disabled. Native
T425 enables test operations and disables optional T800 instructions.
Cyclone V uses the 231-pin physical fixture and stock Quartus II 13.0sp1
on 5CGXFC7C7F23C8 at 20 ns. ISE 14.7 targets XC6VLX365T-1FF1156 at 16 ns.
Cyclone V clock pairs give the slow 85 °C and 0 °C corners.

| Matched fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| Native T425 Cyclone V seed 1 | 46.02/46.70 → 47.45/47.70 MHz | 13,625 → 13,647 ALMs |
| Native T425 Cyclone V seed 2 | 44.89/45.84 → 47.08/47.53 MHz | 13,625 → 13,691 ALMs |
| Native T425 Virtex-6 | 62.606 → 62.570 MHz | 23,161 → 23,265 LUTs, 7,693 → 8,230 occupied slices |
| Accurate T425 Cyclone V seed 1 | 43.86/44.61 → 43.86/44.61 MHz | 14,501 → 14,501 ALMs |
| Native T805 Cyclone V seed 1 | 33.24/32.78 → 33.24/32.78 MHz | 22,620 → 22,620 ALMs |

Native T425 improves by 4.88% at the lowest tested Cyclone V clock. Its
Virtex-6 fit still meets 16 ns with 18 ps setup margin and uses 537 more
occupied slices. Dedicated memory and DSP use match each control. The
Cyclone V fits miss the 20 ns constraint. The measured clocks cover the
internal routed paths.


## Scheduler B-register restore-source screening — parked

A third independent probe on main `4c35fc31`, core SHA-256
`5e3ba45addd8e4731ca790017ecf6f601f057262e0eb8090a0098d6ceaa450a7`,
changed only the saved-B restore selection and its final writeback case.
In `StSnpRstN`/save slot 3, procedural known-true `sched_bank_read` selected
new source 17, `completion_core_rdata`; other or unknown ownership retained
source 12, `body_rdata`. Every other source-12 consumer, address, request,
port owner and architectural cycle stayed unchanged.

Source-bound local next-BREG/address/ownership equivalence passed in both
hardware views. Two mutants tested in both views produced four next-BREG
counterexamples: forcing direct bank data on a routed restore and using the
external live response instead of the owned bank word. These are abstract
local-action witnesses, not whole-CPU reachable traces. The check does not
model unchanged other-state/task BREG writes or storage/response history.
Common data cutpoints do not imply distinct bank words at identical addresses.
Finite simulation passed 694 checks, including 436 X/Z vectors.

Smoke passed 372 tests. Three focused methods passed 58 scenarios in 76.887 s:
24 saved-MOVE checkpoints, 32 scheduler safety cases and two real event/link
MOVE2D resumes. The two new baseline methods passed in 59.172 s; the exact-source
safety baseline was revalidated and reused. All 24 baseline/candidate saved-MOVE
checkpoint outputs were byte-identical, including their cycle counts. Timing
modes and an external MOVE source do not establish routed scheduler-bank
restore coverage; that fallback remains within the local proof's stated scope.
Existing assertions, deadlines and skip rules were unchanged.

Using the same independent T425 profile and retained parent as above:

| Metric | Retained parent | Restore probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,628 |
| V6 occupied slices | 7,431 | 8,844 |
| V6 Fmax point | 62.613 MHz | 62.566 MHz |
| V6 margin at 16 ns | 29 ps | 17 ps |
| C5 fitted ALMs | 13,803 | 13,870 |
| C5 worst restricted Fmax | 41.79 MHz | 41.78 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −3.933 ns |

The source was rejected without a production commit. V6 saves 249 LUTs but occupies 19.02% more slices
without a clock improvement. C5 adds 67 ALMs with essentially unchanged speed
at displayed precision. V6 has zero reported timing errors; C5 still misses
50 MHz, with +0.139 ns worst hold slack. RAM/MIF contents, block counts and
zero-DSP use remain unchanged. Existing warning classes remain. V6 control
sets rise from 179 to 180, while sites lost to control restrictions fall from
486 to 466; those aggregates do not establish the packing cause. No full
regression, nineteen-profile synthesis or five-suite TVS qualification was run
for this rejected probe. The single physical points establish neither a
frequency ceiling nor board I/O closure.

## Early private scheduler-bank tap screening — parked

Core SHA-256 `273664c84af651de9b5669159aa755134eb211dd214f4cd162d1a49a6a5fa66d`
was an independent probe on main `0e22b91`. It changed only the private
`completion_bank_addr` selector: retain reset, busy, armed-write, restore-state
and full core-window checks while omitting command permission from the peek.
The real `sched_bank_read`, request, port ownership and body-enable equations
stayed unchanged. Unknown controls, state or addresses used the original
selector under both hardware-exclusion styles. No state or cycle was added.

Two hardware views passed compositional equivalence for the actual 20-word
bank and local memory-sequencer action, with guarded main/FP/Analyse data
obligations. Two mutants in both views produced four counterexamples at
actual captured-response/request outputs. The busy guard matters: a response
can be captured while the FSM is stalled. An independent source review supplied
the consumer-closure argument. Common FP decode, prefetch, save-data and backend
cutpoints and earlier common updates remain outside the extracted action;
this is not whole-CPU induction or an exhaustive four-state proof.

Finite simulation passed 209 checks, including 164 X/Z vectors. Assertions
covered blocked request→busy response→command release, a simultaneous engine
write and pre-edge read, fresh-bank consumption, captured-response forwarding
through a read/write gap, prefetch and pending-work reset/START cancellation.
All 16 engine byte enables passed an independent same-word priority oracle.

Smoke passed 372 tests. Four unchanged methods passed 53 scenarios in 83.782 s:
24 saved-MOVE checkpoints, 20 interrupted-timer/reset/Analyse cases, eight
delayed reset/perform commands and one FPU-enabled timer-preemption program.
All 24 saved-MOVE checkpoint outputs were byte-identical to the revalidated
baseline, including cycle counts. The command tests do not directly assert
the exact blocked-restore overlap; the compositional temporal check supplies
that bounded evidence.

The same T425 profile and retained FPU0 hardware-equivalent references used
for the preceding screens give these independent physical points:

| Metric | Retained parent | Private bank-tap probe |
| --- | ---: | ---: |
| V6 mapped LUTs | 24,877 | 24,384 |
| V6 occupied slices | 7,431 | 8,458 |
| V6 Fmax point | 62.613 MHz | 62.520 MHz |
| V6 margin at 16 ns | 29 ps | 5 ps |
| C5 fitted ALMs | 13,803 | 13,797 |
| C5 worst restricted Fmax | 41.79 MHz | 39.36 MHz |
| C5 worst setup slack at 20 ns | −3.931 ns | −5.404 ns |

The probe was rejected without a production commit. V6 saves 493 LUTs but occupies 13.82% more slices
without a clock gain. C5 saves six ALMs while losing 5.81% Fmax at this fit
point. RAM/MIF contents remain unchanged: one RAMB36 or four M10Ks/32,768 bits,
with zero DSPs. V6 reports zero timing errors; C5 still misses 50 MHz, with
+0.152 ns worst hold slack. Existing warning classes remain. No full
regression, nineteen-profile synthesis or five-suite TVS qualification was
run for this rejected source. The FPU-enabled test is a correctness witness;
these physical figures cover the FPU-disabled T425 profile.

## ISE physical register-duplication comparison — measured

MAP can duplicate registers during timing-driven placement; global
optimisation disables this separate option (Xilinx, 2013,
[UG628 v14.7, pp. 89 and 94–97](https://docs.amd.com/api/khub/documents/OxIb6JgZldFkcqM0jPOm9A/content)).
The option description does not state an omitted CLI duplication default. Use an
explicit off/on comparison to isolate the setting instead of assigning an
assumed off value to the historical implicit profile.

Both roles reuse the same accepted FPU0 NGC and 41 archived sources, with
fresh NGDBuild and unchanged V6 part, 16 ns constraint, MAP cost 3/high effort
and PAR high effort/two workers. Only `-register_duplication off` versus `on`
differs. No fresh XST, HDL change, retiming, global optimisation or inherited
NGD/NCD/PCF is involved. The archived numerical units differ from current main
only in the two units proven absent in this FPU0 hierarchy. C5 sources and
options stay unchanged; no new Altera or enabled-FPU result follows.

The explicit-off run reproduced the retained implicit profile's map and timing
figures. This is a fresh control point; it does not prove a universal default
for omitted options. Both four-stage runs and their containers exited zero.

| Metric | Explicit off | Explicit on |
| --- | ---: | ---: |
| Mapped LUTs | 24,877 | 25,116 |
| Occupied slices | 7,431 | 7,469 |
| Flip-flops | 5,570 | 5,583 |
| Slice register sites | 5,721 | 5,734 |
| Unique control sets | 179 | 183 |
| Routed minimum period | 15.971 ns | 15.929 ns |
| Fmax point | 62.613 MHz | 62.779 MHz |
| Margin at 16 ns | 29 ps | 71 ps |

The on-run PSR reports 13 registers and 239 LUTs added by replication, with
252 distinct fanout-optimisation detail rows. Global optimisation, retiming,
equivalent-register removal, logic optimisation and clock gating are off;
timing-driven placement and register duplication are on. The added register
names cover `ibyte[0]`/`ibyte[1]`; the LUT families include mux, shift/opcode,
bank-index, prefetch and request controls. These optimised names are report
identities, not proof of an executable instruction or exact source assignment.

The observed 42 ps period reduction is +0.264% Fmax, costing 0.96% more LUTs,
13 additional flip-flops and 0.51% more occupied slices. Retain the profile as
an optional experiment; this single point does not justify changing the
established settings. Both reports have zero setup/hold/switching errors,
one RAMB36 and zero DSPs. The option changed the netlist as intended, but a
small gain at a fixed timing-driven constraint does not establish placement
repeatability, tighter-clock closure or a performance ceiling. External I/O
remains unbudgeted.

No production source or tool default changed. The unchanged-source compiled
netlist comparison required no new full regression or TVS run; it establishes
an implementation-profile result, with no new enabled-FPU or Altera measurement.

## Final MAP LUT-combining screen and campaign stopping point

The final isolated physical screen adds only MAP `-lc auto` to the accepted
compiled design, retaining explicit register duplication off. The completed
explicit-off control above is reused; the candidate has fresh NGDBuild, MAP,
PAR and TRCE with the same NGC, archived sources, part, 16 ns, cost 3 and effort.
There is no fresh XST or RTL change. MAP documents `-lc off` as its default,
with `auto` balancing compression and performance (Xilinx, 2013,
[UG628 v14.7, pp. 90–91](https://docs.amd.com/api/khub/documents/OxIb6JgZldFkcqM0jPOm9A/content)).
The control already contains 3,316 dual-output LUTs.

| Metric | Control | MAP combining auto |
| --- | ---: | ---: |
| Mapped LUTs | 24,877 | 24,652 |
| Logic LUTs | 24,783 | 24,584 |
| LUTs using both O5 and O6 | 3,316 | 3,515 |
| Occupied slices | 7,431 | 7,438 |
| Flip-flops | 5,570 | 5,570 |
| Slice register sites | 5,721 | 5,820 |
| Unique control sets | 179 | 179 |
| Routed minimum period | 15.971 ns | 15.949 ns |
| Fmax point | 62.613 MHz | 62.700 MHz |
| Margin at 16 ns | 29 ps | 51 ps |

All four stages and the actual container exited zero, without an out-of-memory
termination. Both reports have zero setup, hold and switching errors, one
RAMB36 and zero DSPs; existing warning classes remain unchanged. The candidate
saves 225 mapped LUTs (0.90%) but uses seven more slices (+0.094%). The extra
99 register sites are AND/OR logic, not flip-flops. The 199 additional
dual-output LUTs correspond to the reported logic-LUT reduction; the remaining
26 saved LUTs are route-throughs. No PSR was produced, so these counts do not
identify individual transformed source expressions.

The 22 ps period improvement is +0.138% Fmax at this single fixed-constraint
point. Its worst reported path now runs from a core-bank flip-flop to an
A-register flip-flop, with seventeen logic levels. These optimised aliases do
not prove an executable instruction or exact source assignment. Retain the
established settings; the small result does not establish repeatability or
justify combining options. C5 sources and options remain unchanged; no new C5
or enabled-FPU measurement follows. The unchanged compiled-design experiment
requires no new full regression or TVS qualification.

After reviewing the completed final result, the requested independent Astra
review agrees with ending the incremental campaign. The four recent RTL
screens saved roughly 1–2.5% of V6 LUTs but occupied roughly 6–19% more slices,
with mixed or adverse C5 clock results. Physical register duplication changes
the critical path for only 42 ps at extra area. Together these results make
further nearby selector rewrites a poor expected return on qualification
effort. Retain the established production defaults; the rejected probes were not adopted. Repository
close-out subsequently closed PRs [#23](https://github.com/philpem/veriputer/pull/23),
[#28](https://github.com/philpem/veriputer/pull/28) and
[#34](https://github.com/philpem/veriputer/pull/34) without merging, retaining
their source-specific outcomes. No further optimisation is queued;
the next code-review, cleanup and documentation pass starts with a plan for
review before implementation.

This is a practical stopping point for the measured profile, rather than an
absolute frequency ceiling. Timing-driven fits target 16 ns; clustering near
that constraint does not show the tightest achievable period. The control's
worst path has 25 logic levels and 78.5% routing delay, and duplication moves
the worst path into a different cone. The reports do not identify a single
remaining local rewrite with a demonstrated substantial gain. No further
fit, constraint/seed sweep or RTL probe is scheduled.

Microcoding, added pipeline boundaries or a revised cycle schedule would be
separate architectural work with new compatibility obligations. Vivado and
board integration remain separate work; external I/O is still unbudgeted.
The retained C5 result still misses 50 MHz. These FPU-disabled measurements
establish no enabled-FPU physical result.

## Current portable selector probe — held, not adopted

The held selector assessment compares a source proposal with qualified PR32. Both physical
profiles disable the FPU, so these results evaluate the default T425 hardware
and do not measure the enabled-FPU proposal. The current source inverse and
leaf checks passed, and eight focused retry tests passed. No full current
selector regression or TVS acceptance is claimed.

| Matched single fit | PR32 parent | Selector proposal |
| --- | ---: | ---: |
| Virtex-6 MAP LUTs | 24,877 | 25,464 |
| Virtex-6 flip-flops | 5,570 | 5,564 |
| Virtex-6 routed minimum period | 15.971 ns | 15.957 ns |
| Virtex-6 reported Fmax | 62.613 MHz | 62.668 MHz |
| Cyclone V fitted ALMs | 13,803 | 13,651 |
| Cyclone V registers | 5,562 | 5,562 |
| Cyclone V worst restricted Fmax | 41.79 MHz | 39.63 MHz |

Virtex-6 uses the same XC6VLX365T-1FF1156, 16 ns constraint and MAP cost 3.
It adds 587 LUTs for a 0.088% clock point difference; setup/hold/switching
errors remain zero with only 43 ps margin. Cyclone V uses the same
5CGXFC7C7F23C8, 20 ns constraint and seed 1. It saves 152 ALMs while reported
restricted Fmax falls 5.17%; setup worsens to −5.233 ns and still misses
50 MHz. Memory stays one RAMB36 on V6 and four M10Ks/32,768 bits on C5;
both use zero DSPs. These are single-fit trade-offs, not robust maximum clocks
or board closure. Warning changes are not curated in this negative record.
PR23 was not adopted; its original measurements remain historical.

## Architecture review improvements, 30 October 2026

Issues [54](https://github.com/philpem/veriputer/issues/54),
[55](https://github.com/philpem/veriputer/issues/55) and
[56](https://github.com/philpem/veriputer/issues/56) track direct internal byte
loads, shared serial shifts and multiplier partial-state reset. This is a new
bounded comparison against merged main `0deb7cd`, following the earlier closed
FPGA campaign. The candidate retains public defaults and interfaces.

### Datapath selection

Standalone synthesis compares separate word/long units, a shared bidirectional
unit and a direction-normalised unit. Normalisation reverses bits around a
single-direction shifter. Serial implementations retain the full unsigned word
count and the long instruction's word skip. The barrel screen uses combinational
results and the same width/count guards.

| Standalone architecture | ISE LUTs | ISE flip-flops | Quartus ALUTs | Quartus registers |
| --- | ---: | ---: | ---: | ---: |
| Separate serial units | 363 | 140 | 235 | 139 |
| Shared bidirectional serial | 371 | 99 | 222 | 99 |
| Shared normalised serial | 404 | 99 | 308 | 99 |
| Separate barrels | 527 | 0 | 522 | 0 |
| Shared bidirectional barrel | 517 | 0 | 538 | 0 |
| Shared normalised barrel | 384 | 0 | 377 | 0 |

These counts include each wrapper's operand/output selection; the serial
wrappers retain an output-width mode bit. ISE duplicates one baseline register.
The shared bidirectional serial architecture saves registers with modest logic
cost on ISE and lower logic use on Quartus. It is the integrated candidate.
Normalisation increases serial logic. Its barrel result is promising, but has
no integrated physical qualification in this October screen. See the
[December barrel trial](#shared-direction-normalised-barrel-shifter) for the
matched core comparison.
The [issue's screen record](https://github.com/philpem/veriputer/issues/55#issuecomment-6517273203)
preserves the prototype sources and synthesis recipes.

The standalone stock multiplier retains 473 LUTs and 235 registers on ISE.
Leaving its 160 private partial-state bits unreset reduces Quartus combinational
ALUTs from 317 to 249. Control and the visible held result still reset. These
are synthesis-only leaf counts, separate from fitted whole-core results.

### Matched accurate-timing profile

Both snapshots use `tb/ebaz_t425.v`, renamed `t425_hw`, with T800 and FPU
disabled, accurate instruction timing enabled, 4 KB RAM, one parallel C012 host,
observation disabled and all algorithm selectors zero. The wrapper retains
50 MHz tick-divider configuration, `SELF_TICK=0`, `SYNC_TICK=0` and test operations
enabled. External memory is absent. The new byte-load fast path is compiled out
in this profile, so the pair screens shared shifts and multiplier reset together.

ISE 14.7 uses XC6VLX365T-1FF1156, speed optimisation level 1, I/O buffers,
16 ns, MAP high effort/cost 3 and PAR high effort. Quartus II 13.0sp1 uses
5CGXFC7C7F23C8, 20 ns, seed 1, one compilation processor and virtual pins for
every non-clock port. Source, wrapper and settings match within each pair.

| Accurate-timing single fit | Main baseline | Candidate |
| --- | ---: | ---: |
| Virtex-6 MAP LUTs | 23,856 | 23,855 |
| Virtex-6 flip-flops | 5,562 | 5,513 |
| Virtex-6 slice register sites | 5,714 | 5,665 |
| Virtex-6 occupied slices | 8,322 | 6,670 |
| Virtex-6 control sets | 178 | 176 |
| Virtex-6 routed minimum period | 15.989 ns | 15.989 ns |
| Cyclone V fitted ALMs | 14,033 | 13,824 |
| Cyclone V registers | 5,562 | 5,521 |
| Cyclone V restricted Fmax, slow 85°C | 41.28 MHz | 42.75 MHz |
| Cyclone V restricted Fmax, slow 0°C | 41.67 MHz | 42.85 MHz |
| Cyclone V worst setup slack | −4.223 ns | −3.391 ns |

V6 meets 16 ns with zero setup, hold and switching errors. Its register-site
totals include 152 AND/OR sites in both builds; the flip-flop row excludes them.
C5 saves 209 ALMs (1.49%) and reports a 3.56% higher worst-corner clock point,
but still misses 50 MHz. Memory remains one RAMB36 on V6 and four M10Ks/32,768
bits on C5; DSP use is zero. Warning-class counts are unchanged, including
C5's unassigned-clock-pin and unmet-timing critical warnings. External I/O timing
is unbudgeted. These are single-fit results, without a repeatability, maximum
frequency, enabled-FPU or board-closure claim.

The ISE image digest is
`sha256:c2826dcae2a61f23d5f379f9a0640f8e42f9d295855972026a87dd164f6902c3`;
the Quartus image digest is
`sha256:7ecda9fbb86ea6fbdfa77c3d785be181a722830a03b0d9c4900f390bc69a14b6`.

### Byte-load throughput

The non-accurate profile admits eligible internal-RAM LB reads to the decode
data port and sequential prefetch adoption. The lane/alignment regression checks
`ldlp 0; adc lane; lb` for all four byte lanes: four triplets take 16 clocks.
The accurate profile retains its routed path and measured 23-clock group rate.
These are fixture-specific model rates. Reserved link-bank byte reads retain
their original path and pass independently specified value checks.

The review's repeated `ldlp 0; lb` baseline took five clocks per pair. A fresh
candidate measurement takes three in non-accurate mode and retains five with
accurate timing: a 40% cycle reduction for this byte loop.

### Matched non-accurate profile

A second pair uses the same sources, parts, wrappers and implementation settings,
with `ACCURATE_INSTRUCTION_TIMING=0` in both snapshots. It includes the new LB
path as well as the shared shifter and multiplier reset changes. This profile
uses stock arithmetic algorithms; it is distinct from the all-fast TVS profile.

| Non-accurate single fit | Main baseline | Candidate |
| --- | ---: | ---: |
| Virtex-6 MAP LUTs | 21,275 | 21,279 |
| Virtex-6 flip-flops | 5,348 | 5,298 |
| Virtex-6 slice register sites | 5,499 | 5,450 |
| Virtex-6 occupied slices | 6,695 | 7,516 |
| Virtex-6 control sets | 175 | 174 |
| Virtex-6 routed minimum period | 15.965 ns | 15.983 ns |
| Cyclone V fitted ALMs | 12,952 | 12,977 |
| Cyclone V registers | 5,411 | 5,380 |
| Cyclone V restricted Fmax, slow 85°C | 42.45 MHz | 43.21 MHz |
| Cyclone V restricted Fmax, slow 0°C | 42.72 MHz | 43.32 MHz |
| Cyclone V worst setup slack | −3.558 ns | −3.142 ns |

Both V6 builds meet 16 ns with zero setup, hold and switching errors. The
candidate uses four more LUTs and 50 fewer flip-flops, but occupied slices
increase by 821 (12.26%). Register-site totals include 151 baseline and 152
candidate AND/OR sites. C5 uses 25 more ALMs (0.19%) and 31 fewer registers,
with a 1.79% higher reported worst-corner clock point; it still misses 50 MHz.
Memory and DSP use remain unchanged. There are no new warning classes; ISE
has two fewer constant-register trimming warnings and C5 warning counts match.

The non-accurate candidate trades higher V6 occupied-slice use in this fit for
the measured byte-loop cycle reduction. Its small LUT/ALM changes and reduced
register counts support the bounded implementation, without establishing a
universal area reduction. The accurate-profile packing gain does not transfer
to this profile. Neither pair establishes repeatability, maximum frequency or
board timing closure.

Functional qualification passed 378 smoke tests, 1,031 regression tests with
zero skips and all nineteen generic synthesis profiles. Complete TVS1 runs
passed 54 stock T425A cases, 54 fast T425A cases and 481 enabled-FPU T805G
cases. Both ordered TVS2 sessions passed all 690 snapshots. Independent checks
verified executable and parameter identities, complete input consumption,
unmasked byte-exact outputs and unchanged hashes for 546 functional inputs and
3,929 corpus files. The candidate RTL hashes and exact vendor recipes are
preserved in the [combined physical record](https://github.com/philpem/veriputer/issues/55#issuecomment-6517960580).
These functional results include FPU-enabled execution; both physical profiles
above disable the FPU.

## December 2026 optimisation triage

Three localised recommendations were implemented and measured against
`9240dc9`; a fourth was rejected during source analysis. All physical screens
use 4 KiB of internal RAM, observation disabled, the stock arithmetic
selectors, `SELF_TICK=0` and `SYNC_TICK=0`. Virtex-6 uses
XC6VLX365T-1FF1156, a 16 ns constraint, MAP high effort/cost 3 and PAR high
effort. Cyclone V uses 5CGXFC7C7F23C8, a 20 ns constraint, seed 1 and virtual
pins for every non-clock port. The figures are matched single fits rather than
repeatability, maximum-frequency or board-closure claims.

The enabled-FPU profile has test operations disabled, T800 instructions and
the T805 FPU enabled, `FPU_USE_DSP=1` and native instruction timing. Both FPU
candidates preserve arithmetic state sequencing and instruction-cycle counts.

| Enabled-FPU single fit | Main baseline | Remainder operand isolation | Width pruning |
| --- | ---: | ---: | ---: |
| Virtex-6 MAP LUTs | 36,017 | 36,197 | 35,644 |
| Virtex-6 registers | 8,985 | 8,985 | 8,919 |
| Virtex-6 occupied slices | 10,785 | 11,055 | 10,295 |
| Virtex-6 minimum period | 20.722 ns | 19.704 ns | 19.679 ns |
| Virtex-6 reported Fmax | 48.258 MHz | 50.751 MHz | 50.816 MHz |
| Cyclone V fitted ALMs | 24,002 | 24,036 | 23,738 |
| Cyclone V registers | 8,979 | 8,974 | 8,764 |
| Cyclone V Fmax, slow 85 °C | 30.70 MHz | 29.65 MHz | 28.91 MHz |
| Cyclone V Fmax, slow 0 °C | 29.78 MHz | 29.29 MHz | 28.83 MHz |

Direct remainder operands remove a long core-register-to-quotient dependency
and improve the Virtex-6 fit, but add area and reduce Cyclone V Fmax. Narrowing
the division and square-root recurrence storage saves area on both devices and
also improves Virtex-6 Fmax, but reduces Cyclone V Fmax by 5.83% at 85 °C and
3.19% at 0 °C. Neither candidate is adopted: the first is a mixed target
trade-off, while the second fails the requirement that an area optimisation
must not reduce clock performance.

Gating MOVE2D save/resume state when T800 opcode decoding is disabled was not
implemented. A saved in-flight MOVE2D operation is allowed to resume through
the scheduler restore path independently of whether new T800 opcodes can be
decoded. Removing that state would change the saved-frame contract rather than
eliminate unreachable logic.

The accepted high-performance MOVE candidate uses test operations enabled,
T800 instructions and the FPU disabled, and native instruction timing. It
removes only the six artificial setup/completion padding clocks. Accurate mode
retains the T425 `2*w+8` timing contract; native mode takes `2*w+2`, where
`w=ceil(bytes/4)`. The transfer, interruption, resume, write masking and commit
machinery remain shared.

| Native-T425 single fit | Main baseline | Fast MOVE |
| --- | ---: | ---: |
| Virtex-6 MAP LUTs | 22,774 | 22,740 |
| Virtex-6 registers | 5,642 | 5,655 |
| Virtex-6 occupied slices | 7,777 | 7,949 |
| Virtex-6 minimum period | 16.247 ns | 16.193 ns |
| Virtex-6 reported Fmax | 61.550 MHz | 61.755 MHz |
| Cyclone V fitted ALMs | 13,708 | 13,533 |
| Cyclone V registers | 5,570 | 5,581 |
| Cyclone V Fmax, slow 85 °C | 41.94 MHz | 42.50 MHz |
| Cyclone V Fmax, slow 0 °C | 42.43 MHz | 42.63 MHz |

Fast MOVE therefore preserves or improves routed clock performance on both
targets while reducing aligned native latency. A one-word copy changes from 10
to 4 clocks, 8 bytes from 12 to 6, 16 bytes from 16 to 10 and 30 bytes from 24
to 18. These counts cover accepted final opcode through commit and exclude
prefix and fetch-refill time. Unaligned, reserved-page, external-memory and
virtual-timer transfers retain the byte path.

The ISE image digest for these screens is
`sha256:9860dac5d140ffc9f05d13e7747a961efd83a4ad21006e51f872fea2b717c430`;
the Quartus all-device image digest is
`sha256:35f5fa06a48b7043820b04fa8750a6b46dab811b3f1c960b007e354c55f63580`.
The measured fast-MOVE RTL is `f75a6fb`; the FPU probes are `aa06ddf` and
`a15040a` respectively. Test-only commits do not alter those measured RTL
sources.

## Shared direction-normalised barrel shifter

The core's opt-in `SHIFTER_BARREL` setting uses one 64-bit barrel for SHL,
SHR, LSHL and LSHR. Right shifts reverse the input and the output around
the left shifter. The serial implementation remains the default. The
barrel instructions still commit on the decode edge in both timing modes.

The matched comparison uses baseline `d52a303` and candidate core SHA-256
`be320dc11f2f121883e61c8aea08ca49080fcfb1728644556ab34c2f1b8d22f2`.
The profile uses 4 KiB of internal RAM, external ticks, accurate
instruction timing, barrel shifts and stock selectors for the other
arithmetic units. Test operations were enabled. T800 instructions, the
FPU and observation ports were disabled.

| Target and timing corner | Clock point, baseline → shared | Fitted logic, baseline → shared |
| --- | ---: | --- |
| Virtex-6 | 62.578 → 62.559 MHz | 25,832 → 25,485 LUTs and 9,146 → 8,639 slices |
| Cyclone V slow 85 °C | 40.48 → 42.38 MHz | 14,606 → 14,476 ALMs |
| Cyclone V slow 0 °C | 41.27 → 43.07 MHz | Same fit as slow 85 °C |

Virtex-6 used ISE 14.7, XC6VLX365T-1FF1156, a 16 ns clock constraint, high
MAP effort with cost table 3, and high PAR effort. Both sides passed setup,
hold and switching checks. Cyclone V used Quartus II 13.0 SP1, 5CGXFC7C7F23C8,
a 20 ns constraint, seed 1, and virtual pins for non-clock ports. Both
Cyclone V fits missed the setup constraint and had positive hold slack
at every corner. These paired fits measure internal clock and area for the
selected profile and placement settings. The earlier trial from `9240dc9`
reported the same clock points and Cyclone V ALM counts, and a Virtex-6
LUT reduction from 25,810 to 25,470.

## Accurate-timing prefetch routing

The timing decode classifies the secondary instructions that leave decode
to consume padding clocks. Prefetch issue and adoption use this class
instead of comparing the computed cycle count. The two expressions
agreed in binary proofs and 8,781,824 directed four-state cases across
128 combinations of the relevant parameters. The comparison checks the
secondary routing predicate and the exact seven-bit timing target.

The following fits compare merged baseline `a9add116` with candidate core
SHA-256 `07292bf680d055deec931c8243e2f07992a3e4328e57547e3e730b3248c454b5`.
Both profiles enable accurate timing with 4 KiB internal RAM, external
ticks, stock arithmetic selectors and observation disabled. The T425
profile disables T800 instructions and the FPU and enables test operations.
The T805 profile enables T800 instructions and the FPU in DSP tile mode
and disables test operations. ISE 14.7 uses XC6VLX365T-1FF1156 with MAP
high effort/cost table 3 and PAR high effort. Quartus II 13.0sp1 uses
5CGXFC7C7F23C8 with a 20 ns constraint and virtual pins for non-clock ports.

| Profile and fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| T425 Virtex-6, 16 ns | 62.543 → 62.520 MHz | 25,494 → 25,334 LUTs and 8,919 → 8,778 slices |
| T425 Cyclone V seed 1, slow 85/0 °C | 42.23/42.46 → 41.71/42.24 MHz | 14,523 → 14,580 ALMs |
| T425 Cyclone V seed 2, slow 85/0 °C | 40.91/41.40 → 41.86/42.11 MHz | 14,518 → 14,528 ALMs |
| T425 Cyclone V seed 3, slow 85/0 °C | 40.85/41.32 → 41.50/42.04 MHz | 14,469 → 14,556 ALMs |
| T805 Virtex-6, 16 ns | 53.014 → 54.645 MHz | 38,376 → 38,549 LUTs and 11,325 → 11,977 slices |
| T805 Virtex-6, 20 ns | 50.043 → 50.358 MHz | 38,328 → 38,560 LUTs and 11,606 → 11,816 slices |
| T805 Cyclone V seed 1, slow 85/0 °C | 31.24/30.88 → 32.28/32.31 MHz | 24,564 → 24,561 ALMs |

Both T425 Virtex-6 fits meet 16 ns. Both T805 Virtex-6 fits meet the
20 ns target and miss the 16 ns target in the corresponding runs. All
Cyclone V fits miss 20 ns. The T425 Cyclone V clock effect varies between
the fixed seeds. On accurate T805 the small logic change raises the
reported clock on both devices, with a higher slice count on Virtex-6.

## Native CALL target prefetch

Accepted decode checks whether the target is in internal RAM and can be
read during the final frame write. The final write issues the target read
on the second RAM port when the memory interlocks allow it. An alias with
the return slot uses the demand fetch after the write. The focused test
measures five clocks through commit in both modes. Successor occupancy is
six clocks with the native prefetch and seven with the accurate demand
refill. The latter matches the basic timing in the T425 and T805 data
sheets ([SGS-Thomson Microelectronics, 1996a, table 11.9](../reference.md#sgs-thomson-t425),
[1996b, table 12.9](../reference.md#sgs-thomson-t805)).

The matched native T425 profile uses baseline `a9add116` and candidate
core SHA-256 `9709e7b2367f62a44530b0a735cc047a6abf7287ba9f4fafee3a33ff751ce531`.
Both use 4 KiB internal RAM, external ticks, test operations enabled,
stock arithmetic selectors, and T800 instructions, the FPU and
observation disabled. Virtex-6 uses XC6VLX365T-1FF1156 and a 16 ns
constraint with ISE 14.7 high MAP effort, cost table 3 and high PAR effort.
Cyclone V uses 5CGXFC7C7F23C8, a 20 ns constraint and Quartus II 13.0sp1.

| Fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| Virtex-6 | 61.755 → 62.555 MHz | 22,740 → 23,299 LUTs and 7,949 → 8,031 occupied slices |
| Cyclone V seed 1, slow 85/0 °C | 42.50/42.63 → 42.74/42.92 MHz | 13,533 → 13,515 ALMs |
| Cyclone V seed 2, slow 85/0 °C | 42.41/42.76 → 44.49/44.89 MHz | 13,587 → 13,551 ALMs |

The Virtex-6 candidate meets the 16 ns setup target. The Cyclone V fits
miss the 20 ns setup target. These fits measure internal clock timing.

The checked TN27 Dhrystone workload took 2,095,411 body clocks on the
baseline and 2,073,403 with target prefetch. Architectural retirement and
output matched. This measures 1.06% more throughput at an equal clock. Using
the matched routed clocks estimates gains of 2.37% on Virtex-6,
1.63%/1.75% at the Cyclone V seed 1 slow corners, and 6.02%/6.10% at
seed 2. The range-checks-off and all-checks-off images also take fewer
cycles with matching output.

## T805 divider, converter and pack timing

Sharing the quotient decision and remainder subtraction shortens the
restoring divider. The converter's dedicated integer-load input removes
integer-load decode from floating-point source selection. For a right
normalisation shift, the packer uses the position of the lowest set bit
to detect discarded bits. All 202 focused floating-point timing records
match baseline `75839ec`, including result, operation cycles, dependency
wait and retirement cycles.

The intermediate source tree `8d346c8` was measured before the recurrence
storage change. The matched accurate T805 fits use 4 KiB internal RAM,
external ticks, stock arithmetic selectors and four DSP blocks. Test
operations and observation are disabled. Both designs use ISE 14.7 on
XC6VLX365T-1FF1156 and Quartus II 13.0sp1 on 5CGXFC7C7F23C8 with a 20 ns clock constraint.
Cyclone V clock pairs show the slow 85 °C and 0 °C corners in that order.

| Fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| Virtex-6 | 50.020 → 50.060 MHz | 37,869 → 38,631 LUTs and 11,400 → 11,909 occupied slices |
| Cyclone V seed 1 | 32.64/32.74 → 33.35/32.65 MHz | 24,527 → 23,941 ALMs |
| Cyclone V seed 2 | 30.02/30.25 → 33.09/32.48 MHz | 24,555 → 23,977 ALMs |

The Virtex-6 fit closes 20 ns with a higher slice count. The Cyclone V
fits use fewer ALMs and improve the lowest frequency across the measured
seeds and slow corners. Seed 1 at 0 °C loses 0.09 MHz.

## T805 recurrence storage widths

The final tree `321fdd0` combines divider borrow sharing, direct converter
source selection, pack sticky detection and narrower recurrence storage.
The matched profiles use the configuration and device recipes above. Native
timing uses `ACCURATE_INSTRUCTION_TIMING=0`. Accurate timing uses
`ACCURATE_INSTRUCTION_TIMING=1`. The baseline for these results is `75839ec`.

| Profile and fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| Native Cyclone V seed 1 | 32.61/32.26 → 34.06/33.91 MHz | 23,391 → 22,798 ALMs |
| Native Cyclone V seed 2 | 32.86/32.29 → 33.91/33.31 MHz | 23,436 → 22,748 ALMs |
| Native Cyclone V seed 3 | 32.72/32.21 → 33.10/33.02 MHz | 23,393 → 22,791 ALMs |
| Native Virtex-6 | 50.050 → 50.043 MHz | 35,571 → 35,315 LUTs and 11,629 → 11,248 occupied slices |
| Accurate Cyclone V seed 1 | 32.64/32.74 → 33.40/33.00 MHz | 24,527 → 23,684 ALMs |
| Accurate Cyclone V seed 2 | 30.02/30.25 → 33.22/32.45 MHz | 24,555 → 23,707 ALMs |
| Accurate Virtex-6 | 50.020 → 50.143 MHz | 37,869 → 38,282 LUTs and 11,400 → 11,498 occupied slices |

The lowest measured Cyclone V clock rose from 32.21 to 33.02 MHz in
native mode and from 30.02 to 32.45 MHz in accurate mode. Both Virtex-6
profiles meet 20 ns. The fit uses fewer slice registers in both modes
and fewer occupied slices in native mode.

## T805 remainder completion and leading-bit selection

The three changes improve the remainder quotient capture, arithmetic Pack
feedback and converter Stage 2. The primary arithmetic and converter helpers
select the leading bit in groups of four. The remainder fallback uses a
dedicated quotient completion edge and preserves the published result cycles.
The accurate CPU comparison against `910725f` matched 192 program traces
with 8,226 retirement events and all 202 timing records across DSP and
logic-tile builds. The arithmetic engine comparison also matched busy,
done, result, overflow and quotient cycle by cycle across 557 jobs in each
of four DSP and synthesis configurations.

The matched fits use `910725f`, 4 KiB internal RAM, external ticks, stock
arithmetic selectors, observation disabled and four DSP blocks. Stock
Quartus II 13.0sp1 uses the 231-pin physical fixture on 5CGXFC7C7F23C8.
ISE 14.7 targets XC6VLX365T-1FF1156. Both recipes constrain the internal
clock to 20 ns. Cyclone V clock pairs give the slow 85 °C and 0 °C corners.

| Profile and fit | Fmax baseline → candidate | Fitted logic baseline → candidate |
| --- | ---: | --- |
| Native Cyclone V seed 1 | 33.24/32.78 → 34.90/35.68 MHz | 22,620 → 22,635 ALMs |
| Native Cyclone V seed 2 | 33.58/32.82 → 36.90/37.50 MHz | 22,624 → 22,551 ALMs |
| Native Virtex-6 | 50.254 → 50.130 MHz | 35,073 → 35,907 LUTs and 11,140 → 11,103 occupied slices |
| Accurate Cyclone V seed 1 | 33.70/33.21 → 36.41/36.93 MHz | 23,635 → 23,430 ALMs |
| Accurate Cyclone V seed 2 | 33.06/33.19 → 36.26/37.12 MHz | 23,637 → 23,487 ALMs |
| Accurate Virtex-6 | 50.038 → 50.073 MHz | 37,920 → 38,249 LUTs and 11,729 → 12,006 occupied slices |

The lowest measured Cyclone V Fmax rises by 9.68% in accurate mode and 6.47% in native mode.
Both Virtex-6 profiles pass setup, hold and switching checks. The Cyclone
V fits miss the 20 ns setup constraint. These are internal clock
measurements. The new limiting paths include instruction fetch and core FP
quotient capture.
