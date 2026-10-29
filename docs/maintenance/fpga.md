# FPGA comparison methodology

## FPGA comparison policy


Use a small device matrix and one relevant functional profile per matched
baseline/candidate pair. Installed device-family coverage and the 19 generic
synthesis profiles serve separate purposes; neither requires a whole-core
vendor build for every supported family or parameter combination.

| Role | Part and tool | Fabric grade | Use |
| --- | --- | --- | --- |
| Primary performance target | XC6VLX365T-1FF1156, ISE 14.7 | Commercial -1 | Routine internal-clock area and timing comparisons |
| Altera portability control | Generic 5CGXFC7C7F23C8, Quartus II 13.0sp1 | Commercial C8 | Detect adverse Altera area/inference/timing effects; board ownership is not assumed |
| Conditional compact target | XC7Z010CLG400-1, ISE or separately qualified Vivado | -1 | Capacity checkpoints for plausible compact implementations and Vivado hand-off |

Hold part, speed grade and implementation settings fixed within each before/after
pair. Xilinx -1 and Altera C8 are not equivalent performance units. The 7
immediately before F23 in the Cyclone V part number is a transceiver grade;
the final C8 specifies fabric timing. The C7 member code identifies density. This benchmark does not use the transceivers (Altera, n.d.,
[Cyclone V ordering information](https://cdrdv2-public.intel.com/666729/cv_51001-683694-666729.pdf)
and Altera, 2025, [device datasheet](https://docs.altera.com/r/docs/683801/current/cyclone-v-device-datasheet/cyclone-v-device-datasheet?contentId=AmtrMticvXFSX9~_nWivLQ)).

Use these platforms as independent engineering controls, not an equal-class
family-performance contest. Virtex-6 is a performance-oriented 40 nm family;
Cyclone V targets cost and power on 28LP (Xilinx, 2015,
[DS150, p. 1](https://docs.amd.com/api/khub/documents/lQIMkz9EbNKvrHsjwRDEpA/content);
Altera, n.d., [Cyclone V overview](https://www.altera.com/products/fpga/cyclone-v)).
The retained Virtex-6 parent uses 16 ns and MAP cost table 3; the Cyclone V
parent uses 20 ns and seed 1. These different timing-driven placement targets
also limit raw cross-family Fmax comparisons. Report gains and regressions
against each platform's own matched baseline. Do not credit changes in clock
constraint, placement cost or seed to an RTL rewrite.

Use actual timing-model corners. The retained V6 report uses commercial -1
production speed model 1.17; C5 uses final slow/fast 1100 mV models at 0°C and
85°C. Xilinx's specifications represent worst-case voltage/temperature, rather
than typical room-temperature measurements (Xilinx, 2014,
[DS152, p. 1](https://docs.amd.com/api/khub/documents/GRRaI1PYC72hSlTsT66Dig/content)).
Neither report is a board I/O timing qualification. Future deployment choices
should prioritise total board/programmer/tool cost, availability and native
capacity with integration headroom; benchmark-class similarity alone does not
make a device a suitable hobbyist target.

Retain historical Artix-100T and Cyclone II results with their original source
and profile identities. Repeat them to resolve a specific comparison, rather
than expanding routine full-core sweeps. Installed part data and counter
smoke results qualify toolchain setup; processor fit and timing require their
own controlled comparisons.

The routine profile is one T425-equivalent core with accurate instruction
timing, 1,024 words (4 KB) of internal RAM, one parallel C012 host,
B008-style reset/Analyse/Error controls and no external memory. Disable the
optional T800 instructions, FPU and observation. Keep the default algorithm
selectors at zero. For `tb/ebaz_t425.v`, explicitly set `INCLUDE_T800_OPS=0`
and `ACCURATE_INSTRUCTION_TIMING=1`; its current defaults enable T800
instructions. Keep `CLOCK_HZ=50000000` and record the wrapper's
`SELF_TICK=0`, `SYNC_TICK=0` and `INCLUDE_TEST_OPS=1` settings. `CLOCK_HZ`
sets the tick divider; declare a separate timing constraint for `clk_i`. The
wrapper hardwires FPU disable, so enabled-FPU experiments require separately specified
tops and profile records. Keep standalone unit and integrated results separate.

Cache a baseline only by the complete source/wrapper and parameter hashes,
exact part, tool/image digest, constraints, seed and optimisation effort.
Change one implementation at a time and keep other pair inputs fixed. Report
resources, warnings and percentage deltas within each vendor/device/profile;
LEs, ALMs and Xilinx LUTs are not interchangeable capacity units. A modest
logic increase can be worthwhile when useful throughput improves.

Distinguish synthesis estimates, routed internal-clock timing and board timing.
Generic fits may use declared arbitrary/tool-selected pins. External I/O paths
without input/output timing budgets remain unconstrained; report them and make
no board-interface closure claim. Record whether the requested clock constraint
was met, even when routing exits successfully. Use controlled constraints,
seed and effort for finalists, adding fixed seeds if a small gain needs checking.

Evaluate cycles per useful operation and clock frequency together: useful
throughput is frequency multiplied by useful IPC. Preserve or explicitly state
changes to instruction timing and stalls. Do not predict multicore deployment
by dividing total device resources by one-core use; qualify the actual composed
top and its shared infrastructure separately.

Past [FPGA findings](../decisions.md#fpga-implementation) inform this policy. Preserve
the unchanged 50 MHz functional profile separately from 16/17/18 ns headroom
constraints. Small single-fit clock differences do not establish robust speed
gains or a deployment frequency. A completed bounded attempt budget does not
authorise another target, seed or constraint sweep.

A historical area win on a different device or older core does not establish
value on current main. Preserve a negative current-platform result, hold the
candidate when its trade-off is unsuitable, and keep its old qualification
record unchanged. PR23 and PR34 were closed without merging after their
selector/routing trade-offs did not justify adoption. PR24/25 FPU work and the
comparison policy landed through PR33 after fresh combined qualification on
the PR32 core. Current enabled-FPU physical performance is unmeasured.

### Screen before full qualification

For an isolated uncommitted optimisation, use this order:

1. Prove the changed expression and actual consumers with source-bound types,
   boundary cases and meaningful negative controls. State the proof limits.
2. Run smoke and named tests that discriminate the changed behaviour. Preserve
   assertions, timeouts and skip handling; compare consuming-edge/cycle results
   against a valid matched baseline where timing is part of the contract.
3. Measure one matched candidate on each relevant platform. Stop a poor probe
   here; it does not need the full regression or TVS campaigns.
4. Promote only a worthwhile candidate to the complete [frozen-source gates](contributing.md#ground-rules). These establish landing acceptance, separately from screening.

For example, an ENDP eligibility-only probe can start with the existing alias,
Analyse/reset/stall and store/prefetch-coherence methods:

```sh
T='tests.test_scheduler_alias.TestSchedulerAlias.test_code_aliases_use_current_memory_and_preserve_ordered_writes tests.test_scheduler_safety.TestSchedulerSafety.test_analyse_reset_and_long_stall tests.test_fetch_coherence.TestRtl.test_store_on_prefetch_completion'
export T
make smoke
make test-one
```

This is three methods with many scenarios, not full scheduler coverage. Empty
and other-priority queues, general scheduler matrices and unrelated numerical
packet suites remain deferred. Broaden the screen if the actual diff changes
storage, arbitration, other instructions or FP ownership. Passing a screen is
not full qualification. The automatic quick selector uses a committed Git diff
and cannot see an uncommitted probe; select its tests explicitly. Pass `T` through
the environment when preserving a cache-compatible `MAKEFLAGS` matters.

Use completed content-addressed executables only when their source, tool and
build-environment fingerprints validate. Changed core bytes must produce a new
key. Some scheduler fixtures still build directly, so do not claim cache reuse
for them or substitute old baseline binaries. Never copy private headers,
archives or object trees across source variants.

Before publishing a changed RTL combination as qualified, complete the required
smoke/full/synthesis gates and all five source-specific full TVS profiles, with
independent source, executable, configuration, inventory, consumption and
unmasked byte-output verification. Keep assertions, deadlines and zero-skip
requirements unchanged. Run full regressions serially and protect ISPY from
competing owned compiler/CAD jobs; do not pause unrelated sessions. Exact module
reuse preserves implementation identity but does not transfer whole-core
acceptance. Apply strict documentation and diff checks to the final prose.
