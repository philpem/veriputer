# Glossary

These terms introduce the transputer's registers, processes and links.

Areg, Breg, Creg
:   The three-word evaluation stack. Most operations take operands from
    this stack and leave results on it. Explicit load and store instructions
    transfer data between the stack and memory. `A` is the top.

ALT
:   The occam construct for nondeterministic choice between channels and
    timers. Instructions including `alt`, `altwt`, `altend`, `enbc` and
    `talt` implement it in hardware. The golden model and RTL implement
    these instructions.

Iptr
:   The instruction pointer. Relative jumps (`j`, `cj`) add their operand
    to the address of the *next* instruction.

MemStart, MinInt
:   `MinInt` is `0x80000000`, the lowest address in the transputer memory
    map and the base of its 4KB on-chip RAM. `MemStart` is `0x80000070`,
    the first address above the reserved low page. During link boot, the
    processor receives code at `MemStart`; its initial workspace starts
    at the first word after the loaded program.

Oreg
:   The operand register. Prefix instructions (`pfix`, `nfix`) accumulate
    operand nibbles in it to build constants wider than four bits. The
    processor clears it after each non-prefix instruction.

Workspace, Wptr
:   A transputer *process* keeps its local variables and scheduling state
    in memory addressed through `Wptr`, the workspace pointer. `ldl 3`
    reads the word at `Wptr + 12`; `call` stores the caller's stack and
    return address just below the workspace. Creating a process mainly
    involves allocating a workspace and setting its saved instruction pointer.

Process, priority
:   The transputer schedules concurrent processes in hardware. It has two
    priority levels, timer queues and instructions including `startp`,
    `runp` and `stopp`. The golden model and RTL implement this scheduler.

Link
:   A point-to-point serial connection between transputers or between a
    transputer and a link adaptor. Bytes travel with start and stop bits;
    acknowledgement tokens provide flow control. The T425 has four links
    operating at 10 or 20Mbit/s.

Link adaptor (C011, C012)
:   Inmos chips that connect a transputer link to a parallel bus, allowing
    a host to communicate with a transputer. This repository implements
    C011 modes 1 and 2 and a C012-compatible interface using its serial
    link logic.

TRAM
:   TRansputer RAM module: the standard plug-in transputer module specified
    in Inmos technical note 29 (see [References](reference.md)). A TRAM board
    needs its own pin, power, clock and physical-interface qualification.

Secondary instruction
:   An operation selected by `opr`, with an operation number built through
    prefixes where needed. Secondary instructions cover arithmetic, memory
    block operations, scheduling and FPU operations on parts that support them.
    The sixteen primary instruction encodings include fourteen direct
    instructions and the two prefixes.

pfix / nfix
:   The prefix instructions. `pfix n`: `Oreg := (Oreg + n) << 4`.
    `nfix n`: `Oreg := ~(((Oreg + n) << 4) | 0xF)`. The sign extension
    allows negative constants. The complement precedes the shift;
    `tools/tp_isa.py` and its independent encoding tests protect this
    correction to the [published microcode](reference.md#inmos-microcode).
