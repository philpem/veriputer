# Qualification results

The 30 October 2026 architecture improvements passed fresh smoke, full regression,
generic synthesis and all five complete TVS profiles. The
[architecture optimisation record](fpga-experiments.md#architecture-review-improvements-30-october-2026)
describes the source binding, shared-shifter alternatives, byte-load throughput
and matched FPGA results, including the non-accurate Virtex-6 packing cost.

## Frozen release qualification

Run both profiles from a fresh checkout with an external unpacked suite:

```sh
make release-check TVS_DIR=/path/to/unpacked/tvs \
  RELEASE_ARGS="--workers 3 --output-dir sim/build/release-final"
```

The output directory must be fresh. Both profiles use 1024 coupled RAM words,
accurate instruction timing and an external tick every 20 processor clocks.
Profiles run sequentially; up to three replay harnesses run concurrently, and
Verilator builds use two compiler jobs.

| Selector | Stock | Fast |
|---|---|---|
| Shift | Serial | Barrel |
| NORM | Serial | Parallel |
| BITCNT | Serial | Parallel |
| MOVE2D | T425 | Fast |
| CRC | Serial | Parallel |
| Multiply | Serial | Inferred DSP |
| Divide | Serial | Four-bit |

TVS enables the optional T800 integer group. ISPY uses the production network
wrappers with that group disabled; the report records this integration difference.
Acceptance requires all 54 distinct TVS cases and 3,179,360 input packets per
profile with full byte-exact comparison, plus exact ISPY maps for single, line,
ring, ring3 and all topologies and successful host and simulator exits.

Each profile produces TVS case matrices, topology results and raw ISPY output.
The aggregate JSON records the revision, parameter values, source and external
suite hashes, executable hashes, build time and replay time. Hash checks detect
source or suite changes during qualification. Partial TVS-only or ISPY-only runs
are labelled with their scope and do not establish full release qualification.

The manual **T425 release qualification** workflow obtains the archive through repository
secret `TVS_ARCHIVE_URL` and verifies repository variable `TVS_ARCHIVE_SHA256`.
Configure these through GitHub settings or the API; keep the download location
out of tracked files and command output. The suite stays in runner temporary
storage. The workflow publishes report matrices in the job summary and uploads
JSON, Markdown and logs, excluding external suite files and binary test outputs.
Full TVS is manual or a release checkpoint, never a routine PR gate. The
one-off qualification-branch push trigger used to start the pilot was removed
after launch; no periodic schedule is enabled.

After the pilot completes, measure job and step wall time with:

```sh
python3 scripts/report_actions_runtime.py --run-id RUN_ID
```

The reporter reads `GH_TOKEN` or `GITHUB_TOKEN` for API authentication. Aggregate
job wall minutes measure runner occupancy; they do not establish billed account
minutes. Use actual hosted measurements before choosing a regular CI schedule.

## Current FPU-only integration acceptance

The exact PR24/25 numerical modules and thirteen optional manual fixtures
are integrated with the merged PR29–32 core. The core remains byte-identical
to qualified PR32; PR23's selectors and serial pruning are excluded.
Fresh acceptance of this combination is separate from the historical PR24/25
results and the parked selector probe. See the
[FPU acceptance decision](../decisions.md#fpga-implementation).

All 372 smoke tests, 1,013 full tests without skips and nineteen synthesis
profiles passed. TVS1 passed 54 stock and 54 fast T425A cases and all 481
T805G cases, including 432 floating-point schemas and 1,819,648 FP packets.
Ordered TVS2 passed all 690 complete snapshots for each of T425C and
FPU-enabled T805G. Final verification checked actual source/binary/configuration
identity, complete inventories and consumption, and raw byte-exact unmasked
outputs against 531 frozen functional inputs and 3,929 corpus files. The
71 proof inputs and ten runners are separately bound. Capture revision is
`629d9f4` with `source_dirty=true`; final merge ancestry does not change it.

Fresh leaf/caller SAT, directed X/Z checks and meaningful negative controls
passed for the exact numerical sources. These remain bounded combinational
proofs, not whole-core induction. Both actual T425 hardware hierarchy views
exclude the changed numerical modules, with the other 39 benchmark sources
unchanged. The original PR32 physical captures are therefore retained only
as FPU0 hardware-equivalent references: no fresh fit, identical vendor output
or post-route equivalence is claimed. Current enabled-FPU physical performance
on V6/C5 is unmeasured. Historical unit/Artix estimates retain their original
profiles and cannot be added to default T425 savings.

## Combined optimisation qualification

The combined RAM, pointer, temporary and FPU helper changes were qualified
together. All 1,013 regression tests passed without skips, along with 372 smoke
checks and
19 generic synthesis profiles. T425A TVS1 stock and fast each pass all 54
cases. T805G passes all 481 integer/FP cases, including all 432 FP cases and
1,819,648 FP packets. Ordered TVS2 passes all 690 unmasked 512-byte snapshots
for each identity, with the FPU enabled for T805G.

Independent checks match actual output bytes to frozen references, validate
full consumption and ordered-session metadata, and check simulator binaries,
configuration and source hashes. The capture revision predates the integration
commit, so these results apply to the verified source tree and cannot be
transferred to other revisions. They establish reference/simulation
acceptance, without a new combined FPGA resource or routed-timing result.

Use fresh output directories and the direct runners to reproduce this matrix:

```sh
TVS_CORPUS=/path/to/unpacked/tvs
TVS_OUTPUT=sim/build/optimisation-integration-tvs
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t425a \
  --device-id T425A --sample 0 --workers 3 --accurate-instruction-timing 1 \
  --output-dir "$TVS_OUTPUT/stock"
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t425a \
  --device-id T425A --sample 0 --workers 3 --accurate-instruction-timing 1 \
  --mul-algorithm dsp --div-algorithm four-bit --shift-algorithm barrel \
  --norm-algorithm parallel --bitcnt-algorithm parallel \
  --move2d-algorithm fast --crc-algorithm parallel --output-dir "$TVS_OUTPUT/fast"
python3 scripts/run_tvs1.py --tvs-dir "$TVS_CORPUS" --reference t805g \
  --device-id T805G --t805-fpu --sample 0 --workers 3 \
  --accurate-instruction-timing 0 --output-dir "$TVS_OUTPUT/t805g"
python3 scripts/run_tvs2.py --tvs-dir "$TVS_CORPUS" --reference t425c \
  --device-id T425C --workers 1 --output-dir "$TVS_OUTPUT/tvs2-t425c"
python3 scripts/run_tvs2.py --tvs-dir "$TVS_CORPUS" --reference t805g \
  --device-id T805G --t805-fpu --workers 1 --output-dir "$TVS_OUTPUT/tvs2-t805g"
```

These runs use the default 20-clock external microsecond tick. TVS2 retains
its persistent production ordering and default cycle/recovery limits. The direct runners cover this five-profile matrix. The release wrapper below
qualifies T425A stock/fast output and ISPY maps; it does not add the T805G
TVS1 or ordered TVS2 runs.
