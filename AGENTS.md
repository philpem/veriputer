# AGENTS.md

Working rules for this repository. The project is a clean-room, instruction-accurate
T425 transputer in synthesizable Verilog-2001, checked against a Python golden model.
Maintenance is the current phase. Preserve public interfaces and defaults; scope
new features or architectural changes explicitly.
Use `docs/architecture.md`, `docs/verification.md` and `docs/maintenance.md` for
the maintained design, verification and development guidance.

## Engineering

- Start from the reference microcode and datasheets; use microcode as evidence,
  never as RTL. Distinguish documented behaviour, observed silicon compatibility
  and project conventions. Publish verified source
  discrepancies in `docs/reference-errata.md` with the original reading,
  correction and discriminating evidence. Track unresolved behaviour on GitHub.
- Follow the LowRISC Verilog style guide within the project's Verilog-2001
  subset. Use synchronous active-high `rst_i`; SystemVerilog types and SVA are
  excluded. See `docs/maintenance.md` for the documented deviations.
- Preserve the JSONL trace contract: one record per committed instruction with
  `pc/fn/op/a/b/c/wptr` and memory writes. Golden and RTL traces must agree
  record for record; scheduler switches have no separate record.
- Keep source and user documentation aligned. Explain settled investigations in
  `docs/decisions.md`, and update the relevant architecture, verification or
  maintenance page when behaviour changes. Use clear, human-readable prose.
- Keep qualification tied to its exact source, configuration and target. Follow
  `docs/maintenance.md` for full acceptance and FPGA comparison requirements;
  do not present a focused screen as full qualification.

## Verification before commits

For changes limited to prose (including comments/docstrings), bibliography,
Markdown, MkDocs configuration and
this file, run:

```sh
python3 -m mkdocs build --strict --site-dir /tmp/transputer-docs-check
git diff --check
```

Check changed links and anchors, Harvard author-date citations and source
locations. Verify cited repository files are tracked. Published explanations
must stand without local scratchpads, ignored reference downloads or historical
build output. Check changed command examples with the smallest useful test.
Run focused hardware or reference checks only to settle a specific factual
uncertainty in a documentation-only change, and report their scope.

For changes to RTL, models, tests, scripts, build files, manifests or CI, run:

```sh
make smoke
make test
make synth-check
```

`make test` covers lint and the full regression; `make synth-check` checks
hardware modules for synthesis. Both must pass before a code, test or build
commit. Use `make test-one T=tests.test_x` for a focused test while developing.
Report any additional source-specific acceptance or physical measurements
alongside the change.

## Optional agent memory

Use `python3 scripts/configure_hindsight.py` to opt this checkout into the stable
`projects::transputer::veriputer` bank. See `docs/appendices/agent-memory.md`; keep credentials
in private user configuration.

## Repository hygiene

Do not commit downloaded `docs/external/` content, apart from its tracked
`README.md`, or generated output in `obj/`, `obj_dir*` or `sim/build/`.
