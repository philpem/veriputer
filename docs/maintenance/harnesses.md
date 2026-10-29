# Test-harness maintenance

## Maintaining booted control fixtures

Keep software setup outside the measured instruction interval. Check the exact
accepted-decode entry and the required registers, flags and queues before
applying the original scoreboard. Preserve complete setup/body traces and
transmitted images in the ignored artifact directories. The scheduler image
emitter and Python builder must continue producing identical bootstrap bytes;
run their focused comparison when either changes.

Count offered timer ticks through startup. Derive slice expectations from the
external stimulus calendar and public process/context events, then check timer
outputs independently. Do not reset elapsed clocks at payload entry or use an
observed timer value as the expected value. A fixture that withholds ticks must
state that stimulus policy explicitly.

Use the native external-memory response interface for controllable memory
waits. Align its word index before applying byte enables, require a stable
request until completion and prevent a held request from completing twice. Keep exact
bank read/write and pending-response assertions when migrating debugger tests.

Reset-state assertions depend on the selected entry mode: genuine link boot
returns to `StStart` (110). Keep write
suppression, cancellation and retained-state assertions when changing that
expected state. Analyse warm-bootstrap tests must preserve their raw count-load
and avoid reinitialising the captured context or stale queue heads first.

Explicit micro-operation fault injections remain useful for inaccessible reset
collisions and memory stalls. Label them as module fault stimuli and prepare
normal CPU state through software. Do not present those injections as an
architectural boot path. TESTPRANAL's live-pin/reset-latch interpretation remains
qualified; changing its golden semantics requires separate reference evidence.
Cold-Analyse raw-body relocation requires explicit acknowledgement from the
caller, because absolute addresses may need a different image.

FP harnesses must preserve global issue indices across startup and completion
draining after a payload cap. Keep the existing owner/PC/opcode checks and
CPU-trace-absent coverage. Integer bootstrap must not initialise the FP bank.
For START cancellation, an atomic numerical model cannot supply pending-job
state: use independently derived retained operands until software reinitialises
the stack, retain every raw frame, and compare golden where its semantics apply.

For network harnesses, retain original diagnostic bytes and actual boot-link
election. Removing private writes must not remove the synchronous reset edges
that used to accompany them. RAM and reserved timer heads survive host reset;
software owns timer-queue initialisation when it needs those queues.

`tb/ispy_reserved_observer.h` reads actual pre-edge engine register writes.
Build the ISPY models with `tb/ispy_observation.vlt`, which publishes only the
required signals read-only. The network driver also requires `ISPY_NODES` to
match the elaborated `NODES` parameter. The central runner supplies both settings. Observe each enabled byte lane, retain mirrors across
reset, and discard pending logical writes from cancelled instructions. Existing
`tb/ispy_ram_observer.h` captures actual pre-edge fast-RAM DMA acceptance
(`!rst_i && bram.b_acc_wr`) and applies its payload to the mirror once after
that edge. Request-level `e_*` outputs remain a separate observation interface;
they cannot establish acceptance of a request cancelled by reset.
Sample the actual reserved-bank write ports on reset edges too. Reset can
cancel a decoded store before its write edge while allowing an already routed
MOVE byte or engine POKE to reach the retained bank; the observer must follow
the physical write, as the real-protocol collision tests demonstrate.

## ISPY topology build selection

The topology regression explicitly selects the external-timer profile and uses
its `_external_tick` build directory. It must run the model just produced by
`run_sim.py`, including in a clean checkout. An older untagged simulator must
not mask a missing build or test a different timer profile.

`tests/test_ispy_topologies.py` attaches its bounded process coordinator only
when module loading selects each discovery method exactly once. Keep normal
unittest fixture/result ownership, per-topology cleanup stacks and the barrier
before case cleanup. Partial, direct and decorated-skip selections retain
their original work. `tests/test_ispy_overlap_lifecycle.py` exercises failure,
failfast and cleanup paths without Verilator; it belongs in `make smoke`.
Preserve every map/boot assertion and subprocess timing argument when changing
this plumbing. Trace lengths alone are not a stable invariant for asynchronous
host-driven discovery; retain raw records when investigating differences.


### Maintaining external waits

Keep the last falling sample before nominal end-T4 distinct from a sample on
that end edge. The latter cannot cancel an already required W or introduce a
wait after the decision. While waiting, sample each falling boundary and allow
T5 only at the following rising boundary after low. Preserve legal falling-edge
T5 starts when no wait was inserted. Section 5.4 and figure 5.9 are the reference
witnesses; undocumented silicon sampling circuitry is not inferred from them.

Strobe age must saturate after every programmable threshold, rather than wrap
or stall with the nominal T4 position. Calculate E from actual phase after
waiting. Keep read capture at final end-T5 and emit one response at actual cycle
completion. Run `tests.test_mem_t425_wait` and the waited native-port ROM case
when changing this logic. Core memory timing and arbitration are outside this
controller's responsibility.

### Static memory timing profiles

`rtl/t425/t425_memory_presets.vh` defines module-local source/preset constants
and table 5.9 fields. Custom fields remain the default source; a selected preset
overrides all fields. Do not forward these parameters into the CPU or hardware
wrapper while the T425 backend remains unavailable. The dedicated FuseSoC
memory timing targets expose the standalone module.

For S2–S4 zero, keep the first-T6 marker separate from nominal state position.
One-Tm T6 followed by E must produce one high Tm, then low E. Idle/reset high
is an implementation convention, rather than a recovered idle silicon trace.
Compare table 5.3 note 7 and figure 5.19 when changing this rule. Positive
coefficients and wait strobe ages retain their existing meanings.

Run the preset and zero-strobe waveform matrices, including byte masks, waits
and odd E. Cover both preset selection and custom early-write/zero configurations
in synthesis. Refresh fields now control the periodic sequencer when reference
ticks are supplied.

### Maintaining periodic refresh

Keep `clockin_tick_i` synchronous to the controller clock and documented as a
single enable per 5 MHz reference period. Do not use it as a generated clock
or silently round a non-integer clock ratio. The CPU/native interface, bridge
and internal RAM paths stay independent of this periodic sequencer.

Reference cadence reloads on a deadline; it is not delayed by memory service.
Due events coalesce into one pending bit, published at processor rising
boundaries. Clear pending at refresh T1; a deadline on that edge is consumed
by the starting cycle. Preserve the documented zero seed, ten-bit rollover
and completion increment as model conventions. The source does not establish
those hidden counter policies. Reset must cancel work without producing ready.

Do not preempt a captured normal cycle. Reserve R,R before refresh T1, drive
refresh address/indicators only from second R through T2, and release every
lane afterwards. Keep Rd/WrB inactive and Rf low through T6/E. Shared waits
must not generate native responses or alter captured read data. Zero delayed
strobes start their active waveform at T1; the R prefix is inactive by the
portable ownership convention. No CPU-wide hold belongs in this controller.

Run the refresh pin matrix and normal-cycle/preset/zero regressions after
changes. Tie the reference input low explicitly in fixtures which exclude
periodic operation. Maintain strict lint and separate synthesis coverage for
enabled timing and disabled preset 8; constant pruning must not hide either
path. The attached scheduler supplies initial refresh, configuration and
Analyse retention and external DMA. Board qualification remains separate work.
