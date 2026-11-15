# Verification

**Run the trace comparison before completing an RTL change.** The golden model
and RTL must agree on every committed instruction and CPU memory write in the
corpus.

Use this guide to run the checks and interpret their evidence. For hardware
parameters and integration examples, see the [HDL user
guide](hdl-user-guide.md). The recorded validation stages below identify their
own configurations, revisions and artefacts. Their test counts and passing
external matrices describe those stages; they do not imply a fresh replay on
the current source. Source corrections and their discriminating regressions
are collected in [Source errata](reference-errata.md).

Choose a topic below. These pages separate current guidance from historical
measurements; qualification results retain their source and configuration limits.

- [Running checks and CI](verification/running.md)
- [CPU boot and compiled programs](verification/boot.md)
- [TN27 comparative benchmark](verification/benchmarks.md)
- [Links and networks](verification/links.md)
- [TVS silicon validation](verification/silicon.md)
- [Instruction and timing coverage](verification/instructions.md)
- [Reset, debug and observation](verification/lifecycle.md)
- [FPU validation](verification/fpu.md)
- [Memory-controller verification](verification/memory.md)
- [Qualification results](verification/qualification.md)
- [Historical FPGA measurements](verification/fpga-history.md)
- [Historical FPU qualification](verification/fpu-history.md)

## Links from earlier versions

Earlier section links remain available here. Follow the topic link to read the
section in its new location.

<a id="the-pieces"></a>
<a id="running-the-gates"></a>
<a id="reusing-regression-executables"></a>
<a id="reusing-hosted-hdl-packages"></a>
<a id="measuring-hosted-cache-reuse"></a>
<a id="test-programs"></a>
<a id="the-golden-models-limits"></a>
<a id="routine-pr-checks"></a>

Continue in [Running checks and CI](verification/running.md).

<a id="booting-a-cpu-test-from-simulation-rom"></a>
<a id="migrating-existing-instruction-tests"></a>
<a id="fp-cpu-harness-boot"></a>
<a id="boot-from-link-tests"></a>
<a id="top-level-serial-boot-phase-4d-2"></a>
<a id="booting-a-real-occam-btl-end-to-end-phase-4d-2b"></a>

Continue in [CPU boot and compiled programs](verification/boot.md).

<a id="two-core-tests"></a>
<a id="serial-link-tests"></a>
<a id="c011c012-link-adaptor-tests"></a>
<a id="direct-parallel-host-adaptor-tests"></a>
<a id="hardware-event-channel-phase-7c"></a>
<a id="ispy-host-link-transport-phase-7f"></a>
<a id="link-ownership-and-command-checks"></a>
<a id="parallel-link-receive-launch-experiment"></a>

Continue in [Links and networks](verification/links.md).

<a id="what-establishes-isa-compatibility"></a>
<a id="external-tvs1-silicon-references"></a>
<a id="external-tvs2-memory-snapshots"></a>

Continue in [TVS silicon validation](verification/silicon.md).

<a id="shifter-timing-selection"></a>
<a id="crc-checks"></a>
<a id="native-multiplier-checks"></a>
<a id="aligned-move-checks"></a>
<a id="audited-instruction-timing-mode"></a>
<a id="priority-response-checks"></a>
<a id="timer-continuation-checks"></a>
<a id="transport-fairness-checks"></a>
<a id="scheduler-overhead-checks"></a>
<a id="control-flow-trace-checks"></a>
<a id="branch-timing-checks"></a>
<a id="speculative-fetch-validation-record"></a>
<a id="scheduler-priorityqueue-validation"></a>
<a id="multiplier-algorithm-verification"></a>
<a id="divider-algorithm-verification"></a>
<a id="dsp-pipeline-verification-and-mapping"></a>
<a id="long-shift-algorithm-verification"></a>
<a id="normaliser-algorithm-verification"></a>
<a id="normalizer-algorithm-verification"></a>
<a id="bit-count-algorithm-verification"></a>
<a id="four-step-divider-verification"></a>
<a id="move2d-filter-restoration"></a>
<a id="aligned-move2d-verification"></a>

Continue in [Instruction and timing coverage](verification/instructions.md).

<a id="copy-interruption-checks"></a>
<a id="rom-instruction-byte-entry"></a>
<a id="analyse-lifecycle-tests"></a>
<a id="control-harness-migration-status"></a>
<a id="focused-protocol-and-observation-units"></a>
<a id="execution-with-observation-disabled"></a>
<a id="measuring-observation-resources"></a>
<a id="debugger-exchange-qualification"></a>
<a id="debug-timers-and-halt-lifecycle"></a>

Continue in [Reset, debug and observation](verification/lifecycle.md).

<a id="initial-t805-fpu-controls"></a>
<a id="t805-fpu-stack-and-data-movement"></a>
<a id="t805-fpu-numerical-execution-and-overlap"></a>
<a id="fpu-helper-implementation-qualification"></a>

Continue in [FPU validation](verification/fpu.md).

<a id="cpuengine-memory-arbitration"></a>
<a id="memory-reset-and-collisions"></a>
<a id="fpga-memory-mapping-gate"></a>
<a id="arbitrary-coupled-ram-geometry"></a>
<a id="native-external-memory-checks"></a>
<a id="standalone-memory-controller-and-bridge"></a>
<a id="memwait-and-ew-verification"></a>
<a id="static-presets-and-zero-delayed-strobes"></a>
<a id="periodic-refresh-verification"></a>
<a id="attached-configuration-and-boot-verification"></a>
<a id="analyse-rom-startup-slice-accounting"></a>
<a id="external-dma-verification"></a>

Continue in [Memory-controller verification](verification/memory.md).

<a id="frozen-release-qualification"></a>
<a id="current-fpu-only-integration-acceptance"></a>

<a id="combined-optimisation-qualification"></a>

Continue in [Qualification results](verification/qualification.md).

<a id="compact-fpga-write-selection-measurements"></a>
<a id="pointer-selection-follow-up"></a>
<a id="execution-temporary-selection"></a>
<a id="same-edge-timer-deadline-lookahead"></a>
<a id="foreground-read-completion"></a>
<a id="owned-link-bank-completion-view"></a>
<a id="quartus-tiny-link-bank-mapping"></a>
<a id="separate-virtex-6-constraint-headroom-study"></a>
<a id="parent-placement-characterisation-and-bounded-clock-search"></a>
<a id="fixed-core-window-decoder-experiment"></a>
<a id="historical-selector-and-fpu-qualification"></a>
<a id="remaining-write-selection-area-qualification-closed-unmerged"></a>








Continue in [Historical FPGA measurements](verification/fpga-history.md).

<a id="fpu-arithmetic-datapath-qualification"></a>
<a id="converter-parts-qualification"></a>

Continue in [Historical FPU qualification](verification/fpu-history.md).


<a id="choose-a-validation-task"></a>

Use the topic links above to continue.

<a id="parked-prefetch-comparison-probe"></a>
<a id="endp-eligibility-screening-parked"></a>
<a id="storeprefetch-comparison-screening-parked"></a>
<a id="scheduler-b-register-restore-source-screening-parked"></a>
<a id="early-private-scheduler-bank-tap-screening-parked"></a>
<a id="ise-physical-register-duplication-comparison-measured"></a>
<a id="final-map-lut-combining-screen-and-campaign-stopping-point"></a>
<a id="current-portable-selector-probe-held-not-adopted"></a>

Continue in [FPGA experiment outcomes](verification/fpga-experiments.md).
