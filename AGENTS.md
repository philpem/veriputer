# AGENTS.md

Working rules for coding agents (and humans) in this repository.

## What this is

A clean-room, instruction-accurate implementation of the Inmos T425
transputer in synthesizable Verilog-2001, verified by trace-diffing the RTL
against a Python golden model. `PLAN.md` is the project contract;
`docs/` (MkDocs Material) is the user documentation.

## Session handoff: keep PLAN.md current (required)

`PLAN.md` is how a fresh session picks up where the last one left off.
Whenever an implementation phase finishes (and whenever priorities or
decisions change mid-phase):

1. Update the phase's status in `PLAN.md` (done / in progress / deferred).
2. Write the next steps in enough detail that a new session could start
   them without archaeology: file names, spec pointers, task breakdown,
   gotchas discovered along the way.
3. Record new decisions in the locked-decisions section, and any
   reference-document discrepancies in `FINDINGS.md`.
4. Commit the PLAN update together with the phase's final code commit.

## Use agents to protect the main context (required)

The main conversation should stay on the critical path. Prefer farming
self-contained work to subagents:

- **Good agent tasks:** reference reading and semantic extraction
  (e.g. "read this microcode section and produce an exact spec"),
  op-coverage audits, style-checklist extraction, mechanical renames,
  independent modules, corpus authoring, documentation review.
- **Briefing:** agents have no conversation context. Give them precise
  file paths, the exact semantics (or pointers to them), the definition
  of done, and require the test suite to stay green.
- **Review:** an agent's output is a proposal. Run the gates yourself,
  review the diff, and commit it yourself.

## Gates before every commit (required)

```
make smoke         # pure-Python golden/unit tests, no Verilator   (~1 s)
make test          # syntax + lint + full unit/corpus regression   (~1.5 min)
make synth-check   # minimal covering yosys synthesis              (~3 min)
```

`make test` is the everyday gate; `make synth-check` guards that the RTL stays
synthesisable (it is the slow one, so keep it out of the fast loop). Both must
pass before a commit. `make check` is syntax + lint + synthesis (the merge
gate); `make ci` is tests + synthesis. `make test-one T=tests.test_x` runs a
single module.

Note: `make synth-check` deliberately covers only modules that go to hardware
(the core and the C011/C012 adaptors). Harness/wrapper tops (`soc2`, `ispy2`)
are checked by `make lint` only; they are not silicon. If a change is
golden-model-only, `make test` still guards the corpus — run it anyway.

## Engineering rules

- **Reference-first:** every instruction's behaviour comes from the
  reference corpus (`docs/external/t414b.occ` microcode, transputer.net
  datasheets). When a reference contradicts itself or known silicon,
  implement the corrected reading and record it in `FINDINGS.md`
  (original / corrected / evidence), citing the discriminating test.
- **RTL style:** LowRISC Verilog style guide, Verilog-2001-compatible
  subset. The deviations (no SystemVerilog types, synchronous
  active-high `rst_i`, no SVA) are documented in `docs/maintenance.md`
  and justified in code comments. Comment the code for maintainers.
- **Trace contract:** the RTL testbench records one JSONL record per
  committed instruction (`pc/fn/op/a/b/c/wptr` + a write channel).
  Golden and RTL must agree record-for-record. Scheduler switches are
  invisible in the trace (no record of their own).
- **Never commit:** `docs/external/` contents (mirror via
  `scripts/fetch_docs.sh`; keep copyright out of the repo), `FINDINGS.md`
  (uncommitted errata scratchpad by design), build outputs (`obj_dir*`,
  `sim/build`).
- **Docs:** follow the tech-doc-style skill for prose. Extend
  `docs/architecture.md` / `docs/verification.md` / `docs/maintenance.md`
  when features land — docs ship with the code.
- **Memory:** at phase boundaries, update the Hindsight initiative page
  so future sessions inherit the decisions, not just the code.

## Environment notes

- Tools installed locally (no sudo): Verilator 5.032, yosys 0.52, gtkwave.
- Occam toolchain: `~/.local/opt/t4` (pahihu t4 emulator) +
  `~/d7205` (D7205A toolset, run through the emulator). Source
  `~/.local/opt/t4-env.sh`, then `scripts/build_occam.sh <name>`.
  See `docs/verification.md`.
