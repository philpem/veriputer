# TVS2 memory and register qualification

TVS2 integration and corrections are on `work/tvs2-qualification`. The current
production lifecycle passes all 690 snapshots for both T425C and T805G integer
references, comparing every byte of each 512-byte dump. FPU implementation
remains a separate planned phase.
The [runner instructions](../verification.md#external-tvs2-memory-snapshots)
explain how to reproduce the comparison with an external suite.

Required code gates pass: `make smoke` (169 tests), `make test` (588 tests) and
`make synth-check` (all required profiles). Strict MkDocs and diff checks pass.
Warm-reset fixtures verify retained context alongside their existing startup-hold,
SRAM, prefetch, configuration-scan and cancelled-write assertions.

## Evidence and scope

The available TVS2 package contains 348 32-bit boot streams: 347 named tests
and one recovery helper. Both reference sets contain 690 files of 512 bytes.
Four HaltOnError tests have only zero-prefill results; other tests have zero
and FF variants. The two reference sets differ only in the two LDDEVID
snapshots. T425C records identity 2; T805G records identity 16. Changing the
identity parameter does not create a T805 processor profile or an FPU.

| Run | Exact matches | Remaining mismatches |
|---|---:|---:|
| Initial T425C baseline | 406/690 | 284 |
| Pre-lifecycle corrected T425C, identity 2 | 678/690 | 12 |
| Pre-lifecycle T805G integer comparison, identity 16 | 678/690 | 12 |
| Production ordered T425C, identity 2 | **690/690** | **0** |
| Production ordered T805G integer comparison, identity 16 | **690/690** | **0** |

All comparisons retain every byte, including reserved low-page and discarded
register values. All 690 snapshot variants in each production run completed with valid transport
metadata and exactly 512-byte dumps. Both persistent sessions used 18,096,781
simulated clocks, including four 0.2-second recovery waits at 20 MHz. The [tracked qualification metadata](tvs2-qualification.json)
records source, executable and manifest hashes, an aggregate program/reference
inventory hash, parameters and each remaining first mismatch. It contains no
downloaded suite payload. These results apply to that recorded tree and corpus;
new commits do not inherit a pass merely because these counts remain published.

The current XWORD implementation also passed the complete TVS1 T425A XWORD
case: 40,960 input records. Full TVS1 release qualification is a separate gate;
this focused run does not replace the older full-suite evidence.

## Corrections and compatibility policies

The T414 high-level microcode and the instruction descriptions provide the
live-register contract. TVS2 additionally exposes discarded values and raw
status representations. Keep those observations qualified as silicon
compatibility policies, rather than extending the defined instruction domain.

| Operation | Adopted behaviour | Tracked discriminating tests |
|---|---|---|
| Scalar MOVE | For positive count, B/C independently advance by `(count - 1 + (pointer & 3)) & ~3`; A retains count. Private copy cursors and checkpoints are unchanged | `tests/test_tvs2_move_golden.py`, existing `tests/test_move_wakes.py` |
| STNL | A/B both receive old C; memory still receives old B | `tests/test_tvs2_register_tails.py` |
| SB | A receives old C, B receives the byte address, C becomes zero; only selected byte is written | `tests/test_tvs2_register_tails.py` |
| Ready ALTWT | Retain A/B/C | `tests/test_tvs2_register_tails.py` |
| XWORD | When `B & A` is nonzero, fill with `B \| ~((2*A)-1)` | `tests/test_xword_golden.py`, `tests/test_tvs2_register_tails.py` |
| TESTLDS | Expose measured J0-enable pattern `0x7f800000` without aliasing internal scheduler flags | `tests/test_tvs2_register_tails.py` |
| START | Capture caller Iptr/Wdesc for bootstrap A/B; retain the appendix's preserved flags. Commit trace precedes handoff | `tests/test_tvs2_start.py`, `tests/test_debug_ops.py`, `tests/test_tvs2_transport.py` |

For MOVE, all 160 scalar programs and 320 reference snapshots discriminate the
pointer formula. Copy payloads already matched in the initial run; the 228
failing MOVE snapshots differed in dumped B/C. The suite contains no MOVE2D
programs. Timer and priority-parallel saved-register differences disappeared
after the STNL tail correction; no timer ordering repair was required.

For XWORD, the TVS1 corpus did not distinguish the earlier and revised fill
masks. TVS2 supplied a non-power-of-two bound `0x0c0b0a09` and value
`0x100f0e0d`, with result `0xf7efefef`. Both masks agree on the defined positive
power-of-two domain. This observation supports the chosen out-of-domain policy;
it does not specify all invalid inputs or all silicon revisions.

Sources: [Brüstle (n.d.)](../reference.md#inmos-t414-microcode), relevant store,
block-move and ALTWT procedures;
[Inmos (1988)](../reference.md#inmos-acwg), instruction stack contracts; and
[Harriman (1988)](../reference.md#harriman), section 6 for START. Reference
interpretations and limits are recorded in
[Source errata](../reference-errata.md#tvs2-register-and-bootstrap-observations).

## Startup-context mismatches in the isolated baseline

Ten isolated-baseline failures were `start0` through `start4`, each with zero and FF prefill.
Their programs store bootstrap A/B/C before initialising them. All five execute
`stl 1; stl 2; stl 3; start`; their different lengths come from nonexecuted
trailing data. They test initial register transfer and loaded-image/workspace
alignment:

| Cases | Image bytes | Initial Wptr | Dump offsets from MinInt |
|---|---:|---|---|
| START0, zero/FF | 6 | `0x80000078` | `0x7c`, `0x80`, `0x84` |
| START1, zero/FF | 7 | `0x80000078` | `0x7c`, `0x80`, `0x84` |
| START2, zero/FF | 8 | `0x80000078` | `0x7c`, `0x80`, `0x84` |
| START3, zero/FF | 9 | `0x8000007c` | `0x80`, `0x84`, `0x88` |
| START4, zero/FF | 10 | `0x8000007c` | `0x80`, `0x84`, `0x88` |

The captured first START0 result has A=`0x80000080`; later captures have A=`0x80000076`.
The immediately preceding alphabetic program, SHR3, executes START with next
Iptr `0x80000080`. START0 and all following START variants execute START with
next Iptr `0x80000076`. This supports retained predecessor Iptr context for A.
The later [loader and ROM audit](#start-lifecycle-resolution) explains B using the
verified published loader's reset sequence; independent power-on register contents
remain unspecified. The earlier baseline used an independent simulator per
snapshot and initialised ordinary-reset A/B to zero.

The primary cold/link-boot contract specifies MemStart entry, low priority and
a workspace above the loaded image, but does not assign cold A/B constants.
Table 3.3 describes registers after Analyse, so it cannot establish ordinary
cold-reset A/B. Link boot is the correct entry mode for these tests. The published
host loader resets before each ordinary load; the original capture binary is not
available for identity verification. Cold power-on,
ordinary external reset and START reentry need separate interpretation.

The other two failures are `clrhalterr0_0` and `clrhalterr1_0`. Both test that
execution continues after Error when HaltOnError is clear; both reach workspace
slot 2 equal to four, as expected. Their initial image lengths are 39 and 41
bytes, with Wptr `0x80000098` and `0x8000009c`. `ajw 5` produces exactly the
caller descriptors observed in the mismatches. The recovery helper executes
`call 0; start` and records A/B/C at offsets `0x80`, `0x84`, `0x88`.
Their recovered A values now match; B is the caller workspace descriptor (`0x800000ad` or
`0x800000b1`), while references contain `0x80000071`. The original command file
boots a recovery helper, but does not establish its host tool's complete
reset/probe sequence. The supplied directory initially provided no host tools;
the published author binaries were subsequently found and inspected below.
Original host-tool source and capture logs remain unavailable. Analyse/reset
matches both halted SETHALTERR references; plain loader Reset captures the same
stopped Iptr/Wdesc while clearing flags.

The optional C++ `--predecessor-program` / `--predecessor-fill` diagnostic runs
an actual predecessor prefill/load/START/peek sequence before the target,
without introducing register constants or consulting expected output. The
normal runner does not select it automatically. Original tests verify that it
retains the actual predecessor context. Predecessor replay alone does not yet
reconcile the B lifecycle or establish the complete historical loader sequence.

### START microcode trace

START itself re-enters bootstrap. The following symbolic trace uses `P` for the
caller's next Iptr and `W` for its workspace descriptor. Microaddresses are
hexadecimal. It follows [Crate (n.d.-b)](../reference.md#crate-t425-decoded),
cross-checked against the locally fetched T425C ROM; the downloaded listing and
ROM are reference inputs, not implementation code.

| Microaddress | Register transfer or branch |
|---|---|
| `START`, optionally `BD` | Prepare status, then enter `BC`; flag interpretation remains qualified |
| `BC` | B := Wdesc, hence B = W |
| `87` | A := Iptr, hence A = P |
| `2C1` | Live Wdesc := `0x80000071`; select ROM or link boot |
| `90`, `91`, `2D3`, `69` | Poll links; C identifies the selected input |
| `6B`, `2D2`, `2D1`, `2D7`, `80`, `68`, `6A` | Receive and dispatch the control byte |
| `2B9` during Peek/Poke | Temporarily replace A with service data |
| `2CE` at service completion | Return through `87`, restoring A = P and retaining B = W |
| `8A` after program input | Iptr := `0x80000070` |
| `2DE` | Install first-free workspace at low priority, then execute the loaded program |

The branch paths, including polling and service loops, are:

```text
START -> [BD] -> BC -> 87 -> 2C1
link poll: 90 -> 91 -> 2D3
  not ready: 69 -> 91 or 90
  ready: 6B -> 2D2 -> 2D1 -> 2D7 -> 80 -> 68 -> 6A
  wait: 68 -> 68

control 0 (Poke): 6E -> 2D0
control 1 (Peek): 6F -> 84 -> 2D0
  service: 2D0 -> 2CF -> 2B9 -> 89 -> 8B -> 2CE
  wait: 89 -> 89
  more service data: 2CE -> 86 -> 2CF
  finished: 2CE -> 87 -> 2C1 -> link poll

control >1 (program): 6F -> 85 -> 2C6 -> 2C0 -> 88 -> 8A
  wait: 88 -> 88
  completion: 8A -> 2E4 -> 2E1 -> 2DE -> Next
```

Only `BC` explicitly writes B in this reachable bootstrap graph. The services
return through `87`, skipping `BC`; program completion also retains B. Thus an
uninterrupted START, Peek/Poke and program-load sequence predicts B = W, even
though the live bootstrap Wdesc is `0x80000071`. No intermediate instruction
dispatch (`Next`) occurs before `2DE`.

Actual predecessor replay agrees with this prediction. SHR3/FF followed by
START0/zero captures A=`0x80000080`, B=`0x800000a9`, C=`0x80000010`; START0/zero
followed by START0/FF captures A=`0x80000076`, B=`0x80000079`, C=`0x80000010`.
Each 512-byte result differs from its reference in one byte of the B word:
`0xa9` or `0x79` versus `0x71`. The other 511 bytes match.

Entering `BC` again while the live bootstrap Wdesc is `0x80000071` would copy
that value into B. This conditional transfer explains the reference value but
is not a branch taken by the recovered service path. However,
[Harriman (1988)](../reference.md#harriman), section 2 explicitly states that the
Reset pin injects START into the microcode ROM and holds its first microword
until release (with an additional hold for Analyse). Thus Reset supplies a
documented route back through `BC`. Earlier investigation notes overstated the
uncertainty about the reset entry point. Whether the historical loader asserts
Reset before each load was still unverified at this point; the later
[published-loader audit](#start-lifecycle-resolution) confirms that behaviour.

### Likely causes of the START deviations

The command file runs zero and FF variants consecutively, with poke, load and
peek calls for each variant. It initialises the board once before the loop and
contains no explicit per-case reset command. Its loader may nevertheless pulse
Reset internally. Sequential execution and a hardware Reset between loads are
compatible: a Reset-induced START can capture retained processor context.
An independent power-on simulation with zero A/B does not reproduce that context.

The START programs save their incoming registers before executing START. Their
snapshots therefore expose the preceding bootstrap history; their own START
affects the next load. Independent runs have A = B = 0, whereas the references
expect predecessor Iptr in A and bootstrap Wdesc in B. C and the memory locations
of all three saved registers match, including the alignment change at START3.

| Possible cause | Assessment and discriminating evidence |
|---|---|
| Fresh simulator for every case loses predecessor context | Explains the A mismatch. Actual sequential replay recovers A in the first two START captures |
| Loader asserts ordinary Reset while already in bootstrap | Strongest explanation for B. Reset enters START; `BC` can capture live Wdesc `0x80000071`, while `87` recaptures the retained Iptr |
| Loader uses Analyse/reset by default | Weaker: the script selects `-a` only for TESTPRANAL0; its saved result is one, while default TESTPRANAL1 saves zero |
| Missing hardware side effect or decoded-microcode interpretation | Still possible, but the recovered uninterrupted service path explicitly retains B; an additional effect needs independent evidence |
| Wrong dump alignment, link identity or corrupt reference bytes | Poor fit: C and dump positions match, both processor reference sets agree, and the remaining B value consistently denotes the bootstrap workspace |

The HaltOnError cases strengthen the ordinary-reset explanation. A halted
SETHALTERR program retains its process workspace, and the recovery reference
contains that descriptor. A CLRHALTERR program reaches START and waits with
bootstrap Wdesc `0x80000071`, which is what its recovery reference contains.
A common loader reset that captures the current context explains both outcomes.
This is an inference about the loader, not a verified capture of its pin activity.

The bounded experiment below distinguishes uninterrupted loading from ordinary
Reset and Analyse/reset after START, using two caller workspaces and recording
A/B/C plus TESTPRANAL. The pre-lifecycle RTL cleared A/B on ordinary external reset and
installed configured entry Iptr/Wdesc while waiting for link boot. Those policies
needed reconciliation with retained context and the documented bootstrap workspace
before the production lifecycle can match the verified host profile. The subsequent
binary/API and raw-ROM audits settle the implementation reading without inserting
expected register constants.

### Loader-reset experiment: leading hypothesis reproduced

The bounded comparison above is now complete. A temporary RTL copy retained
the caller's live Iptr and installed Wdesc `0x80000071` while waiting after START.
Reset during that wait copied the live Iptr/Wdesc into A/B. Program-load completion
then installed MemStart, the first-free workspace and link C before fetching.
The experiment used genuine Link0 prefill, predecessor load, START, peek, target
prefill, optional Reset/Analyse, target load and final peek transactions. Expected
files were read only after execution for comparison; no reference values were
used to initialise processor state.

| RTL used | Entry before the next load | Exact 512-byte matches |
|---|---|---:|
| Pre-lifecycle branch | Uninterrupted | 0/12; one byte differs in B in each case |
| Pre-lifecycle branch | Ordinary Reset | 0/12; A/B become zero |
| Pre-lifecycle branch | Analyse/reset | 0/12; held-context capture is missing |
| Isolated held-context prototype | Uninterrupted | 0/12; one byte differs in B in each case |
| Isolated held-context prototype | Ordinary Reset | **12/12** |
| Isolated held-context prototype | Analyse/reset | **12/12** |

All 72 external-case runs completed and returned exactly 512 bytes. The 36
prototype dumps gave identical comparison outcomes against the T805G reference
files, which are identical to T425C for these cases. This comparison concerns
the ten START snapshots and two CLRHALTERR recovery snapshots, not the full suite.
The [experiment metadata](tvs2-reset-experiment.json) records source and
executable hashes, temporary source patches, full-byte comparison outcomes and
original reproducer scripts. Downloaded program and reference payloads are excluded.

Six independent probes used caller workspace adjustments of minus eight and
plus eight words, giving descriptors `0x80000061` and `0x800000a1`. The probe
saved A/B/C, TESTLDS, TESTJ0BREAK and TESTPRANAL. Without Reset it retained the
different caller descriptors. Both reset modes captured bootstrap Wdesc
`0x80000071` and the different retained return addresses. Ordinary Reset cleared
Error, HaltOnError and J0 enable and returned TESTPRANAL zero; Analyse retained
the flags and returned TESTPRANAL one. Every probe checked that the first loaded
instruction executed at MemStart and that a complete dump was returned.

Two timing details mattered. The final Poke byte's link ACK precedes its RAM
write, so asserting Reset immediately after prefill can discard the last write.
The experiment drained 32 clocks before reset, sufficient for the recorded
internal-RAM profile. Also, retaining the caller cursor requires delaying the
first program fetch until count-load completion has adopted MemStart. The
prototype initially skipped the first instruction without that adoption edge;
the final recorded runs include the corrected ordering.

The leading explanation is therefore reproduced across every previously failing
snapshot: retained sequential state plus a loader reset while already in
bootstrap. A/B/C alone cannot distinguish ordinary Reset from Analyse/reset.
The command file's explicit `-a` option and TESTPRANAL results favour ordinary
Reset, but the historical loader's pin activity remains unverified.

The prototype remains isolated and is not production-ready. Its context marker
depends on Verilator initialisation, it covers only reset while waiting after
START, and it needs explicit treatment of real link boot versus simulation-only
boot entry. General reset during running or halted execution and ROM boot are
outside its evidence. At that experiment milestone, the production baseline
remained 678/690; the conditional prototype results did not establish production
qualification.

### START lifecycle resolution

The published loader does perform a subsystem Reset before each ordinary load.
[Brüstle (2022)](../reference.md#brustle-host-tools), `tboldr` version 1.1.0.0,
was run against an authored mock transport. An independent rerun reproduced:

```text
tboldr:    OpenLink -> ResetLink   -> WriteLink -> CloseLink
tboldr -a: OpenLink -> AnalyseLink -> WriteLink -> CloseLink
```

The download was an authored three-byte boot stream; no device was opened.
Peek/Poke without reset options made no ResetLink or AnalyseLink calls. The
manifest's initial `peek -r 0 -n 0` did call ResetLink and transferred no memory
data: `-r` is a switch, `0` is the address, and `-n 0` selects zero words.

ResetLink is not merely host-adapter initialisation. The original LINKUSB backend
was invoked with a synthetic context and mocked USB transport. It issued request
`0xB3` with values `0x0001`, `0x000f`, `0x000e`, `0x0000` for Link0. The author's
[hardware guide](../reference.md#brustle-linkusb), sections 2.3.1 and 4.2.4,
identifies external Reset assertion/release separately from the intervening
interface initialisation commands. Static disassembly independently agrees.

The no-Reset late-capture alternative is withdrawn. It mixed incompatible
abstraction states: the appendix's later B assignment with the ROM's earlier
temporary bootstrap workspace. Followed on its own, the appendix's link branch
leaves the caller workspace unchanged until `Breg := Wdesc`, then installs the
first-free workspace. The decoded implementation saves B before reusing Wdesc
for polling. Both descriptions therefore preserve caller B without another entry
through START; their internal ordering does not imply different observable B.

The expanded audit uses the explicit [column definitions](../reference.md#crate-t425-columns)
and raw feedback/condition fields, not just decoded text. All 36 reachable
microinstructions, including both boot-mode branches, were enumerated separately
for T425C and T805G. Only T425C `BC` and T805G `DC` enable B from Zbus. No reachable
instruction enables B from either slave register or shifts B. T425C's service
return is `86`/`87`, not `BC`. An earlier inferred control label was corrected:
bit 64 is B from A slave; bit 67 is A from B slave. The complete B-control audit
leaves the early-capture conclusion unchanged.

Combining the command-file order with the verified published-tool operations gives
the profile: sequential retained context, Poke prefill, quiescence,
loader Reset (or Analyse for `-a`), download, execution through START, then Peek.
Reset while already waiting captures bootstrap Wdesc `0x80000071`; Reset after a
stopped program captures its process descriptor. This explains all 12 snapshots
and the SETHALTERR/CLRHALTERR distinction consistently with both specifications.
Its application to the original capture release/backend is an inference supported
by those references, not an observed historical pin trace.

The [resolution evidence](tvs2-start-resolution.json) records pinned archive and
binary hashes, five asserted host-tool traces, the backend control trace and both
raw-ROM graphs. The transport mock source and accompanying runner notes are
maintained separately from the public qualification report. The inspected loader build is
26 September 2022; the exact executable/backend used for the original captures
was not supplied. The published release's behavior is verified, while historical
binary identity remains qualified. Production reset integration now follows
this published profile; full-suite results are reported separately above.

External reset takes priority over a pending START soft-reset pulse.
`tests/test_tvs2_start.py` and `tb/tb_start_reset.cpp` assert reset on the edge
immediately after START commits, then use a genuine bootstrap to probe retained
caller I/W in A/B and cleared status/J0 enable. The coincident external Reset
controls flag clearing while retaining the actual committed instruction context.

### Production implementation

The core distinguishes genuine Link bootstrap from the legacy simulation image
entry. While Reset is high it freezes live Iptr/Wdesc and leaves A/B unchanged;
release copies the retained context into A/B once, then installs polling Wdesc
`0x80000071`. START retains its caller pointer during polling. Count-load
completion installs MemStart and the image's first-free workspace before any
instruction fetch. A valid halt snapshot distinguishes Analyse/Error halt from
scheduler-empty STOPP idle, which has its own live descriptor.

`tests/test_boot_reset_lifecycle.py` observes running, Analyse-stopped and
bootstrap-polling reset contexts with different workspaces, held-reset stability,
release-only capture, flag differences and the first newly loaded opcode.
`tests/test_tvs2_transport.py` checks sequential loader reset and completion of
the final Poke write. The runner replays command-file order in one persistent
hardware session; filtered selections execute their preceding cases as recorded
preparation. Transport failures stop the session and mark later cases unexecuted.
Reference bytes never enter the hardware harness.

Raw TESTSTS restoration of J0 status and decoded START reset/flag differences
remain separate reference qualification tasks. Matching TVS2 establishes the
recorded integer snapshot profile; it does not settle those unexercised paths or
complete T805/FPU support.

## Landing review corrections

The corrected runner protects inventoried inputs reached through directory
symlinks and checks every generated destination against the simulator executable
and resolved companion manifest before writing or removing files. Non-object JSON
cache manifests trigger rebuilding. Original regressions prove those input files
remain intact on rejection.

The opt-in golden bootstrap model uses genuine halt-snapshot validity independently
of TESTPRANAL reporting. Analyse bootstrap followed by STOPP therefore captures
live idle Iptr/Wdesc, while real Analyse/Error halts retain their saved context.
Production RTL is unchanged. Both fresh external runs still pass 690/690; the
[metadata](tvs2-qualification.json) records current runner/source fingerprints and
references the unchanged corpus hashes from the earlier production runs.
