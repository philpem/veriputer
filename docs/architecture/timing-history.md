# Historical timing assessment

These are historical, source-specific measurements. They do not qualify the
current checkout or a different configuration. Local experiment archives were
retired; use fresh source snapshots and tool runs for new measurements.

## Historical control-flow and scheduler timing assessment

A fresh internal-RAM assessment at revision `4cc22cc` measured both timing
modes. The table below counts clocks from acceptance of the final opcode byte
until acceptance of the first successor byte, excluding the successor's
execution edge. Prefixes are measured separately and cost one accepted decode
edge each. This includes target refill, whereas the architectural trace may
commit before refill finishes. Datasheet section 11.1.3 defines basic operation
costs plus one clock per prefix; it does not define our trace commit point.

| Control operation | Baseline clocks to successor byte | T425 basic clocks |
|---|---:|---:|
| J | 2 | 3 |
| CJ taken | 2 | 4 |
| CJ not taken | 1; 3 at instruction-word end | 2 |
| CALL | 11 | 7 |
| RET | 5 | 5 |
| GCALL | 2 | 4 |
| LEND continuing | 13 | 10 |
| LEND exiting | 8 | 5 |

The measurements cover all final-opcode byte alignments and all direct-transfer
target byte alignments. At that revision, accurate mode left these paths
unchanged. These are historical measurements; use the tracked control-timing
tests to check the current contract.

At that revision, J, CJ and GCALL needed accurate-mode overhead with explicit
successor-fetch accounting. RET already matched the basic cost when its target
fetch is counted; padding its three-clock trace latency to five would add
unnecessary delay. CALL needed an optimisation: four routed stack writes
consume two edges each, then demand target fetch consumes another two. Fast
internal-RAM writes and overlapping target fetch were candidates. The physical
fetch port is separate, but the shared `mem_busy` sequencer still serialises
routed accesses; adding CALL to branch prefetch alone does not solve this.
Stack/code aliasing, fetch invalidation and engine ownership must remain
correct.

LEND had avoidable routed-memory overhead and refetched even a sequential
same-word successor on exit. The recommendation was to optimise its count/index
accesses and successor handling before adding accurate-mode overhead. Prefix
word-boundary refill also needs its own throughput checks: accepted prefix cost
alone does not account for refill bubbles.

### Historical scheduler measurements

The scheduler assessment uses controlled initial queue/save registers, internal
code and workspaces, no transport traffic, and external-timer mode. These are
deterministic isolated measurements, rather than end-to-end workload timings.
At that revision, both accurate-mode settings gave the same scheduling costs.
Using the same final-opcode-to-next-byte metric:

| Scheduler path | Baseline clocks | T425 basic instruction clocks |
|---|---:|---:|
| STOPP, one / two queued low processes | 9 / 11 | 11 |
| STOPP, high process restoring saved low context | 18 | 11 |
| RUNP, low process starting high process | 18 | 10 |
| RUNP, enqueue at current priority, empty / nonempty queue | 1 / 2 | 10 |
| STARTP, enqueue child | 3 | 12 |
| ENDP, count greater than one, one queued successor | 11 | 13 |
| ENDP, last process continuing parent | 7 | 13 |

The reference column is the basic instruction table, not a separately published
cost for every queue/save subcase. Prefixes remain additional clocks. Queue
length and priority make blanket padding inappropriate: some paths already
exceed the reference while enqueue paths finish much earlier.

At that revision, an already armed high-priority Event waiter reached its first
handler byte 23 elapsed clocks after a synchronous request at a clean
instruction boundary. A request immediately after accurate DIV started took 61
clocks; SHL by 32 takes 56. Datasheet section 6 specifies typical Event latency
of 19 and maximum 58 processor clocks with internal accesses. The isolated DIV
result therefore identified a timing gap for repair. The harness bypasses
physical pin synchronisation and does not certify pin-level timing or bound
engine traffic. It records first accepted handler byte, separately from the
earlier EventAck.

The assessment recommended reducing save/restore and activation overhead in
`StSaveW`, `StSnpRstN` and `StActR`. At that revision, saved registers used
routed low-page transfers; queue links and saved Iptr used routed memory. The
subsequent repairs below introduced faster register-bank transfers and safe
internal-RAM access before assigning overhead to enqueue, stop and end paths.
They preserve atomic instruction completion, MOVE checkpoints,
Error/HaltOnError state, queue order and invisible scheduler switches.

External timer clocks already advance through instruction and scheduler waits.
Existing tests confirm timer rate, workload-independent low-priority time
slices, and correct instruction-prefix adoption when an Event diverts decode.
The assessment found timing improvements to make, without demonstrating a new
functional scheduling failure. Long serial shifts still execute the full count;
these isolated Event samples do not establish a universal interrupt bound.
The tracked scheduler timing tests check the current implementation.

The assessment identified two further paths addressed by subsequent repairs. At
that revision, StEngPump ran transport work to quiescence before timer/Event
arbitration; sustained traffic was excluded from these measurements. Timer
insertion (StInsT/StInsC) and deletion (StDistD1) walked linked lists without
high-priority service checkpoints. The [Brüstle (n.d.)](../reference.md#inmos-microcode) main loop services high
requests between InsertMiddleStep/DeleteMiddleStep iterations. Reproducing that
behaviour required a resumable timer-walk context to preserve the cursor.
Queue-length-sensitive latency tests should distinguish this reference
difference from unavoidable memory wait states.

### Register-bank save and restore

Scheduler register transfers now use the existing core-bank CPU port directly
when no routed transaction or armed write owns it. StSaveW writes one saved
slot per processor clock; StSnpRst/StSnpRstN consume combinational bank reads.
Other transactions retain their routed sequencing. In `core_regs`, an engine
write wins a same-byte CPU collision; unselected byte lanes retain their
CPU updates. There is no simulation preload port. Each save retains its architectural write
metadata; scheduler switches emit no instruction record.

This reduces the isolated accurate-mode Event response after DIV from 61 to 54
clocks, after MUL from 60 to 53, after SHL32 from 56 to 49, and during the
aligned MOVE16 sample from 35 to 24. Low-to-high RUNP occupancy falls from 18
to 11 and interrupted-low restore from 18 to 12. These measurements exclude
physical Event synchronisation and transport traffic. Independent tests check
arithmetic results before preemption, saved continuation/registers/flags, MOVE
cursors, queue sizes 0/1/2, restore with zero registers, and reset during save.
A universal Event response bound is still not claimed.

### Resumable timer walks

In real-time mode (`SELF_TICK=0`), low-priority timer insertion and deletion
now permit high-priority service after an unsuccessful queue comparison. Final
linking/unlinking and deadline rearming complete atomically. These are the
InsertMiddleStep/DeleteMiddleStep boundaries of [Brüstle (n.d.)](../reference.md#inmos-microcode). A/B/C and
TimeIns/TimeDel publish the reference cursor; DIST has already cleared A at
that boundary. The standard six save words preserve those registers, flags and
successor Iptr. A private suspended-low frontend bank preserves the initiating
instruction's trace metadata while high timer operations use the live scratch
registers. Restore resumes the walk before fetching another instruction, and
completion emits the original timer instruction once.

Writes from the unfinished low instruction can therefore precede high-process
commits in real-time mode. The write channel remains ordered and each completed
instruction gets one record. `SELF_TICK=1` retains atomic timer operations and
the deterministic instruction-level golden trace grouping. Real-time fixtures
use ordinary memory sequencing and check actual interleaving independently.
Reset clears the private continuation, and resumed fetch invalidates cached
instruction words in case the high process changed code. Normal high/low timer
queues are separate; arbitrary writes into another process's queue do not
provide an additional cursor-consistency guarantee.

A high task's edit to public SaveBase.Iptr remains authoritative on timer
resume. The private bank preserves original trace identity, while completion
uses the restored successor for the low workspace Iptr and subsequent fetch.
This is checked with a redirected continuation whose prefixes cross a word
boundary, alongside unchanged-successor cases.

### Bounded transport service


Real-time transport pumping now alternates bounded bursts with CPU work.
A burst issues at most four registered transport steps, and a pending high
request stops further issue immediately. The core then waits for the current
complete DMA pass to retire before granting one instruction or copy checkpoint.
The credit survives prefix decoding and scheduler service so a newly activated
high task can execute while a long low-priority transfer is still actionable.
The next CPU boundary permits another burst. Idle and MOVE/copy pumping use
the same retirement rule. Virtual mode retains drain-to-quiescence ordering.

link_engine exports `dma_idle_o`; the core requires both DMA idle and the old
registered step pulse low before yielding. This prevents a same-edge launch
from being overlooked and never cancels a held memory request. The four-step
quantum is an arbitration policy, not a claimed Inmos microcode count. External
memory response time and physical Event synchronisation remain separate. A
sustained low-priority TX/RX fixture checks ordered 256-byte transfers, handler
progress before completion, stable outstanding requests and reset. With an
Event raised just after accurate DIV starts under this traffic, the first
handler marker arrives after 56 synchronous processor clocks.

### Activation and control-flow improvements


The final register-save edge can also read a new process's internal-RAM Iptr
on the existing user-memory port. Activation consumes that synchronous response
instead of issuing a second routed read. STOPP and active STOPERR write an
internal workspace Iptr in decode. Busy ports, engine activity, reserved
addresses and external addresses retain routed access. Reset discards the
activation response and blocks the fast store; stores still invalidate cached
instruction words and report their architectural writes.

Before the queue-path timing repair, these changes reduced low-to-high RUNP
occupancy to 10 clocks and high STOPP restoring low context to 11. Native
mode retains those accelerated paths. The earlier isolated Event responses were
53 clocks after DIV, 52 after MUL, 48 after SHL32 and 23 during MOVE16.
The [priority/queue contract](scheduling.md#scheduler-priority-and-queue-timing-contract) replaces those selected-path accurate costs
with recovered branch-specific budgets. Asynchronous Event service retains its
separate caller path.


Internal-RAM CALL now writes C, B, A and return Iptr on consecutive port-A
edges, preserving their write-trace order. Commit and ordinary target refill
bring basic occupancy to seven clocks. LEND uses synchronous count/index
accesses through the same port; accurate mode gives ten clocks on continuation
and five on exit, including successor fetch. Native mode retains its faster
execution. The entire record must be user RAM; reserved or external records
use routed access. After selecting a fast path, its memory update finishes
atomically before boundary service. All fast control stores invalidate cached
instruction words and prefetches on an address match.


Accurate direct-control timing now includes target refill: J takes three basic
clocks, CJ takes four when taken and two when not taken, and GCALL takes four.
RET remains five. Delayed branch commit keeps its register result and trace
record together. A completed prefix prefetch can be adopted on its ready edge;
the two-byte NFIX/J loop takes four clocks in accurate mode, including its
word-crossing placement. Native mode retains faster branch execution. These
are isolated internal-RAM costs; externally stalled fetches add latency.
