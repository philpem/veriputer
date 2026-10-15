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
3. Record new decisions in the locked-decisions section. Publish verified
   reference-document discrepancies in `docs/reference-errata.md`, with the
   source reading, correction and tracked evidence. `FINDINGS.md` remains
   an uncommitted working scratchpad.
4. Commit the PLAN update together with the phase's final implementation or
   documentation commit.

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

## Verification before every commit (required)

### Documentation-only changes

For prose, bibliography, Markdown, MkDocs navigation/theme settings and agent
instructions only, run:

```
python3 -m mkdocs build --strict --site-dir /tmp/transputer-docs-check
git diff --check
```

Review changed links and heading anchors, Harvard author-date citations and
source locations. Verify that cited repository files are tracked with
`git ls-files`; published explanations must not depend on local scratchpads,
ignored reference downloads, temporary extracts or historical build outputs.
Generated paths are acceptable in commands that explain how to create them.
Validate changed command examples with syntax checks and the smallest useful
execution check; inspect tracked tests when citing their assertions.

Do not run `make smoke`, `make test`, `make synth-check`, ISPY or TVS merely
for documentation-only changes. Documentation about an existing behaviour
does not require replaying its hardware validation. Run a focused check only
when needed to resolve a specific factual uncertainty, and report its scope.
This exception also covers documentation-only changes to `PLAN.md` and this
file. If a change touches executable code, RTL, golden models, tests, build
scripts, hardware manifests or CI behaviour, use the code-change gates below.

### Code, test and build changes

```
make smoke         # pure-Python golden/unit tests, no Verilator   (~1 s)
make test          # syntax + lint + full unit/corpus regression   (cache-dependent)
make synth-check   # minimal covering yosys synthesis              (~3 min)
```

`make test` is the everyday gate; `make synth-check` guards that the RTL stays
synthesisable (it is the slow one, so keep it out of the fast loop). Both must
pass before a code, test or build commit. `make check` is syntax + lint +
synthesis (the merge gate); `make ci` is tests + synthesis. `make test-one T=tests.test_x` runs a
single module.

Note: `make synth-check` deliberately covers only modules that go to hardware
(the core and the C011/C012 adaptors). Harness/wrapper tops (`soc2`, `ispy2`)
are checked by `make lint` only; they are not silicon. If a change is
golden-model-only, `make test` still guards the corpus — run it anyway.

## Engineering rules

- **Reference-first:** every instruction's behaviour comes from the
  reference corpus (`docs/external/t414b.occ` microcode, transputer.net
  datasheets). When a reference contradicts itself or known silicon,
  implement the corrected reading and publish it in `docs/reference-errata.md`
  (original / corrected / evidence), citing the discriminating test. Keep
  unresolved interpretations and compatibility policies explicitly qualified.
- **RTL style:** LowRISC Verilog style guide, Verilog-2001-compatible
  subset. The deviations (no SystemVerilog types, synchronous
  active-high `rst_i`, no SVA) are documented in `docs/maintenance.md`
  and justified in code comments. Comment the code for maintainers.
- **Trace contract:** the RTL testbench records one JSONL record per
  committed instruction (`pc/fn/op/a/b/c/wptr` + a write channel).
  Golden and RTL must agree record-for-record. Scheduler switches are
  invisible in the trace (no record of their own).
- **Never commit:** downloaded `docs/external/` contents (mirror via
  `scripts/fetch_docs.sh`; keep copyright out of the repo), `FINDINGS.md`
  (uncommitted errata scratchpad by design), build outputs (`obj/`, legacy `obj_dir*`,
  `sim/build`). The tracked `docs/external/README.md` is repository
  documentation, not a downloaded reference.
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
