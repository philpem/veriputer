# Architecture

This page explains how the core fits together. It assumes you know roughly what
a transputer is; the [glossary](glossary.md) defines the Inmos terms. For
module ports, parameters and integration examples, see the [HDL user
guide](hdl-user-guide.md). Source citations link to [References](reference.md);
[Source errata](reference-errata.md) explains corrected readings and evidence.

Choose a topic below. These pages separate current guidance from historical
measurements; qualification results retain their source and configuration limits.

- [Core microarchitecture](architecture/core.md)
- [Integer arithmetic](architecture/arithmetic.md)
- [Floating-point unit](architecture/fpu.md)
- [Scheduling, timers and links](architecture/scheduling.md)
- [External-memory controller](architecture/memory.md)
- [Historical timing assessment](architecture/timing-history.md)

## Links from earlier versions

Earlier section links remain available here. Follow the topic link to read the
section in its new location.

<a id="source-organisation"></a>
<a id="block-diagram"></a>
<a id="the-instruction-stream"></a>
<a id="the-core-fsm"></a>
<a id="fetch-execution-and-memory-ownership"></a>
<a id="the-commit-path-checklist"></a>
<a id="explicit-write-selection"></a>
<a id="architectural-state"></a>
<a id="the-harness-contract"></a>
<a id="multi-core"></a>

Continue in [Core microarchitecture](architecture/core.md).

<a id="software-floating-point-support"></a>
<a id="long-shift-compatibility"></a>
<a id="undocumented-test-instructions"></a>
<a id="fractional-multiplication"></a>
<a id="single-length-post-normalisation"></a>
<a id="single-length-post-normalization"></a>
<a id="division-compatibility-results"></a>
<a id="selectable-single-word-shifter"></a>
<a id="selectable-crc-implementation"></a>
<a id="multiplier-execution"></a>
<a id="aligned-internal-ram-move"></a>
<a id="accurate-instruction-timing-coverage"></a>
<a id="selectable-multiplication"></a>
<a id="selectable-division"></a>
<a id="inferred-dsp-multiplication"></a>
<a id="selectable-long-shifts"></a>
<a id="selectable-normalisation"></a>
<a id="selectable-normalization"></a>
<a id="selectable-bit-count"></a>
<a id="bit-reversal"></a>
<a id="move2d-filter-restoration"></a>
<a id="aligned-internal-ram-move2d"></a>

Continue in [Integer arithmetic](architecture/arithmetic.md).

<a id="gated-t805-fpu-execution"></a>
<a id="fpu-range-and-sticky-helpers"></a>
<a id="fpu-arithmetic-selection-and-rounding"></a>
<a id="converter-right-shift-parts"></a>

Continue in [Floating-point unit](architecture/fpu.md).

<a id="direct-parallel-host-link"></a>
<a id="hardware-event-guards"></a>
<a id="interrupted-copies"></a>
<a id="observed-discarded-register-values"></a>
<a id="analyse-bootstrap-state"></a>
<a id="link-commands-and-ownership"></a>
<a id="simulation-host-timing"></a>
<a id="current-audited-timing-coverage"></a>
<a id="scheduler-priority-and-queue-timing-contract"></a>
<a id="bounded-scheduler-continuation-checkpoints"></a>
<a id="debugger-context-exchange-and-timing"></a>
<a id="debug-halt-and-independent-link-service"></a>

Continue in [Scheduling, timers and links](architecture/scheduling.md).

<a id="standalone-external-pin-timing-foundation"></a>
<a id="external-wait-sampling"></a>
<a id="periodic-external-refresh"></a>
<a id="attached-memory-configuration-and-boot"></a>
<a id="analyse-rom-startup-and-process-slices"></a>
<a id="external-dma-ownership"></a>

Continue in [External-memory controller](architecture/memory.md).

<a id="historical-control-flow-and-scheduler-timing-assessment"></a>
<a id="historical-scheduler-measurements"></a>
<a id="register-bank-save-and-restore"></a>
<a id="resumable-timer-walks"></a>
<a id="bounded-transport-service"></a>
<a id="activation-and-control-flow-improvements"></a>

Continue in [Historical timing assessment](architecture/timing-history.md).


<a id="reading-this-page"></a>

Use the topic links above to continue.
