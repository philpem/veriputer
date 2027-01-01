# Scheduling, timers and links

## Direct parallel host link

`rtl/adapters/c012_parallel.v` connects a C012-compatible host register bus
to a processor's existing parallel byte lane. It reuses `c011_mode2` for
register selection, data/status registers and interrupts, following
[SGS-Thomson Microelectronics (1995b)](../reference.md#sgs-thomson-c012),
sections 5.1–5.8. The core's link engine and boot receiver need no changes.

The bridge converts the register front end's transmit pulse into data and
valid held until core acknowledgement. Output-ready therefore records remote
consumption. In the opposite direction, reading input data clears the
front-end flag, but the bridge delays acknowledgement until host chip select
returns high. The next core byte cannot overwrite the current host read.
Both directions retain one outstanding byte and independent backpressure.
The receive bridge also gives the edge-triggered register front end a fresh
offer after each acknowledgement when the boot receiver streams replies
without lowering valid between bytes.

All ports share one clock and the adaptor and core reset together. The path
omits serial framing and rate dividers; an asynchronous host bus or a complete
host card needs its own bus bridge and board controls. See the
[parallel host integration example](../hdl-user-guide/integration.md#direct-c012-parallel-host-interface)
for wiring and the sampled bus contract.

## Hardware event guards

The event channel at `0x80000020` has a dedicated handshake. `enbc` arms an
ALT guard without raising EventWaiting or EventAck. An asserted, unconsumed
EventReq reports readiness; a parked ALT is woken through its State.s slot
at Wptr - 12. `disc` disables the guard and participates in selection.
Only the selected `in` consumes the event and raises EventAck. A held request
cannot be consumed twice; EventReq must go low before the next event.

## External-memory latency contract

The real-clock transport budget limits a burst to four issued passes. It
does not impose a cycle deadline on a pass already accepted by memory.
The CPU waits for that pass to retire before leaving the pump, including a
send read and any chained input write. A due high-priority timer or Event
stops new pass issues but cannot cancel the owned memory transaction.

External response latency therefore adds to CPU service latency even when
the interrupted process and handler use internal RAM. A backend that can
wait indefinitely gives no finite high-priority service bound. Hardware
requiring a response deadline must bound the total wait of each accepted
pass, including external bus ownership and controller waits. Timer clocks
continue to follow their tick input while execution waits.

The datasheet's maximum Event latency assumes internal memory accesses
([SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), section 6). It does not qualify
arbitrary external stalls. Independent CPU dispatch during an outstanding
external link transfer would change the memory/concurrency contract and is
not implemented as part of this repair. The directed external-DMA latency
fixture checks stable ownership, delayed service and progress after response.

## Interrupted copies

Low-priority moves and soft-channel rendezvous copies check high-priority
timers, links and events at byte checkpoints. The optional 2D operations use
the same service decision and retain their row/column cursor and strides.
Context save records the cursor before running the high-priority process;
the interrupted process resumes at the first byte still to copy.
A soft-channel peer becomes runnable only after the copy finishes.

### Observed discarded-register values

The core and golden model reproduce measured T425C register tails exposed by
TVS2 memory snapshots. STNL copies the old C into both A and B. SB leaves
A=old C, B=the stored byte address and C=0. Completed scalar MOVE retains A
and advances B/C independently to their final touched words: for positive
count, each advance is `(count - 1 + (pointer & 3)) & ~3`. Copy cursors and
interruption checkpoints remain separate. Ready ALTWT preserves A/B/C.
These discarded values are compatibility policies, not additional live-stack
guarantees. Original discriminating tests and qualification limits are listed
in [Source errata](../reference-errata.md#tvs2-register-and-bootstrap-observations).

TESTLDS exposes the measured J0-break enable pattern `0x7f800000` while keeping
that representation separate from internal scheduler flags. Raw TESTSTS
restoration of the J0 flag is not qualified.

## Analyse bootstrap state

Analyse retains the halted Iptr and workspace descriptor for bootstrap A/B
(T425 section 3.8, Table 3.3). The bootstrap adopts its own entry and workspace
without replacing those snapshots. Analyse reset retains Error/HaltOnError
and clears transient scheduling flags. ROM entry waits until Analyse goes
low; link bootstrap can proceed while it remains high.

Analyse and `start` preserve low-page memory. Cold timer-head values are not
specified; software initialises both heads before using timer queues. Reset
disables alarms so stale heads do not trigger a timer walk during bootstrap.

START preserves the caller context for bootstrap A/B, the Error/HaltOnError
flags and J0-break enable, following
[Harriman (1988)](../reference.md#harriman), section 6. Its commit record precedes
the handoff; link count-load supplies C with the input-channel identity.
In genuine boot-from-link mode, external Reset holds the live Iptr/Wdesc;
release copies them into A/B once and installs polling Wdesc `MemStart | 1`.
The instruction pointer remains the retained caller pointer during polling;
count-load completion installs MemStart and the first-free workspace before
fetching. Ordinary Reset clears Error/HaltOnError and J0-break enable; Analyse
retains them. Power-on Iptr/Wdesc are unspecified. `bootfromrom_i` selects
ROM entry or this link-bootstrap lifecycle. The public simulation entry
overrides and preload ports have been removed. The opt-in golden bootstrap model
tracks genuine halt-snapshot validity independently of TESTPRANAL reset-mode
reporting, so a later scheduler-empty STOPP reset captures live idle context. The
[findings and decisions](../decisions.md#reset-and-silicon-compatibility)
records the reference and published-loader evidence.

## Link commands and ownership

The core keeps one command outstanding. A command is submitted on the edge
that advances its issuing state, then the core waits for `cmd_done` before
using the reply or executing another instruction. Memory wait states cannot
resubmit the token. A completed StatusEnquiry may immediately issue Enable.

An offered output byte remains owned by its transport until ACK. Software
reset preserves the offer; boot handover retains it per port while accepted memory work drains. Its ACK
cannot retire a new boot reply or program byte, and other ports can progress.
The parallel API supplies no capture or cancellation indication, so the
interface treats an offer as irrevocable. This policy does not establish
silicon cancellation timing during software restart.

Output valid and data remain independent of the receiver's combinational
ACK during handover. If ACK is high on the stopping edge, the old producer
retires that byte directly; otherwise the engine saves the offer until ACK.
This keeps a parallel bootstrap receiver's valid-to-ACK response from feeding
back into valid, and prevents an acknowledged byte from being saved and sent
again after re-arm.

A high-priority link wake saves the running process at its actual next PC,
including a taken branch target. Interrupted copies retain their existing
cursor and successor convention. The scheduler switch emits no instruction
record of its own.

The handover candidate for a losing input byte does not depend on memory
completion. The port captures it on the handover edge, preserving ownership
without a combinational ready/activity/request loop.

For an already-requested input, an empty receive buffer can capture a fresh
wire byte and launch its DMA write on the same permitted transport step.
The engine latches the byte, address and byte enables; the port retains the
byte until the write completes. ACK still follows memory retirement. CPU
tokens, an occupied buffer and active DMA exclude this path; retained boot
bytes use their existing capture path. This removes the separate write-launch
clock without adding buffering or extending a transport pass.

For Quartus, the tiny link-register byte arrays request ordinary logic with
`ramstyle="logic"`. The existing `link_engine engine` instance in `t425_top`
also disables `INFER_RAMS_FROM_RAW_LOGIC`, preventing the later recognizer
from rebuilding those arrays as dedicated RAM. The option applies to that
explicit instance, rather than the module definition or project. Global RAM
recognition remains enabled, and the sibling `mem_core bram` user-RAM
instance keeps its original inference settings and parameters.

Both assignments are guarded by `ALTERA_RESERVED_QIS`. Other tools receive
the original functional tokens and inferred-memory default. The live and
registered-completion views still read the same eight words, with unchanged
initial MinInt values, per-byte CPU/boot/DMA write priority, reset retention
and pre-edge read data. No state, transfer or instruction cycle is added.
The measured resource and clock trade-off is recorded in the verification
comparison; the policy does not establish a board clock or an outcome for
other device families or future memories added to the engine hierarchy.

## Simulation host timing

The ISPY socket harnesses use a monotonic processor-cycle counter and a nominal
processor frequency to enforce host read deadlines. Reset clocks advance this
counter. `tb/ispy_read_protocol.h` owns the shared deadline and output queue
for single-node, two-node and parameterised network harnesses. The harness
captures and acknowledges link output bytes, then retains them until a
negotiated host read requests them. One deadline covers the requested count;
bytes beyond that count or after its deadline remain available to a later read.
Every read ends with a completion or expiry reply.

Wall-clock execution speed does not set semantic expiry. The C host adapter
uses a separate monotonic wall watchdog for a stalled or broken socket
exchange. See [Verification](../verification.md) for protocol fields, nominal
clock settings and watchdog configuration.

## Current audited timing coverage

The following summary covers implemented control paths. Final external
validation passes full TVS1 and the 33-case ISPY matrix. Costs run from
final-opcode acceptance to first successor-byte acceptance, including refill
and excluding prefixes.

| Internal-RAM operation | Accurate basic clocks |
|------------------------|-----------------------|
| J | 3 |
| CJ taken / not taken | 4 / 2 |
| CALL / RET / GCALL | 7 / 5 / 4 |
| LEND continuing / exiting | 10 / 5 |

Final-opcode and direct-target byte alignments are covered. The accurate
NFIX/J loop takes four clocks per iteration, including a prefix crossing a
word boundary. Cold instruction-fetch waits are separate. CALL/LEND and safe
activation mechanisms are described in the [timing assessment](timing-history.md#activation-and-control-flow-improvements); this table does not broaden their
internal-memory timing claim to routed external accesses.

The scheduler contract below defines recovered priority and queue budgets;
paths outside that contract still need separate reference reconciliation.
Additional targeted coverage for records crossing an internal/reserved or
internal/external boundary and later CALL reset edges would strengthen the
audit; these coverage gaps are not observed defects. Whole-processor cycle
accuracy and a universal physical Event bound remain unvalidated.


Memory completion uses the pending transfer's latched address and read/write
type. Request routing still uses the candidate address. The external-memory
arbiter returns ready only to its latched owner, so an idle backend response
cannot acknowledge a fresh ungranted request. These changes separate request
selection from completion and remove the virtual-timer/prefetch dependency
cycle found by the flattened FPGA check. They add no state or transfer cycle;
the native backend retains its two-edge request/response protocol.

Foreground completion data also uses the pending transfer's registered source
classification. A private asynchronous read-only port observes the same
20-word core register bank, addressed by `mem_xaddr` or the explicit scheduler
fast-read address. The original CPU/engine ports, writes, byte priority and
retained storage are unchanged. Coupled fast loads retain their existing data
overrides. StFetch and speculative capture/adoption retain the original live
data view, including unusual direct-core boot-control combinations. This
separates data routing without adding a pipeline or memory-handshake cycle.

A direct scheduler restore read selects the bank when reset is inactive and
the memory sequencer is idle. Restore reads `SaveBase` and at most nine
following words. Every value of the four-bit save counter also addresses this
bank. Save writes still wait for an armed routed write to drain and a pending
link command to complete.

`StSnp` passes the normal instruction step gate before entering restore.
That edge clears the routed write flag, or retains it if a prefetch is active
and the flag is already clear. A completing link command clears its pending
flag on the same edge. The restore states arm no writes and issue no commands,
so both flags stay clear through any stall. Simulation checks these
invariants and the bank addresses. The selectors use the original decode
and arbitration for unknown simulation inputs.

The fixed core-register window accepts every byte address from
`0x80000020` through `0x8000006f`, including unaligned accesses. Its binary
decoder checks the fixed high address prefix and the low window bits rather
than subtracting the base. The link-page decoder, user-RAM bounds and all
five consuming qualifications remain unchanged. This function is independent
of `INT_RAM_WORDS`; it adds no state, port or memory/instruction cycle.

For a simulation address containing any X or Z, the decoder evaluates the
exact original unsigned subtraction/comparison. The fallback is excluded
from hardware by both the synthesis pragma and SYNTHESIS guard. Unknown
low bits retain the original comparator's behaviour even though binary
bits 1:0 do not affect membership. Bounded function verification is separate
from full-core functional qualification and physical timing evidence.

An idle `!mem_rdone` does not prove foreground ownership: a prefetch can
complete with both busy and rdone clear. Other architectural consumers use a
busy transaction, a captured word or an explicit fast-read path; `arch_start`
blocks an unowned `rd_act` until its request edge. The original live
link-register input remains available to request and fetch paths;
architectural completion uses the dedicated view below.

The engine also exposes a private asynchronous link-bank completion view.
`cpu_eng_completion_hc_o` carries `mem_xaddr[4:2]` from the core;
`t425_top` connects it to `link_engine.completion_hc_i` and returns
`completion_rdata_o` to `cpu_eng_completion_rdata_i`. Architectural link-page
completion uses this data. The live CPU register index and read value still
serve the original request and fetch paths. Direct-core protocol fixtures
connect both data inputs to their existing synthetic endpoint; standalone
engine fixtures explicitly bind the unused tap.

Both views read the same eight words before a simultaneous write. The
original per-byte CPU, boot and DMA arbitration, initial MinInt contents,
writes during reset and subsequent updated values remain unchanged. The
new view adds no request, state or transfer cycle. An earlier Cyclone V fit
replicated the bank into four additional M10Ks. The current Quartus logic-bank
policy described under [link ownership](#link-commands-and-ownership) prevents
that tiny-bank RAM inference. The [mapping record](../verification/fpga-history.md#quartus-tiny-link-bank-mapping)
separates the earlier cost from the subsequent implementation.


Fetch suppression requires a matching outstanding speculative transfer or a
valid buffered word. Branch and sequential wait markers can survive the
invalidation of their word during engine activity; a marker alone cannot
suppress the demand read. Fetch waits for a matching outstanding transfer
through additional memory wait states, even after its original marker clears.
If the speculative word was discarded, the core reads the target again before
decoding it. Clean branch timing remains unchanged.

## Scheduler priority and queue timing contract

Accurate mode uses the following path-specific timing contract for clean
internal-RAM
scheduler opcodes without due timer/link requests or suspended MOVE/IO/timer
walk context. Prefixes are excluded. Occupancy starts at accepted final opcode
and ends at the first accepted successor **byte**, including target refill.
Native mode retains its accelerated sequencing.

| Clean path | Accurate contract clocks |
|------------|--------------------------|
| RUNP high caller enqueueing high, empty / nonempty | 8 / 9 |
| RUNP low caller enqueueing low, empty / nonempty | 9 / 10 |
| RUNP high caller enqueueing low, empty / nonempty | 8 / 9 |
| STARTP high-priority enqueue, empty / nonempty | 10 / 11 |
| STARTP low-priority enqueue, empty / nonempty | 11 / 12 |
| RUNP low to high, active / idle context | 18 / 10 |
| RUNP low to low idle / STARTP low idle | 8 / 10 |
| STOPP own queue, singleton / multiple | 10 / 11 |
| ENDP nonlast own queue, singleton / multiple | 11 / 12 |
| STOPP high restoring low / ENDP nonlast high restoring low | 18 / 19 |
| ENDP last, either priority | 7 |
| STOPP high with saved NotProcess, low queue singleton / multiple | 14 / 15 |
| ENDP nonlast with saved NotProcess, low queue singleton / multiple | 15 / 16 |

These budgets are inferred from recovered T425 Rev C control paths, checked
against raw ROM branches and calibrated with published internal-memory control
costs. They are not silicon timing captures. The RTL contains no ROM words.
An internal read/write is an action within its microword, not another clock;
the final Next flag is not a separate clock. A late Iptr change needs one
refill clock, while an early change can overlap the remaining restore tail.

Published Table 11.18 lists ENDP as 13 without queue-subcase detail. Recovered
Rev C clean nonlast own-queue paths instead give 11/12, and last gives 7.
The implementation follows the stated recovered-path contract; it does not
claim an independently measured correction to the published table. Preserve
both readings and the calibration discrepancy when documenting timing changes.

Empty-queue STOPP/ENDP enters idle, so there is no finite successor-byte
budget. Count entry into the first idle state separately: low STOPP 3, low
nonlast ENDP 4, high saved-NotProcess STOPP 7 and nonlast ENDP 8 clocks.
Including the first executed idle iteration adds one. NotProcess execution
fixtures are synthetic branch coverage, not ordinary running programs.

The core defers each opcode commit until the selected budget and successor
refill are ready. The coupled internal RAM port reads queue links and ENDP
records on consecutive edges; native and unsupported addresses retain routed
access. Reset clears pending timing and suppresses new direct memory strobes.
STARTP/ENDP retain their existing Analyse eligibility: an early request commits
and halts before dispatch; a later request completes an already-started atomic
dispatch and preserves the initiating instruction context.

Asynchronous Event/timer/link callers have separate activation/save entry
paths; RUNP's 18 clocks is not a shared interrupt latency budget. MOVE/IO and
resumable timer continuations require additional branch-specific cursor, memory
and engine work. Supported bounded checkpoints are described below. External
waits and physical input synchronisation remain separate; complete ISA cycle
accuracy and a universal Event bound are not established.

## Bounded scheduler continuation checkpoints

Accurate mode times the initial continuation checkpoint separately
from clean successor-byte occupancy. For an inclusive N-execution checkpoint,
execution occurs at accepted-relative offset D(N-1); a clean N-clock successor
budget instead ends at D(N). Do not combine these metrics.

| Resumed path | STOPP inclusive execution | ENDP nonlast inclusive execution |
|--------------|---------------------------|----------------------------------|
| Stock 1D MOVE entry | 20 (D19) | 21 (D20) |
| First MOVE source read | 21 (D20) | 22 (D21) |
| TimeIns first middle TLink read | 21 (D20) | 22 (D21) |
| TimeDel first middle TLink read | 20 (D19) | 21 (D20) |

Eligibility is narrow: stock 1D MOVE has exactly the Move flag, allowing Error
and HaltOnError, with internal first source/destination accesses. Real-time
timer resume requires the private saved bank, matching workspace descriptor
and internal cursor. IO, 2D, mixed flags and external fallbacks retain their
existing sequencing without these timing claims. Native timing stays unchanged.

`StSchedResumePad` emits the deferred high scheduler opcode
record once before low cursor work. Original low trace identity, restored
public SaveBase.Iptr and ordered writes remain authoritative. Padding covers
only this initial checkpoint, not the whole MOVE or timer walk. Reset discards
the continuation and pending opcode; an eligible Analyse request commits its
original END record and halts before a resumed memory request. These inferred
reference budgets do not establish a universal latency bound or whole-ISA
cycle accuracy.

## Debugger context exchange and timing

`break` exchanges the current workspace and next-byte instruction pointer
with MemStart words zero/one at high priority, or two/three at low priority.
It preserves A, B, C and the running priority. Enabled `j 0` performs the
same exchange; `break` remains active when J0 breaking is disabled.
[Inmos (1989)](../reference.md#inmos-debug), section 5, defines these effects.

For internal breakpoint banks, accurate mode uses the existing direct RAM
write port for the two exchange writes. The reads retain their ready
handshakes. From acceptance of the final opcode byte to acceptance of the
next target byte, `break` occupies 9 clocks at high priority and 11 at low
priority; enabled `j 0` occupies 11 and 13 respectively. These counts include
internal target refill and exclude separately accepted prefixes. They apply to
clean internal instruction/target fetches without interfering traffic or
memory waits; external fetch timing is outside this qualification.
They implement [Inmos (1989)](../reference.md#inmos-debug), section 4, and
[SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), table 11.20.
With accurate instruction timing disabled, exchange writes retain their routed
sequence. Timer-source selection remains independent.

In accurate mode, `testj0break` takes 2 execution clocks and each timer-enable
instruction takes 6. Timer enable becomes visible when its instruction
commits. Clear/set J0 and timer-disable instructions retain one execution
clock. Sequential instruction refill and prefixes are separate from these
execution counts.

## Debug halt and independent link service

Analyse halts at the next descheduling point, including a blocking `in`.
Its assertion prevents the link engine from admitting another output data
read. An already issued memory request completes, and an offered output byte
remains stable until ACK. Input transfers continue. HaltOnError leaves both
input and output transfers able to finish. `t425_top` supplies autonomous
engine steps while the CPU is halted; pending completions cannot resume CPU
execution. These contracts follow
[SGS-Thomson Microelectronics (1996a)](../reference.md#inmos-t425), sections
3.8 and 3.9.

Error halt retains the workspace descriptor and an instruction pointer two
bytes beyond the Error-setting opcode for subsequent Analyse bootstrap A/B.
Prefixed instructions use their final opcode byte as the base. Analyse
snapshots after branches and process changes follow the qualified
[control-flow policy](../reference-errata.md#analyse-instruction-pointer-snapshots-after-control-flow).
The golden model's `debug_stopped` distinguishes architectural stop from
scheduler idle: repeated steps can drain transport, but cannot service CPU
timers, schedule a process or emit another instruction. Reset and `start`
clear this stop latch.

Timer-disable instructions gate interrupt delivery independently for high and
low queues; they leave the timer clocks running and retain pending waiters.
Enabling one queue releases its due process without enabling the other queue.
