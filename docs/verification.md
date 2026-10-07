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

## Two-core tests

Phase 4b adds a second, opt-in harness for programs that exchange data over a
cross-wired parallel link. Its two images live together so the single-core
discovery never picks one up on its own:

- `tests/channels/soc2_exchange/core0.asm` sends 8 bytes on Link1.
- `tests/channels/soc2_exchange/core1.asm` receives them on Link2.

`rtl/t425/soc2.v` joins the two cores port-to-port (core0 Link1 to core1
Link2) with no glue, and `tb/tb_soc2.cpp` records one trace per core. The
runner builds both images, runs the pair on a shared clock, and diffs each
trace against `tools/golden_trace2.py`:

```
python3 scripts/run_sim.py --top soc2 --golden \
    --prog  sim/build/soc2_core0.bin --prog2 sim/build/soc2_core1.bin \
    --entry 0x80000070 --entry2 0x80000070 \
    --steps 400 --workdir sim/build/soc2_exchange
```

`tests/test_soc2.py` drives this under `make test`. The golden pair co-steps
round-robin: machine 0, then machine 1, skipping any halted machine, and
ending when both halt. One step is one committed instruction or one idle
iteration, and idle iterations emit no trace records, so each core's record
sequence is independent of the interleaving. Engine DMA writes stay off the
CPU write channel, so the receiver reads the payload back into its workspace
to make the transfer visible in its trace.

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
