# Phase 3 design input: the T414 process scheduler

This page records the reference semantics used for Phase 3: the scheduler,
ALT and timers. It extracts them from the T414 high-level microcode
([Brüstle (n.d.)](../reference.md#inmos-t414-microcode)); line numbers refer to the
published transcription. Phase 3 implemented
the golden model first, then the RTL, and checked both with trace diffs of
deterministic programs that run several processes. The microcode excerpts
describe the reference, including differences discussed below; they are not
a list of work still to do.

## 1. Workspace descriptor and link conventions

```
VAL Iptr.s IS -1 :  VAL Link.s IS -2 :  VAL State.s IS -3 :  VAL Pointer.s IS -3 :
VAL TLink.s IS -4 : VAL Time.s IS -5 :                                  (lines 27-32)
```

Word offsets **below** Wptr (bytes): Iptr at Wptr-4, forward Link at Wptr-8,
State/Pointer at Wptr-12, timer TLink at Wptr-16, Time at Wptr-20. Slot -3 is
dual-purpose: `State.s` holds the ALT wait state (`Enabling.p/Waiting.p/Ready.p`);
`Pointer.s` holds the data pointer for channel I/O waits.

Priority lives in **bit 0 of the workspace descriptor (WdescReg)**, not in Wptr
itself; Wptr is the descriptor masked:

```
PROC UpdateWdescReg(VAL INT NewWdescReg)      -- 472-477
  WdescReg := NewWdescReg
  Wptr     := WdescReg BITAND (-2)
  Priority := WdescReg BITAND 1
```

Every queue/switch op passes descriptors with the priority bit ORed in. This
microcode uses one priority bit (two levels); the `[2]` register arrays index
on it.

## 2. Queue and process operations

Enqueue appends at the **back**; `Fptr = NotProcess.p` means empty:

```
PROC Enqueue(VAL INT ProcPtr, INT Fptr, Bptr)                  -- 524-533
  IF
    Fptr = NotProcess.p
      Fptr := ProcPtr                    -- empty queue: new proc is front
    TRUE
      WIndexWord(Bptr, Link.s, ProcPtr)  -- else old tail's fwd link
  Bptr := ProcPtr                        -- and always the new back
```

Dequeue takes from the **front** and loads the descriptor (priority bit
included); one element left -> queue empty:

```
PROC Dequeue(VAL INT Level)                                    -- 535-544
  UpdateWdescReg(FptrReg[Level] BITOR Level)
  IF
    FptrReg[Level] = BptrReg[Level]
      FptrReg[Level] := NotProcess.p
    TRUE
      RIndexWord(FptrReg[Level], Link.s, FptrReg[Level])
```

Run has exactly three cases (machine priority x process priority):

```
PROC Run(VAL INT ProcDesc)                                     -- 560-586
  procPriority := ProcDesc BITAND 1
  procPtr      := ProcDesc BITAND (-2)
  IF
    Priority = 0 -- machine at high priority; queue the process
      Enqueue(procPtr, FptrReg[procPriority], BptrReg[procPriority])
    Priority = 1 -- machine at low priority
      IF
        procPriority = 0 -- high-priority process: execute it now
          SEQ
            SaveRegisters((StatusReg BITAND MoveBit) <> 0)
            UpdateWdescReg(ProcDesc)
            StatusReg := StatusReg BITAND (ErrorFlag BITOR HaltOnErrorBit)
            ActivateProcess()
        procPriority = 1 -- low-priority process: queue it
          IF
            Wptr = NotProcess.p        -- machine idle: take it directly
              SEQ
                UpdateWdescReg(ProcDesc)
                ActivateProcess()
            TRUE
              Enqueue(procPtr, FptrReg[1], BptrReg[1])
```

**Run never stores Iptr.s.** The caller must have written it
(`startp` does; `stopp`/`Wait` do). A running high-priority process is never
switched out for a lower one; a high-priority process arriving while the
machine is at low priority is an inline switch: save -> load descriptor ->
keep only `ErrorFlag|HaltOnErrorBit` in StatusReg -> ActivateProcess.

```
PROC ActivateProcess()  SEQ  Oreg := 0 ; RIndexWord(Wptr, Iptr.s, IptrReg)
```

```
o.startp -- start process                                      -- 1469-1474
  AtByte(IptrReg, Breg, temp)        -- start address = Iptr + Breg
  WIndexWord(Areg, Iptr.s, temp)     -- into the new workspace slot -1
  Run(Areg BITOR Priority)           -- Areg = Wptr, Breg = code offset
```

`runp` (1490-1491) is just `Run(Areg)` - Areg is a full descriptor (priority
in bit 0).

```
o.endp -- end process                                          -- 1476-1488
  RIndexWord(Areg, 1, temp)          -- count at Areg+4: {Iptr, count} record
  IF
    temp = 1
      SEQ                            -- last iteration: re-enter the loop body
        RIndexWord(Areg, 0, IptrReg)
        UpdateWdescReg(Areg BITOR Priority)
    TRUE
      SEQ
        WIndexWord(Areg, 1, temp-1)
        StatusReg := StatusReg BITOR GotoSNPBit   -- deschedule
```

```
o.stopp -- stop process                                        -- 1493-1496
  WIndexWord(Wptr, Iptr.s, IptrReg)
  StatusReg := StatusReg BITOR GotoSNPBit
```

`Wait()` (553-558) is the generic deschedule: `State.s := Waiting.p;
Iptr.s := IptrReg; StatusReg |= GotoSNPBit`. `ldpri` (1498-1502): `Areg :=
Priority`.

## 3. TimeSlice and its call sites

`TimeSlice()` is called from exactly two instructions: **`j`** (line 1169) and
**`lend`** (line 1253). Nothing else.

```
PROC TimeSlice()                                               -- 588-600
  IF
    Priority = 0
      SKIP                          -- high-priority processes are never timesliced
    SliceCount < 2
      SKIP
    TRUE
      SEQ
        WIndexWord(Wptr, Iptr.s, IptrReg)
        Enqueue(Wptr, FptrReg[1], BptrReg[1])   -- to the BACK of the low queue
        StatusReg := StatusReg BITOR GotoSNPBit -- next loop pass: StartNextProcess
```

`SliceCount` (line 221) is declared and tested but **never incremented** in
this file (`StartTimer()` is a SKIP stub, 771-773) - the counter/period is
timer-hardware detail outside the microcode. Only low-priority processes are
ever timesliced.

The project models the timer behaviour used by the later `pahihu/t4` emulator:
`update_time()` increments the counter once per 1024 high-priority ticks, and
a process deschedules at its next `j`/loop-continue `lend` once the counter
reaches 2. The golden (`tools/golden.py`) and the RTL
(`rtl/t425/core/t425_core.v`) both implement this, ticking the divider only while
a process is running (idle-loop ticks are transport-timing dependent and
invisible to the trace). The microcode above
reaches `TimeSlice()` from `lend` on **both** branches, whereas the emulator
calls it only on the loop-continue branch; the project follows the emulator.

## 4. Two-priority structure

Registers: `FptrReg[2]`/`BptrReg[2]` (223-224); `ClockReg[2]`, `TNextReg[2]`,
`TEnabled[2]`, `SliceCount` (218-221). Priority 0 = high, 1 = low.
A high-priority process can preempt a low-priority process in two ways:

- `Run()` switches processes inline when the machine is at Priority 1 and
  receives a priority-0 descriptor, from `startp`/`runp` or from
  `HandleChannelRequest`/`HandleTimerRequest` (see section 6).
- The main loop's guards 4/5 service high-priority events without testing
  the `completed` condition.

While a high-priority process runs (Priority=0), **the scheduler services no
low-priority events**: the main loop has no guard for them. `StartNextProcess`
(932-969) on completing a high-priority process: `Dequeue(0)` if queue 0 is
non-empty; else `RestoreRegisters()` to resume the interrupted low-priority
process; if there was none (`Wptr = NotProcess.p`) and queue 1 is non-empty ->
`Dequeue(1)`; if nothing at all -> SKIP (idle). When the last low-priority
process ends: `UpdateWdescReg(NotProcess.p BITOR 1)` (968) - the idle
descriptor.

`SaveRegisters`/`RestoreRegisters` (479-522) save/restore Wdesc, Iptr, A, B,
C, Status (+ Ereg iff MoveBit) at `SaveBase = #8000002C` slots 0-6
(`WdescIntSave=0 ... EregIntSave=6`), **skipped when
`WdescReg = NotProcess.p BITOR 1`** (nothing to resume).

## 5. Timer queues

The two queue-head words live **in memory**: `TPtrLoc RETYPES [Memory FROM 9
FOR 2]` (228); `TimerBase = #80000024` = MinInt+36, so `TPtr[0] @ 0x80000024`,
`TPtr[1] @ 0x80000028` (accessed as `RIndexWord(TimerBase, Priority, ...)`).
The queue is singly linked through `TLink.s` (Wptr-16) with the deadline in
`Time.s` (Wptr-20); `TLink` values: `TimeNotSet.p` (no guard), `TimeSet.p`
(fired/ready), else a queue link. `Later(T1,T2)` (429-435):
`laterFlag := ((T1-T2) restored to range) > 0` - a wrap-safe compare.

Insertion is **incremental**: one node tested/linked per main-loop slot,
continued while `TimeInsBit` is set (section 6). `InsertFirstStep` (709-721)
sets `TimeInsBit`, `State.s := Waiting.p`, `Time.s := time`,
`previous := &TPtr[Priority]`. `InsertTest` (682-700): `subsequent :=
*previous`; if `subsequent = NotProcess.p` **or** `Later(time,
subsequentTime)` is false (new deadline not later -> insert **before**) ->
`InsertFinalStep`; else `InsertMiddleStep` (702-707) sets `previous :=
&subsequent.TLink` and re-tests one node later. `InsertFinalStep` (667-680):

```
WIndexWord(previous, 0, Wptr)             -- link Wptr in before `subsequent`
WIndexWord(Wptr, TLink.s, subsequent)
WIndexWord(Wptr, Iptr.s, IptrReg)
RIndexWord(TimerBase, Priority, previous) -- ensure earliest time in TNextReg
RIndexWord(previous, Time.s, TNextReg[Priority])
TEnabled[Priority] := TRUE
StatusReg := StatusReg BITAND (BITNOT TimeInsBit)
StatusReg := StatusReg BITOR GotoSNPBit
```

Deletion (from `dist`) mirrors it: `DeleteFirstStep` (760-769) sets
`TimeDelBit`, `TEnabled[Priority] := FALSE`, `previous := TPtr[Priority]`;
`DeleteTest` (742-751): if `*previous = Wptr` -> `DeleteFinalStep` (723-740):
`*previous := Wptr.TLink; Wptr.TLink := TimeNotSet.p;` refresh
`TNextReg[Priority]` from the new head; else `DeleteMiddleStep` (753-758)
advances one node per slot.

Expiry - `HandleTimerRequest(QueueId)` (602-630): disarm, pop head, mark it
`TLink := TimeSet.p`, rearm `TNext/TEnabled` from the next node, then:

```
RIndexWord(frontProcess, Pointer.s, status)
IF
  status = Ready.p   SKIP        -- already runnable (ALT fired via channel)
  status = Waiting.p
    SEQ
      WIndexWord(frontProcess, Pointer.s, Ready.p)
      Run(frontProcess BITOR QueueId)
```

`tin` (1547-1558): if `Later(ClockReg[Priority], Areg)` (deadline already
passed) -> SKIP; else `Areg := Areg + 1; RestoreToRange(Areg);
InsertFirstStep(Areg, ...)` - i.e. become ready when the clock **exceeds** the
deadline (the +1). `taltwt` (1675-1708) uses the same `InsertFirstStep(Time+1)`
path; `enbt` (1710-1736) keeps the minimum deadline in `Time.s`, flipping
`TLink` from `TimeNotSet.p` to `TimeSet.p` on the first guard.

Low-priority timers are handled only when the scheduler is at Priority 1
(guard 6); **while a high-priority process runs, TNextReg[1] expiry is never
serviced**. Conversely TNextReg[0] expiry is serviced at Priority 0 (guard 2)
*and* at Priority 1 (guard 4, preemptively).

## 6. The main loop PRI ALT (lines 2150-2208)

```
WHILE TRUE
  VAL INT interruptable IS GotoSNPBit BITOR (IOBit BITOR (MoveBit BITOR
                                    (TimeInsBit BITOR TimeDelBit))) :
  completed    := (StatusReg BITAND interruptable) = 0   -- op in flight finished?
  validProcess := Wptr <> NotProcess.p
  PRI ALT
    (StatusReg BITAND GotoSNPBit) <> 0 & SKIP
      StartNextProcess()                                   -- 1: any deschedule request
    (Priority = 0) AND (NOT (TNextReg[0] AFTER ClockReg[0])) AND completed & SKIP
      HandleTimerRequest(0)                                -- 2: hi timer @ hi priority
    ALT hc = 0 FOR LinkChans
      (Priority = 0) AND completed & FromChan[hc][0] ? token
        HandleChannelRequest(token, hc)                    -- 3: hi channels @ hi priority
    (Priority = 1) AND (NOT (TNextReg[0] AFTER ClockReg[0])) & SKIP
      HandleTimerRequest(0)                                -- 4: hi timer PREEMPTS low
    ALT hc = 0 FOR LinkChans
      (Priority = 1) & FromChan[hc][0] ? token
        HandleChannelRequest(token, hc)                    -- 5: hi channel PREEMPTS low
    (Priority = 1) AND (NOT (TNextReg[1] AFTER ClockReg[1])) AND completed & SKIP
      HandleTimerRequest(1)                                -- 6: lo timer @ lo priority
    ALT hc = 0 FOR LinkChans
      (Priority = 1) AND completed & FromChan[hc][1] ? token
        HandleChannelRequest(token, hc)                    -- 7: lo channels @ lo priority
    validProcess & SKIP                                    -- 8: continue current process
      IF
        (StatusReg BITAND TimeDelBit) <> 0
          DeleteMiddleStep(Breg, Creg)   -- one node per slot
        (StatusReg BITAND TimeInsBit)  <> 0
          InsertMiddleStep(Areg, Breg, Creg)
        (StatusReg BITAND MoveBit)     <> 0
          BlockMoveMiddleStep(Creg, Breg, Areg)
        TRUE
          INT code :
          SEQ
            BuildNextInstruction(IptrReg, Oreg, code)
            IF code <> f.opr : Primary(code) : Secondary(Oreg)
            Oreg := 0
```

The exact interrupt conditions, in PRI ALT (priority) order: **(a)**
`GotoSNPBit` -> `StartNextProcess()` unconditionally, even mid-multicycle-op;
**(b)** while at low priority, high-priority timer expiry and high-priority
link events (guards 4-5) fire **without** `completed` - they interrupt the
low-priority process immediately, even mid-instruction or mid block-move;
  `HandleChannelRequest` -> `Run()` then performs the inline preemption of
section 2; **(c)** everything else (own-priority timers/channels) requires
`completed`, i.e. fires only at instruction boundaries; **(d)** while at high
priority, no low-priority guard exists at all. `interruptable` flags mark
multi-slot operations whose continuation is dispatched by guard 8's `IF`.
`AFTER` is occam's wrap-safe “later than”.

## 7. NotProcess.p and initial states

```
VAL NotProcess.p  IS MinInt :        -- #80000000                 (lines 34-39)
VAL Enabling.p    IS MinInt + 1 :    -- State.s: guards enabled
VAL Waiting.p     IS MinInt + 2 :    -- State.s: descheduled on channel/timer
VAL Ready.p       IS MinInt + 3 :    -- State.s: guard fired, not yet requeued
VAL TimeSet.p     IS MinInt + 1 :    -- TLink: timer guard fired
VAL TimeNotSet.p  IS MinInt + 2 :    -- TLink: no timer guard
```

`NotProcess.p` is simultaneously: the empty-queue marker (`Fptr`/`Bptr`), the
empty channel word (written by `resetch`, tested by `Input`/`Output`/`enbc`),
and the idle descriptor `NotProcess.p BITOR 1` - the value
`StartNextProcess` installs when idle (968) and `SaveRegisters`
special-cases (484). The sentinels are MinInt+small so they can never collide
with a real descriptor. The only visible initialisation in the file is the
main `SEQ` preamble: `StatusReg := 0; Oreg := 0` (2152-2153). **The file
contains no reset code** (`ResetNotAnalysed`, 237, is declared but never
set): FptrReg/BptrReg and the in-memory TPtr heads start at `NotProcess.p` by
reset-hardware convention, implied by every `= NotProcess.p` empty test.
Channel waits use `SaveRegsPendingSoftIO` (979-984): channel word :=
WdescReg, `Iptr.s := IptrReg`, `Pointer.s (slot -3) := Creg` - the data
pointer lives in the same slot ALT state uses.

## Transcription caveat

`Range` is declared `#10000000` (line 14, marked “not possible”): a
transcription artefact; silicon wraps at 2^32. Our implementations use 2^32.
The model and RTL restore arithmetic results to the 32-bit range.
