# TVS silicon validation

## What establishes ISA compatibility

The validation has two independent comparison paths. During development,
small programs run on the Python instruction model and the RTL, with their
committed state and writes compared. For silicon conformance, the RTL runs
external TVS programs and its returned bytes are compared directly with
recorded T425/T805 outputs. The latter can expose mistakes shared by the model
and RTL. Directed scheduler, timer, reset and transport fixtures cover
interactions beyond individual instruction results; ISPY exercises boot and
network discovery through software-visible interfaces.

Full TVS acceptance requires all selected inputs to execute, exactly the
expected output and unmasked byte equality. A sampled pass or an instruction
model agreement cannot substitute for that external comparison. Results are
bound to source, executable, configuration and corpus identities. The
[validation account](../decisions.md#validating-the-instruction-set) summarises
completed full-suite results and what they establish. The commands below
explain how to repeat the checks; historical results do not certify later
source changes or untested device timing.

## External TVS1 silicon references

The [host-link transport appendix](../appendices/host-link-transports.md) explains
how the direct TVS harnesses differ from ISPY and the historical TBOLDR mock.

Michael Brüstle's TVS1 exercises arithmetic and related instructions with
recorded transputer results. Request the original suite from Michael; see
[obtaining TVS](../reference.md#obtain-tvs-separately). Keep the unpacked suite outside this repository;
the runner reads its programs, inputs and reference files in place.

```sh
make tvs1 TVS_DIR=/path/to/unpacked/tvs
# Equivalent command, with optional case selection or a sampled survey:
python3 scripts/run_tvs1.py --tvs-dir /path/to/unpacked/tvs --workers 3
python3 scripts/run_tvs1.py --tvs-dir /path/to/unpacked/tvs --cases add mul --sample 32
```

The default selects all 54 cases in `one/ref/t425a.cmd` and every input packet. The simulator
uses `INCLUDE_T800_OPS=1` for the seven additional instructions present in the T425 references,
and `SELF_TICK=0` with one external tick per 20 processor clocks. TVS1 remains separate
from `make test`; ordinary regression tests exercise the runner with original fixtures.

Results go to `sim/build/tvs1/results.md` and `results.json`. The matrix reports requested coverage, inputs
consumed, output records compared, raw mismatch counts and the first differing
input. Each case retains the observed output and run statistics. Reusing a case
directory clears only the runner-generated files, so old failure replays cannot
accompany a new passing result. Failures receive a bounded single-input replay
trace; a diagnostic failure cannot replace the primary outcome. References,
boot programs and inputs are identified by hashes. Reusing an executable
requires a matching build manifest. The three workers run separate simulator
processes and output directories; model compilation is shared and uses two
jobs.

Comparisons are byte-exact and unmasked. After the expected response, the
harness observes 10,000 additional cycles and rejects extra output. Sample
passes are labelled separately from full passes. A failed program may consume
only its first packet; its row must not imply that all requested vectors ran.
Most outputs contain A/B/C and `testerr`, whose value is one when Error is clear. `postnormsn`
instead consumes four words and returns workspace W0 as its fourth output. `alt`
and `talt` each have a special 40-byte response.

The initial T425A baseline had 41 matching cases and 13 raw failure rows. The
six missing instructions (`fmul`, `cflerr`, `ldinf`, `unpacksn`, `roundsn` and `postnormsn`) are now implemented
without an FPU and each passes its full silicon-reference corpus. MinInt
remainder negative one now returns zero without raising Error, following the
[Inmos (1988)](../reference.md#inmos-acwg) remainder erratum; division still reports overflow for that pair.

Raw compatibility choices are documented in [Architecture](../architecture.md).
[Inmos (1988)](../reference.md#inmos-acwg) leaves several C outputs and exceptional results undefined. The
implementation reproduces observed T425A divider, multiplier and shift tails,
exceptional division results, long-shift count 65 and noncanonical part-word
sign extension. These choices keep every comparison byte-exact; they do not
extend the formal instruction guarantees.

The combined replay at that stage passed all 54 cases byte for byte, consumed
all 3,179,360 input packets and rejected missing or extra output. Smoke, the
354-test regression, generic synthesis and strict MkDocs also passed, including
the simulator-time host reads. The FPGA BRAM checks and full replay used
matching RTL and TVS1 harness sources. All five ISPY topology maps were
complete, and all 32 timing cases passed. The external suite remains outside
the repository; use the TVS1 runner described above to generate a fresh matrix.

The three-worker local replay took 358.167 seconds using a prebuilt simulator
while regression ran concurrently; summed case durations were 978.398 seconds.
These are local execution timings, not GitHub Actions usage. A CI pilot must
measure setup, compilation, suite execution and whole-job time on its runner.
Publish the Markdown matrix in the job summary and retain JSON and failure
diagnostics as artefacts, including when the suite fails. Select a durable
external TVS download and checksum before enabling that workflow.

## External TVS2 memory snapshots

Run the external TVS2 suite without copying its boot programs or silicon
outputs into the repository:

```sh
make tvs2 TVS_DIR=/path/to/unpacked/tvs
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs --list
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs --cases adc0 lddevid
python3 scripts/run_tvs2.py --tvs-dir /path/to/unpacked/tvs \
  --reference t805g --device-id T805G --output-dir sim/build/tvs2-t805g
```

The default reference is T425C with `DEVICE_ID=2`. Reference selection does not
change the processor profile: the T805G command compares the existing integer
core with identity 16, without adding an FPU or establishing full T805 support.
All processor simulation and TVS runners accept a numeric `--device-id` or a
named identity such as `T425C` or `T805G`. Simulation and TVS1 retain their
zero default. Names and family ranges share the tracked RTL constants;
`tests/test_device_ids.py` checks stack effects, unsigned values, CLI propagation
and executable-cache isolation. Identity selection enables no extra instructions.
See [Device identity and diagnostic scope](../design/device-identity.md) for
revision evidence and the limits of unmodified FTEST.
Both inventories contain 690 512-byte snapshots. Ordinary tests have zero and
FF prefills; the four HaltOnError recovery tests have only zero-prefill outputs.
The runner rejects missing, extra or incorrectly sized references and requires
complete program/recovery consumption, exactly 512 output bytes, successful
hardware completion and no unexpected output. Every byte is compared unmasked.
Generated files are checked against every inventoried program, reference and
recovery helper, including inputs reached through directory symlinks. The
simulator executable and its companion build manifest are also protected from
output aliases before files are created, removed or overwritten. Malformed
cache manifests trigger rebuilding.

The C++ harness keeps one processor instance for the ordered command-file
sequence. Each case fills all 128 low-page words through Link0 Poke, waits for
the final acknowledged RAM write to complete, resets the processor and loads
the unchanged boot stream. Ordinary loads use Reset; `testpranal0` uses Analyse,
matching the published loader's `-a` option. HaltOnError cases wait 0.2 simulated
seconds, then reset normally before loading the recovery helper. Peek and Poke
commands themselves do not reset the processor. START re-enters bootstrap and
admits those commands while retaining the live context for the next loader
reset. The [reset and silicon-compatibility decision](../decisions.md#reset-and-silicon-compatibility)
summarises the published `tboldr` 1.1.0.0 audit and its historical-version limit.

The external command files refer to a nested `two/tbo/tbo` directory; the
available package uses `two/tbo`. The inventory resolves the available layout
and reports that discrepancy. The `boot_32.tbo` helper is excluded from test
counts. Execution uses one persistent session; `--workers` is accepted for
command compatibility and the report records one effective worker. Filtered
selection replays the ordered prefix through the last selected snapshot, so
START cases retain their genuine predecessor context. Preparation rows receive
complete dumps and validation but are excluded from selected comparison counts.
Per-case cycle limits and a finite session wall deadline bound all transactions.

Generated `results.json` and `results.md` record selected/full coverage, device
identity, source/executable/reference hashes and the first differing byte and
word. Partial case selection cannot establish full acceptance. The completed
ordered comparison passed all 690 snapshots for each identity; the
[silicon-compatibility decision](../decisions.md#reset-and-silicon-compatibility)
explains the reset policy and its reference limits.

Normal `make test` uses original fixtures in `tests/test_tvs2_runner.py`,
`tests/test_tvs2_transport.py`, `tests/test_tvs2_start.py`,
`tests/test_tvs2_move_golden.py` and `tests/test_tvs2_register_tails.py`.
These cover inventory and comparison failures, real poke/peek and low-page
preservation, finite deadlines, incomplete/non-returning boot programs,
identity propagation, START handoff, external-reset/START collision and observed
register tails. They do not
require the external suite. TVS2 has no FP tests; numerical FP validation
uses TVS1 T805G, supplemented by independent state and concurrency fixtures.
