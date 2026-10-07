# Glossary

Transputer terms, for readers who know processors but not this one.

Areg, Breg, Creg
:   The three-word evaluation stack. Most operations take their operands
    from and leave their results on this stack; memory traffic happens
    through explicit load/store instructions. `A` is the top.

ALT
:   The occam construct for nondeterministic choice between channels and
    timers. The instructions `alt`, `altwt`, `altend`, `enbc`, `talt` and
    friends implement it in hardware; Phase 3 adds them.

Iptr
:   The instruction pointer. Relative jumps (`j`, `cj`) add their operand
    to the address of the *next* instruction.

MemStart, MinInt
:   `MinInt` is `0x80000000`, the bottom of the address space and the base
    of the 4KB on-chip RAM. On boot-from-link the processor receives its
    code at `MemStart` and starts with `Wptr = MinInt`.

Oreg
:   The operand register. Prefix instructions (`pfix`, `nfix`) shift
    themselves into it to build constants wider than four bits; it clears
    after every non-prefix instruction.

Workspace, Wptr
:   A transputer *process* keeps its locals and its scheduling state in
    memory at `Wptr`, the workspace pointer. `ldl 3` reads the word at
    `Wptr + 12`; `call` pushes the caller's stack and return address just
    below the workspace. Processes are cheap because "creating" one mostly
    means pointing `Wptr` at some free memory.

Process, priority
:   The transputer runs concurrent processes in hardware: a scheduler with
    two priority levels, timer queues, and instructions like `startp`,
    `runp`, `stopp`. Phase 3 implements this; it is the subtlest part of
    the design.

Link
:   A point-to-point serial connection between transputers (or a link
    adapter). Bytes travel with start/stop bits; acknowledgement tokens
    provide flow control. Four links per chip at 10 or 20 Mbit/s.

Link adapter (C011, C012)
:   Inmos chips connecting a transputer link to a parallel bus, so a
    non-transputer host can talk to a transputer. We plan to reuse our link
    engine to build a compatible clone as a separate deliverable.

TRAM
:   TRAMputer RAM module - the standard plug-in transputer module (Inmos
    technical note 29). A size-1 TRAM exposes four links, `notError`,
    `Reset`, `Analyse`, a 5MHz `ClockIn`, and `LinkSpeedA/B`. Our EP2C5
    TRAM wrapper targets exactly this pinout.

Secondary instruction
:   Anything executed via `opr`, numbered 0x00-0xff (and beyond via
    prefixes): arithmetic, memory block operations, the scheduler, the FPU
    entry point. Direct instructions are the fourteen four-bit ones.

pfix / nfix
:   The prefix instructions. `pfix n`: `Oreg := (Oreg + n) << 4`.
    `nfix n`: `Oreg := ~(((Oreg + n) << 4) | 0xF)` - the sign-extension is
    what makes negative constants work. See `FINDINGS.md` for why the
    published microcode sketch gets this subtly wrong.
