# Historical FPGA measurements

These are historical, source-specific measurements. They do not qualify the
current checkout or a different configuration. Local experiment archives were
retired; use fresh source snapshots and tool runs for new measurements.

## Compact FPGA write-selection measurements

The synthesizable benchmark `tb/ebaz_t425.v` contains one T425, a parallel
C012 host, subsystem reset/Analyse/Error controls, 4 KB RAM and no external
memory. Unused physical link ports are tied off. It is a resource benchmark,
not a board pinout or a complete LiteX system.

The [FPGA implementation decision](../decisions.md#fpga-implementation)
summarises how these measurements informed later work. Fixed XC7Z010
XST Area level 2 measurements reduce the compact profile from 34,107 to
26,552 LUTs. It retains 5,337 registers and four RAMB18 blocks; its estimated
minimum period is 23.533 ns versus 21.277 ns. With `INCLUDE_T800_OPS=1` and
`ACCURATE_INSTRUCTION_TIMING=1`, the candidate uses 31,305 LUTs. The compact
profile sets those two parameters to zero. Both profiles disable the dedicated
T805 FPU and observation, and retain the existing algorithm defaults.

The matched Quartus 13 compact-profile map uses 26,034 LEs versus 28,512
for the baseline, retaining 32,768 block-memory bits. This is analysis and
synthesis on EP2C35F484C8, without a new fit or timing run. Quartus reports
six additional 10199 warnings for FP-only source-case arms pruned with the
FPU disabled; enabled-FPU synthesis profiles retain those arms.

These are synthesis estimates. Neither profile fits the XC7Z010's
17,600-LUT budget, and no routed timing or Vivado result is implied. Scoped
SAT/induction checks and corpus tests complement the required full regression;
they do not establish whole-core equivalence across all states and parameters.

To generate an XST project from a checkout, run Python 3 at its root:

```sh
python3 - <<'PY'
from pathlib import Path
import os
from scripts.rtl_sources import sources_for
root = Path.cwd()
work = root / 'obj/compact-xst'
work.mkdir(parents=True, exist_ok=True)
sources = list(dict.fromkeys([
    *sources_for('t425_top'), *sources_for('c012_parallel'),
    root / 'tb/ebaz_t425.v',
]))
(work / 'design.prj').write_text(''.join(
    'verilog work "' + os.path.relpath(path, work) + '"\n'
    for path in sources))
(work / 'design.xst').write_text('''run
-ifn design.prj
-ifmt mixed
-ofn ebaz_t425.ngc
-ofmt NGC
-p xc7z010-clg400-1
-top ebaz_t425
-opt_mode Area
-opt_level 2
-iobuf NO
-vlgincdir {../../rtl/t425}
-generics {CLOCK_HZ=50000000 INCLUDE_T800_OPS=0 ACCURATE_INSTRUCTION_TIMING=0}
''')
PY
```

From `obj/compact-xst` in an ISE 14.7 environment, run
`xst -ifn design.xst -ofn design.syr`. For the broader profile, set both
instruction/timing parameters to one. Use separate work directories for
baseline and candidate, and retain identical top, part, parameters and tool
settings. The `CLOCK_HZ` generic sets the timer divider; it is not a clock
timing constraint. Compare LUTs, registers, RAM primitives, diagnostics and
estimated periods before placement and routing.

### Pointer-selection follow-up

The pointer-selection follow-up covers workspace descriptor, MOVE pointer and
scheduler queue selectors. Against the preceding candidate, the compact result
changes from
26,552 to 23,769 LUTs, with unchanged registers and RAM. Estimated minimum
period changes from 23.533 to 23.880 ns. With the broader instruction/timing
settings, the result is 28,443 LUTs, 5,716 registers and 23.486 ns. The benchmark
and reproduction commands above apply to both revisions. Quartus changes
from 26,034 to 26,081 mapped LEs (+47, about 0.18%), with unchanged registers
and block-memory bits. Keep this vendor trade-off explicit when selecting
the final implementation; the XST saving is not a cross-vendor area claim.

### Execution temporary selection

The temporary-selection follow-up covers 186 sites across 13 whole-word
execution/control/MOVE registers. Against the pointer-selection parent,
compact XST changes from 23,769 to 22,169 LUTs
and the broader instruction/timing setting from 28,443 to 25,481 LUTs.
Estimated periods are 23.811 ns and 23.580 ns, respectively. Register and RAM
counts are unchanged. Matched Quartus compact mapping changes from 26,081 to
25,784 LEs, retaining 5,403 registers and 32,768 block-memory bits. The same
benchmark and reproduction procedure apply; no routed fit is established.

## Same-edge timer deadline lookahead

Timer expiry uses a same-edge lookahead instead of placing a clock increment before the deadline subtraction. For `d = now - deadline`, computed modulo 2^32, the existing inclusive predicate is `!d[31]`. The helper evaluates `(~d[31]) ^ (increment & (&d[30:0]))`, where increment is the original one-bit in-flight tick. Both sign transitions, `0x7fffffff → 0x80000000` and `0xffffffff → 0`, are covered. TIN still queues literal deadline plus one; there is no extra `+1`, cached queue-head decision or interrupt pipeline. No architectural state or instruction cycle is added.

When an argument contains X/Z, simulation uses the original arithmetic and `deadline_reached` expression. Both `SYNTHESIS` and `synthesis translate_off/on` exclude that fallback from hardware. Scoped binary and four-state checks were separate from whole-core regression and external packet replay.

The tracked regressions cover rollover, preservation of the remaining queue-head deadline, high-priority timer/Event interruption and resumption, reset invalidation and exact instruction timing:

```sh
PYTHONPATH=tools python3 -m unittest -v \
    tests.test_timer_rollover tests.test_timer_delete_deadline \
    tests.test_timer_resume tests.test_instruction_timing
```

The physical benchmark uses tracked `tb/ebaz_t425.v`, explicitly overriding `INCLUDE_T800_OPS=0` and retaining `ACCURATE_INSTRUCTION_TIMING=1`, `CLOCK_HZ=50000000`, one parallel C012 host link, B008-style reset/Analyse/Error control, 1,024 RAM words, no external memory, FPU/observation disabled, test instructions enabled and all algorithm selectors zero. `SELF_TICK=0`, `SYNC_TICK=0` and `MEMORY_BACKEND=2`; the wrapper supplies ticks from its `CLOCK_HZ/1 MHz` divider. A fixed 20 ns internal clock and tool-assigned pins are used; there is no external I/O delay budget or board/PCIe qualification.

A single matched ISE 14.7 fit on XC6VLX365T-1FF1156 changes 24,835 → 24,617 LUTs, 5,573 → 5,587 flip-flops and routed minimum period 27.419 → 22.406 ns. A matched Quartus II 13.0sp1 seed-1 fit on 5CGXFC7C7F23C8 changes 13,680 → 13,568 ALMs and worst restricted Fmax across the two slow corners from 25.74 → 28.18 MHz. Memory remains one RAMB36 on Virtex-6 and 33,024 bits/eight M10Ks on Cyclone V. These improvements are measured within each device; LUT and ALM counts are not interchangeable. Both fail the 20 ns / 50 MHz requirement, and no seed variability has been measured. Physical register-count differences do not imply new architectural state.

The first partial full-gate attempt was aborted while compiler processes stalled consuming generated precompiled headers. It is excluded from acceptance. The retry disables PCH consumption only with `MAKEFLAGS='VK_PCH_I_FAST= VK_PCH_I_SLOW='`; generated source still includes its header text. Tool binaries, RTL, proofs, corpus, assertions, test deadlines, skips and coverage are unchanged. No filesystem/kernel root cause is established by this workaround. The fresh retry passed 372 smoke tests, 1,013 full-suite tests without skips, all 19 generic synthesis profiles and all five full TVS suites. TVS1 stock and accelerated T425A each cover 54 cases and 3,179,360 input packets; T805G covers 481 cases and 4,680,928 packets, including 432 numerical FP cases. Each ordered TVS2 T425C/T805G session covers 690 cases. The independent verifier confirmed source and executable identities, effective parameters, complete inventories and consumption, and unmasked byte-exact output. These checks qualify functional behaviour separately from the physical measurements.

## Foreground read completion

Architectural read consumers select data from the registered transfer address and fetch classification. A private asynchronous read-only port observes the existing 20-word core register bank. Scheduler fast restores select their explicit read address. The original CPU/engine ports, byte-write priority, initial zero contents and reset retention remain unchanged. StFetch keeps its original body-data expression, and raw request/prefetch data selection, capture and adoption are unchanged. No architectural register, state or memory cycle is added.

The ownership argument covers sequenced foreground capture and every audited data-consuming state, including indirect writeback selections and FP memory/restore consumers. The binary leaf proves data equality and the read-ownership guard for the fixed 4 KB internal-RAM window, supplemented by complete bank next-state checks and nonvacuous negative controls. Directed checks exercise X/Z data and addresses with known ownership controls. These are bounded checks; they do not prove whole-core induction, arbitrary unknown control equivalence or equality of inactive internal operand values. Fresh full-core regression and external packet replay supplied separate acceptance.

The physical comparison uses the same 41 benchmark source files and matched settings as the merged timer baseline: tracked `tb/ebaz_t425.v`, accurate T425 with T800/FPU/observation off, test operations on, 1,024 RAM words, all algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2, one parallel C012 host and B008-style controls, no external memory, and CLOCK_HZ=50000000. The 20 ns internal-clock constraint uses tool-assigned 2.5 V pins without external I/O delay budgets. Bank draft PR #28 is excluded.

| Target | Timer baseline | Completion candidate |
| --- | --- | --- |
| XC6VLX365T-1FF1156, ISE 14.7 | 24,617 LUTs; 5,587 FF; 22.406 ns routed period | 24,827 LUTs; 5,598 FF; 19.972 ns |
| 5CGXFC7C7F23C8, Quartus 13.0sp1 | 13,568 ALMs; 5,598 registers; 28.18 MHz | 13,582 ALMs; 5,606 registers; 31.62 MHz |

Virtex-6 routed Fmax increases by 12.2% for 210 mapped LUTs and 11 FF; its report records zero setup/hold errors but only 28 ps margin against 20 ns. Cyclone V gains 12.2% in minimum restricted Fmax across the slow 85 °C and 0 °C corners (31.62 and 31.66 MHz) for 14 ALMs and eight registers, and still misses 50 MHz. Memory remains one RAMB36 or eight M10Ks/33,024 bits, with zero DSPs. These are single fits, with no seed-variability estimate, board/PCIe qualification or cross-vendor resource conversion. FPU-enabled physical performance is unmeasured; functional TVS acceptance does not establish that performance.

Fresh source-specific qualification passed 372 smoke tests, 1,013 full tests without skips, all 19 generic synthesis profiles and all five full TVS suites. TVS1 stock and accelerated T425A each cover 54 cases and 3,179,360 input packets; T805G covers 481 cases and 4,680,928 packets, including 432 numerical FP cases. Each ordered TVS2 T425C/T805G session covers 690 cases. The independent verifier confirmed all 518 functional inputs and 3,929 corpus files, actual executables, effective parameters, complete inventories and input consumption, and unmasked byte-exact outputs.

An initial container startup failed before any gate because its bootstrap referenced an obsolete work area. The corrected bootstrap passed an actual mounted-container environment check before the fresh successful run. No source, assertion, deadline, skip or coverage was changed; the startup failure contributes no acceptance. The compiler-only `MAKEFLAGS='VK_PCH_I_FAST= VK_PCH_I_SLOW='` workaround established during timer qualification remains in use.

## Owned link-bank completion view

Building on completion PR #29, the core selects its architectural link-page completion data through a private read-only engine port indexed by the registered transaction address. The original live read and request pins remain unchanged. The eight-word bank retains CPU/boot/DMA priority separately for each byte lane, its original MinInt initialisation, writes during reset, and pre-edge old-data behavior. StFetch, raw request/prefetch consumers and the inherited core-bank tap are unchanged. Held bank draft #28 is excluded.

Binary leaf checks cover owned completion equality and all 256 bank next-state bits; directed checks report 2,009 bank comparisons and 1,600 mux comparisons. The inherited consumer audit remains source-bound. The proof uses the fixed 4 KB window, and mux X/Z checks have known ownership controls. Neither whole-core induction nor arbitrary inactive-value equivalence is claimed. Fresh regression and complete TVS replay, including enabled-FPU functional profiles, passed independently; enabled-FPU physical performance is unmeasured.

The baseline is exact **unmerged PR #29**, commit `f40dab41129e0d217aac0b981c8b72424640121e`, rather than main or the earlier timer-only core. The physical comparison keeps all 41 benchmark sources/settings matched apart from the three hardware changes. Tracked `tb/ebaz_t425.v` supplies the accurate T425/C012/B008 profile with 1,024 RAM words, no external memory, FPU/T800/observation off, test operations on, algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2 and CLOCK_HZ=50000000. Both flows use a 20 ns internal-clock constraint and tool-assigned 2.5 V pins without external I/O delay budgets.

| Target | PR #29 baseline | Link completion candidate |
| --- | --- | --- |
| XC6VLX365T-1FF1156, ISE 14.7 | 24,827 LUTs; 5,598 FF; 19.972 ns | 25,555 LUTs; 5,590 FF; 19.945 ns |
| 5CGXFC7C7F23C8, Quartus 13.0sp1 | 13,582 ALMs; 5,606 registers; 31.62 MHz | 13,946 ALMs; 5,665 registers; 39.49 MHz |

Virtex-6 adds 728 LUTs for only 0.14% routed Fmax gain. Its report has zero setup/hold errors with 55 ps margin against 20 ns; one fit does not establish robust closure. Cyclone V gains 24.9% in minimum restricted Fmax for 364 ALMs and 59 registers, but still misses 50 MHz. Its user RAM remains four M10Ks; the new read duplicates four tiny link banks, increasing link M10Ks from four to eight and total reported block-memory bits from 33,024 to 33,280. Architectural memory capacity is unchanged. Virtex-6 stays at one RAMB36; both use zero DSPs.

These 20 ns-constrained fits do not establish the fastest achievable clock under tighter constraints. These are single fits with no seed-variability estimate, board/PCIe qualification, LUT/ALM conversion or assumed combination gain with the separate M2D experiment. Review should weigh the Cyclone V clock improvement against memory use and the weak Virtex-6 trade-off. No implementation-policy change follows automatically from these measurements.

Fresh qualification passed 372 smoke tests, 1,013 full tests without skips and all 19 generic synthesis profiles. TVS1 stock and accelerated T425A each passed 54 cases and 3,179,360 input packets. T805G passed all 481 cases and 4,680,928 packets, including all 432 FP cases. Ordered TVS2 T425C and FPU-enabled T805G each passed all 690 snapshots. The independent verifier checked all 518 functional inputs and 3,929 corpus files, actual executable/configuration identities, full inventories and consumption, and unmasked byte-exact outputs. No earlier PR outcome contributes acceptance for this source. The established compiler-only PCH-consumption override remains in use.

The Quartus map reports add four instances of warning 276020: pass-through logic preserves read-during-write behaviour for the four new tiny link-memory replicas. The warning count rises from four to eight. The fitter RAM inventory independently identifies the same four additional 8 × 8 instances. Removing that logic or allowing unspecified read-during-write behaviour is outside this change.

ISE adds four Xst:387 warnings on the unchanged user-RAM `b_byte_we` nets, stating that a KEEP property may hinder timing optimisation. No explicit KEEP attribute was found in the tracked RTL or project/constraint files. The origin and a safe inference-preserving remedy remain unverified; this candidate changes no RAM write equations or constraints in response to the warning.

## Quartus tiny-link-bank mapping

On exact PR #30 (`3916b5a23aecf0fb9ad3d27ef500ba6f15bedf21`), Quartus mapped the eight-word link bank to eight tiny 8×8 M10Ks, in addition to four user-RAM M10Ks. An array-local `ramstyle="logic"` request plus `INFER_RAMS_FROM_RAW_LOGIC OFF` on the existing explicit engine instance removes the eight link RAM instances. Actual synthesis keeps global raw-RAM recognition On and preserves all four sibling user-RAM banks with identical parameters. The earlier array-only and per-bit-option attempts remained synthesis-only mapping negatives; no fit or acceptance result is transferred from them.

The two metadata-bearing files have complete source inverses and identical SIM/XST functional tokens. Quartus views differ only by the guarded assignments. Bound reused byte-state/completion proofs and fresh directed checks preserve the original initialisation, write priority, old-edge data and cycle behaviour. Each Quartus macro mode repeats 2,009 bank comparisons and 1,600 inherited mux comparisons. This is neither whole-core induction nor 7,218 distinct vectors; inherited fixed 4 KB and known-control mux X/Z limits remain explicit. Fresh full regression and TVS replay supplied separate acceptance.

The matched physical profile is the accurate T425/C012/B008 benchmark: one host link, 1,024 RAM words, no external memory, FPU/T800/observation off, test operations on, all algorithm selectors zero, SELF_TICK/SYNC_TICK zero, MEMORY_BACKEND 2 and CLOCK_HZ=50000000. Forty-one hardware source inputs are matched apart from the two metadata files. Quartus 13.0sp1 uses a 20 ns internal clock and tool-assigned 2.5 V pins, with no external-I/O delay budget.

| 5CGXFC7C7F23C8 metric | PR #30 | Logic-bank candidate |
| --- | ---: | ---: |
| Fitted ALMs | 13,946 | 14,043 |
| Registers | 5,665 | 5,560 |
| M10Ks | 12 | 4 |
| Block-memory bits | 33,280 | 32,768 |
| Worst reported restricted Fmax | 39.49 MHz | 40.62 MHz |
| Worst setup slack against 20 ns | −5.321 ns | −4.617 ns |

Eight M10Ks are freed at a cost of 97 fitted ALMs; the fit uses 105 fewer registers. User memory capacity remains unchanged. The candidate still misses 50 MHz and retains timing-requirements Critical Warning 332148. The new fit adds Critical Warning 169244 for the tool-assigned bank 5B single-ended/bidirectional output count alongside dedicated differential outputs. Existing incomplete/unassigned-pin diagnostics remain. Board pins, external timing and PCIe operation are unqualified. The disappearance of eight map warnings 276020 does not mean there are no new flow warnings.

The optional LUT-only ALM breakdown is excluded: audit found the collector's prefix regexp matched a combined LUT/register row. Headline fitted ALM/register totals were checked against the raw reports. No new Virtex-6 physical result is attributed to this Quartus-only policy, and enabled-FPU physical performance is unmeasured. No detailed Cyclone V setup-path breakdown was captured, so no logic-versus-routing cause is claimed. These are single fixed-settings fits, without seed-variability or cross-family guarantees.

Fresh source-specific qualification passed 372 smoke tests, 1,013 full regression tests with no skips and all 19 synthesis profiles. Stock and accelerated T425A TVS1 each passed 54 cases / 3,179,360 input packets; T805G passed 481 cases / 4,680,928 packets, including all 432 floating-point cases. Ordered T425C and FPU-enabled T805G TVS2 each passed 690 unmasked snapshots. The final verifier checked all 518 functional inputs, 3,929 corpus files, actual configurations and executables, complete consumption and byte-exact outputs. The established compiler-only PCH-consumption override remains recorded separately from RTL behaviour.

## Separate Virtex-6 constraint headroom study

A separate matched ISE 14.7 study reused the PR #29 and PR #30 synthesis netlists for XC6VLX365T-1FF1156 and tightened the internal period constraint to 18 ns. The functional benchmark parameter CLOCK_HZ remained 50000000. This study evaluates the antecedent link-completion change; it is not a physical measurement of the Quartus-only bank policy.

| Routed minimum period | PR #29 | PR #30 |
| --- | ---: | ---: |
| Earlier 20 ns-constrained fit | 19.972 ns | 19.945 ns |
| Separate 18 ns-constrained fit | 23.262 ns | 17.984 ns |

The 18 ns PR #30 report has zero setup/hold errors and only 16 ps margin; PR #29 misses with 5,737 reported setup errors. The baseline became worse under the tighter constraint, so these single fits do not establish a robust percentage speedup, the fastest achievable clock or a 55.6 MHz deployment claim. Tool-assigned pins, absent external-I/O budgets and board/PCIe qualification limits still apply. No gain is assumed to compose with another implementation change.

The study used fresh translate/MAP/PAR/TRCE stages from source-bound, previously qualified XST netlists. Device, seed and effort were matched; only the physical period constraint changed. At 18 ns, PR #29 used 24,821 LUTs and 5,598 FF; PR #30 used 25,525 LUTs and 5,590 FF. Both retained one RAMB36 and zero DSPs. This antecedent study is separate from the later Quartus-only bank policy.

## Parent placement characterisation and bounded clock search

The parent characterisation selected three observations per platform on the qualified PR31-equivalent hardware. Reused observations are explicitly labelled; they are not fabricated fresh runs or a statistical population.

| Platform / constraint | Observed Fmax range | Median |
| --- | ---: | ---: |
| XC6VLX365T-1FF1156 / 18 ns | 55.568–55.608 MHz | 55.605 MHz |
| 5CGXFC7C7F23C8 / 20 ns | 37.59–40.62 MHz | 38.45 MHz |

All three Virtex-6 observations close 18 ns; the three Cyclone V observations miss 20 ns. The Cyclone V range divided by its median is 7.88%, describing these selected results rather than confidence bounds. Report-only extraction repairs left the original physical checkpoints unchanged.

The allowed two parent tightening attempts, both at MAP cost table 3, close 17 ns and 16 ns with observed routed minimum periods 16.992 ns and 15.993 ns (58.851 and 62.527 MHz). The bounded budget is exhausted without a failing ceiling. This does not establish maximum attainable Fmax or robust 62.5 MHz deployment: margins are only 8/7 ps, functional CLOCK_HZ remains 50 MHz, and board/external-I/O timing is unqualified. The candidate comparison uses the selected 16 ns/cost-3 parent; parent tightening results remain separate.

## Fixed core-window decoder experiment

On exact PR31 `2c3d9f91a31ac7ddf24d2e5dc2f525a66fa5ec41`, the only functional source change is `is_core_adr`: a bit predicate replaces the fixed subtraction/comparison for every byte in `0x80000020..0x8000006f`. Unaligned addresses remain accepted. Any-address-X/Z simulation retains the exact original comparator. All five call sites, their guards, the link decoder and all other RTL source bytes are unchanged; no state, ownership, port or cycle changes.

Actual-source binary SAT covers all 32 address bits without prefix, alignment or transaction assumptions. The four modes are XST/Quartus macros with explicit SYNTHESIS and with `-nosynthesis` isolating pragma-only exclusion. Review closed the initial Yosys implicit-SYNTHESIS coverage gap; an independent replay checked the corrected views using pinned-image Yosys 0.52 and host Icarus 12.0. Each of three simulation modes repeats 4,959 distinct vectors: 2,005 binary and 2,954 X/Z, including all 80 accepted bytes and X/Z at every bit. Boundary mutants yield `0x80000020`/`0x80000070`; fallback-guard inversion fails 1,702 examples. These are leaf equivalence/source-inverse proofs and finite four-state tests, not whole-core induction. Fresh qualification passed 372 smoke tests, 1,013 regression tests with zero skips, 19 synthesis profiles and all five complete TVS profiles. The final verifier checked 518 functional inputs, 3,929 reference corpus files, actual executable/configuration identities, complete input consumption and unmasked byte-exact outputs. The [FPGA implementation decision](../decisions.md#fpga-implementation) summarises the bounded adoption case.

The current completed Cyclone V 5CGXFC7C7F23C8 result uses Quartus 13.0sp1 with the accurate T425/C012/B008 benchmark, 1,024 RAM words, no external memory, T800/FPU/observation off, algorithm selectors zero and functional CLOCK_HZ=50000000. It retains the same four user M10Ks and 20 ns internal-clock constraint. Tool-assigned pins have no external-I/O timing budget.

| Cyclone V metric | PR31 selected parent | Decoder candidate |
| --- | ---: | ---: |
| Fitted ALMs | 14,043 | 13,803 |
| Registers | 5,560 | 5,562 |
| M10Ks | 4 | 4 |
| Worst reported restricted Fmax | 40.62 MHz | 41.79 MHz |
| Worst setup slack against 20 ns | −4.617 ns | −3.931 ns |

The single candidate fit uses 240 fewer ALMs and two more registers. Its 2.88% modelled clock change is smaller than the three-parent-observation range/median of 7.88%; those denominators differ, and this is not a significance test. Candidate placement variability is unmeasured and 50 MHz remains unmet. The authoritative warning comparison includes both normal and Critical Warning messages and normalises only HDL source line numbers. It finds no added messages; parent-only 169244 disappears in this placement, but 169085 (28 pins without exact locations) and 332148 (timing requirements not met) remain. Overall warning sets are therefore not identical. No board, electrical, external-I/O or PCIe qualification follows.

The matched ISE 14.7 comparison uses XC6VLX365T-1FF1156 at the independently selected 16 ns/cost-3 settings. Both staged 41-source inventories differ only at the core; CLI/profile checks retain CLOCK_HZ=50000000, T800 off and accurate timing on. Candidate synthesis is fresh, and XST/project/UCF settings match the selected parent.

| Virtex-6 metric | PR31 selected parent | Decoder candidate |
| --- | ---: | ---: |
| MAP LUTs | 25,551 | 24,877 |
| Flip-flops | 5,590 | 5,570 |
| Slice register sites | 5,741 | 5,721 |
| Occupied slices | 8,896 | 7,431 |
| RAMB36 / DSPs | 1 / 0 | 1 / 0 |
| Routed minimum period | 15.993 ns | 15.971 ns |
| Reported Fmax | 62.527356 MHz | 62.613487 MHz |

The candidate saves 674 mapped LUTs (2.64%) and 20 flip-flops and 20 slice register sites. Both reports have zero constrained setup, hold and component-switching errors. The 0.138% clock point difference is not a robust speed gain; single-fit margin is only 29 ps against 16 ns. Neither occupied-slice packing nor internal timing establishes board closure. V6 warning class counts remain unchanged; four existing disabled-observation nodes exchange trimming categories, MAP/PAR retain Security 42/43/44, and neither primary TRCE report has a WARNING entry.

Actual path audits cover the V6 constrained top 20 and C5's 20 setup/20 hold paths at all four corners. The old named decoder family is absent only from those reported samples. V6 now reports timer/deadline control into shared write-address selection and M2D range/ownership into bank writes among its limiting paths. C5 retains scheduler completion/read selection and later arithmetic; its slow 85°C worst path has 37 levels, so simpler source decode does not mean every path became shorter. Source aliases do not prove instruction sensitisation or justify a false path. Independent final physical review finds no blocking evidence discrepancy. Enabled-FPU PPA and external-I/O/PCIe/board timing remain unqualified. Full functional qualification includes 54 stock and 54 fast T425 TVS1 cases, all 481 T805G cases including 432 FP cases, and both 690-snapshot ordered TVS2 sessions. The T425 TVS1 profiles use accurate timing; T805G TVS1 uses ACCURATE_INSTRUCTION_TIMING=0. These functional results do not establish FPU-enabled physical performance.

## Historical selector and FPU qualification

The following records describe completed experiments. Local scratch sources,
compiled checkpoints and raw-report archives were retired during maintenance
cleanup; statements about archived inputs describe what each historical run
used. Tracked source history and the findings below remain available. New
measurements need fresh source snapshots and tool runs.

The following PR23, PR24 and PR25 results are historical and source-specific.
Earlier raw probe figures remain labelled as superseded where applicable.

These source-specific results did not qualify the FPU-only combination with
the later PR29–32 core; fresh combined acceptance is described in [qualification results](qualification.md#current-fpu-only-integration-acceptance). Current
enabled-FPU physical performance is unmeasured. PR23 and PR28 were
later closed without merging; the current core is unchanged from qualified PR32.
The [comparison policy](../maintenance/fpga.md#fpga-comparison-policy) governs new
measurements; standalone and historical enabled-FPU estimates do not add to
the newer FPU-disabled V6/C5 results.

### Remaining write-selection area qualification — closed unmerged

Original PR23 source and capture; the following outcomes are historical. The
implementation is not included in current main or the FPU-only proposal. The
[portable probe](fpga-experiments.md#current-portable-selector-probe-held-not-adopted) is separate and has no full current selector TVS
acceptance.

The original PR23 assessment covers source, benchmark settings and matched
vendor measurements for 12 further register write selectors and removal of unused serial SHL/SHR
combinational results. Independent source review checks all 54 write sites,
selector widths/defaults, old-value dependencies, task callers and serial-shift
control flow. Reversing the selector transformation and the two shift guards
reconstructs the baseline core exactly. This establishes the reviewed structural
changes; it is not an exhaustive whole-core equivalence proof.

ISE 14.7 XST on `tb/ebaz_t425.v`, using its default instruction and timing
settings, reports 25,479 → 23,488 LUTs on XC7Z010CLG400-1. Registers change
from 5,716 to 5,720, with one RAMB36 retained. An EDIF comparison attributes
the four additional flip-flops to previously merged `sched_resume_next_r`
bits; the selectors introduce no clocked storage. Estimated period changes
from 23.580 to 23.161 ns. The result still exceeds the device's 17,600 LUTs
by 5,888. These are synthesis estimates, with no routed timing or fit claim.

Matched Quartus 13.0.1 analysis/synthesis on EP2C35F484C8 reports
28,093 → 28,034 LEs, retaining 5,718 registers and 32,768 RAM bits. Both maps
complete with zero errors and the same 28 warnings after source-line numbers
are normalised. Four compilation processors are requested in both runs.

The record includes 372 smoke checks, 1,013 regression tests without skips,
19 generic synthesis profiles and passed hosted checks. Fresh external TVS
acceptance is pinned to clean revision
`4922f76567869df52d2632f91fb192ceb55648a2`, with 518 frozen functional inputs
and 3,929 corpus files. Its independent verifier checks exact source,
executable, configuration and inventory identities, full packet consumption,
unmasked byte equality and ordered TVS2 session metadata.

TVS1 stock and fast T425A each pass all 54 cases and 3,179,360 packets;
T805G passes 481 cases and 4,680,928 packets, including 432 FP cases and
1,819,648 packets. TVS2 T425C and T805G each pass all 690 ordered cases.
The earlier main integration acceptance remains pinned to its own source;
its packet results were not transferred.
This documentation-only follow-up preserves the replay's clean-source capture
and changes no functional inputs. Vivado comparison and physical fit remain
separate qualifications.
