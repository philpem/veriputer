# Deferred Event and FP boundary investigation

During observation-cleanup qualification, a new low-priority READY output
followed by Event activation caused both CPUs to enter their fatal-error state.
The same software, public input schedule and host driver reproduce the failure
on phase-eight commit `1a9c167`. Its complete public calendar and stderr are
byte-identical to the phase-nine candidate. This is a pre-existing boundary
issue, not a difference between observation-enabled and disabled execution.

The baseline paired wrapper removes only the new observation-parameter bindings
and ties the two phase-nine-only diagnostic assertions to zero; both old cores
retain observation. Public bus/link/timer comparisons and the host driver are
unchanged.

The [original assembly](cpu-observation-event-boundary.asm) stores a high-priority
receiver, lets it wait on Event, computes in the low FP bank, then performs a
blocking READY output from that low process. The host raises Event after the
READY byte is accepted, lowers it after EventAck, and continues normal link ACKs.
The profile is `SELF_TICK=0`, `SYNC_TICK=1`, `ACCURATE_INSTRUCTION_TIMING=0`,
`INCLUDE_T800_OPS=1`, `INCLUDE_T805_FPU=1`, ROM read latency 2, Link3 bootstrap.

At public cycle 1898 (absolute edge 18283, after-fall), both CPUs report fatal
error, with 360 input bytes and one output byte accepted, high clock 271 and low
clock 4. No public pair mismatch, disabled-output violation or retirement-class
invariant violation precedes the error. The assembly source SHA256 is
`773d208baf40321a22d50fa6c4b075a9e2b0e1bb9c963d096eebc038730afde6`;
the canonical stream SHA256 is
`a15dc4d83f80c5edb81f650925fc5e9ce271690128162d274aa33b99c44220c0`.

The instruction-level golden model produces the intended literal transcript
under its atomic transport policy. That establishes a model discrepancy, but
not the exact failing RTL transition or a silicon-reference correction. The
interaction between OUT completion, Event activation and FP context ownership
needs a separate investigation. No reference erratum is asserted here.

The qualified observation witness instead runs a high-priority software
announcer after low FP computation. Ordinary RUNP saves the low context before
READY transport; the Event receiver clobbers its bank and the resumed low process
exports the original literal result words `3f800000,00000000,00000001`.
Existing activation tests retain their independent computing-process preemption
and timing assertions. This replacement covers restoration while explicitly
leaving the original low-OUT boundary unresolved.

To replay the original case, assemble this file with `tpasm.assemble`, pass its
bytes to `cpu_boot.build_link_image`, and use the paired driver with the above
profile and `event` policy. The expected output is
`e1 00 00 80 3f 00 00 00 00 01 00 00 00`. The driver and managed build recipe are
tracked in `tb/tb_observation_pair.cpp` and
`tests/test_observation_equivalence.py`. Qualification artifacts are generated
under `sim/build/cpu-cleanup/pr9-event-baseline/` and
`sim/build/cpu-boot-traces/pr9-equivalence/`; they are not repository inputs.
