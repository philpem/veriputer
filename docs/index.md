# Transputer T425 in Verilog

A clean-room, instruction-accurate implementation of the Inmos T425 transputer
in synthesizable Verilog-2001. The project targets FPGAs: development happens
under simulation first (Verilator), with the Zynq-7010 EBAZ4205 as the first
hardware bring-up board and Spartan-3A / Cyclone II ports later.

The design is instruction-accurate, not cycle-exact: every instruction
behaves exactly as the reference semantics describe, but the internal cycle
timing is our own. Memory-bus and link timing follow the datasheets, so the
core can eventually talk to period-correct hardware.

## What you find in this repository

| Path | Contents |
|------|----------|
| `rtl/t425/` | The core: fetch/decode/execute FSM, on-chip RAM, top level |
| `tools/tp_isa.py` | Instruction-set tables, encoder, decoder (ground truth for tests) |
| `tools/tpasm.py` | Minimal assembler for test programs |
| `tools/golden.py` | Instruction-level golden model (the executable specification) |
| `tb/` | Verilator C++ harnesses: one for the core, one for the Phase 1 stub |
| `scripts/run_sim.py` | Build + run + trace-diff runner |
| `tests/asm/` | Test programs; the regression corpus |
| `docs/` | This documentation (build with `make docs`) |
| `PLAN.md` | The project plan - intentionally not committed to git |

## Quick start

You need Python 3, Verilator 5.x, and GNU Make. Yosys is optional but
recommended (see the synthesizability gate in [Maintenance](maintenance.md)).

1. Run the full regression: `make test`.
   This lints the Python tools, runs the unit tests, builds both Verilator
   models, and trace-diffs the RTL against the golden model for every program
   in `tests/asm/`.
2. Check the RTL still synthesizes: `make synth-check`.
3. Read [Architecture](architecture.md) to learn how the core works, and
   [Maintenance](maintenance.md) before you change anything.

## Where the project is going

The plan (see `PLAN.md`) moves through phases: 2a brought up the direct
instruction set (done); 2b adds the secondary (`opr`) instructions; later
phases add the process scheduler, the serial links with DMA, FPGA bring-up,
and - as options - a T805 floating-point unit, a C011/C012-compatible link
adapter, and multi-core arrangements with on-chip links. Each phase keeps the
trace-equivalence gate green, so the core never regresses.

!!! note
    The microcode ROM dumps from transputer.net are reference material only.
    We never use them in the RTL: they are Inmos intellectual property, and
    the design is clean-room.
