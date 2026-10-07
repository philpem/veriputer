# Verification

The golden rule of this project: **no RTL change is complete until the
trace-diff passes**. The golden model and the RTL must agree instruction for
instruction - including every memory write - on the whole corpus.

## The pieces

- `tools/golden.py` - the *golden model*: an instruction-level Transputer
  written in Python, with semantics lifted directly from the T414
  high-level microcode (`docs/external/t414b.occ`). Treat it as the
  executable specification. When you implement a new instruction, you write
  it here first.
- `tools/tp_isa.py` - encoding and decoding tables, validated against
  independent assembler test vectors.
- `tools/tpasm.py` - the assembler. Test programs are hand-written assembly
  (see `tests/asm/`), not compiler output, so every case is readable.
- `scripts/run_sim.py` - builds the Verilator model, runs it, and diffs the
  RTL commit trace against the golden model's trace.

## Running the gates

```
make test          # lint + unit tests + Verilator build + corpus trace-diff
make synth-check   # Yosys generic synthesis (needs yosys on PATH)
make sim-stub      # Phase 1 stub regression (kept as a harness sanity check)
```

The t425 corpus runs every `tests/asm/*.asm` file:

1. `tpasm.py` assembles it to a raw binary.
2. `golden_trace.py` runs the golden model for N steps (`; steps=N` in the
   source, default 80) and writes the expected trace.
3. The Verilator model runs for N instructions and writes the RTL trace.
4. The runner compares record by record: `pc, fn, op, A, B, C, Wptr` plus
   the list of `(address, old, new)` writes each instruction performed.

A failure prints the first twenty differing fields, including the record
index - start there. The traces land in `sim/build/<test>/rtl.jsonl` and
`golden.jsonl` for side-by-side inspection.

## Test programs

Each program starts with its contract in comments: what it exercises and
how many steps to run. It ends in a spin loop (`end: j end`) so both sides
produce identical trailing records. Workspace arithmetic must stay inside
the on-chip RAM window (0x80000000-0x80000FFF) - the golden model raises
and the RTL halts if anything steps outside, and that is a feature, not a
bug: it keeps the corpus honest until Phase 2c adds the external bus.

To add a test: write the `.asm` file, add a `; steps=N` line, and run
`make test`. The discovery is automatic - no list to update.

## Waveforms

Set `SIM_WAVES=1` to build the harness with FST tracing; the runner then
writes `sim/build/<test>/waves.fst`, which GTKWave opens directly:

```
SIM_WAVES=1 make test
gtkwave sim/build/smoke_direct/waves.fst
```

The stub and the core have separate Verilator object directories
(`obj_dir_tb_stub`, `obj_dir_t425_top`); builds are incremental.

## The golden model's limits

- `ret` and all the scheduler/channel operations raise
  `NotImplementedError` until Phase 3 implements them; the corpus stays
  inside the implemented set.
- Memory outside the on-chip RAM window raises `MemoryError` (Phase 2c
  relaxes this when the external bus exists).
- The golden model is deliberately strict about addresses, so it fails the
  same way the RTL fails. If golden and RTL disagree about *whether* an
  access is legal, fix the model first, then the RTL.
