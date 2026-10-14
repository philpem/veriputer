# T425 release qualification

## Scope and revision

Revision `d8e3870` was qualified on 13 October 2026 with both frozen profiles
from the [verification guide](../verification.md#frozen-release-qualification).
This validates instruction results and network discovery in simulation. It does
not establish electrical link timing, routed maximum clock frequency or board
operation.

TVS used the external T425A silicon vectors with full byte-exact comparison.
The suite remained outside the repository. ISPY used an external tick every
20 processor clocks and zero extra link delay. Stock and fast profiles both
used accurate instruction timing and 1024 coupled RAM words.

## Local results

| Profile | TVS cases | Input packets | Exact ISPY maps | TVS build | TVS replay |
|---|---:|---:|---:|---:|---:|
| Stock | 54/54 | 3,179,360 | 5/5 | 11.475 s | 496.558 s |
| Fast | 54/54 | 3,179,360 | 5/5 | 11.543 s | 492.328 s |

The five topologies were single, line, ring, ring3 and fully connected (`all`).
Each map matched every node and link, and both the host and simulator exited
successfully. Both TVS profiles passed all 6,358,720 input packets in total.
The complete local run took 1469.409 s (24.490 min), including model builds and
ISPY. Concurrent case wall times must not be added to estimate elapsed runtime.

The source tree used for builds was clean. Source, suite and executable hashes
remained unchanged through the run. The tables above preserve the aggregate outcome; the
local per-case matrices
are not part of the checkout. TVS enabled the optional T800 integer group;
the production ISPY wrappers kept it disabled.

## Hosted pilot

The [hosted pilot](https://github.com/philpem/veriputer/actions/runs/38403317655)
uses the same revision and profiles on Ubuntu 24.04. Its external archive is
obtained through a repository secret and verified with a pinned checksum.
Both profiles passed all 54 TVS cases and all five ISPY maps on the hosted
runner. Sources, suite files and executables remained unchanged. The runner had
two logical CPUs. API job timestamps measured 51.617 wall minutes; this is runner
occupancy, not a reading of the account billing dashboard.

| Profile | TVS build | TVS replay | Exact ISPY maps |
|---|---:|---:|---:|
| Stock | 18.507 s | 1085.483 s | 5/5 |
| Fast | 26.228 s | 1074.049 s | 5/5 |

The combined profile step took 3064 s. Simulator installation took 17 s and
archive retrieval/checksum verification took 4 s. These measurements justify
keeping the full run as an explicit release gate. Parallel profile jobs could
reduce elapsed waiting time, but would not remove their combined compute cost.

## Follow-up

Use hosted job and step timestamps to separate setup, build and replay costs
before deciding how often to request qualification. Full TVS remains manual or
a release checkpoint because Actions minutes and developer wait time are limited.
Do not make this run a required PR gate or enable a periodic schedule by default. The
later [configurable external-memory work](../design/configurable-memory-interface.md)
implements an attached pin controller, reset/link readiness, refresh and DMA.
Clock and pad qualification, exact post-configuration delay and reserved-state
address remapping remain separate work; these qualification results predate it.

## CI setup findings

The first ordinary CI run exposed two setup requirements. Test jobs need the
pinned ISPY submodule because the host transport tests compile against its
`linkio.h`. Checkout now requests submodules explicitly.

The FPGA gate requires Yosys detailed loop checking. Ubuntu 24.04's packaged
Yosys 0.33 lacks that option. The FPGA job uses the official
[OSS CAD Suite release of 12 October 2026](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-10-12)
,
with a pinned setup action and an executable capability check. Its Yosys version
is 0.69+276. The gate exports the selected design to JSON, excluding device-library
models containing processes, and retains its connectivity and loop assertions.
The complete pinned-tool local FPGA matrix passed. Failure logs and resource
reports are retained as hosted artefacts.

Verilator 5.020 also omitted instrumentation for a forced engine output wire in
the original RAM-boundary fixture. The replacement sends genuine boot-link peek
requests and checks request addresses, internal/external routing and returned
bytes. It passes both 5.020 and 5.032 without changing production RTL.

## Targeted PR measurement

The [short hosted run](https://github.com/philpem/veriputer/actions/runs/38416671008)
at revision `cf5e210` passed. Its workflow changes selected RAM geometry and CI
selection checks, plus three real chip programs. All 15 tests ran without skips.
The check body took 52.263 s; the job occupied the runner for 95 s, and time from
trigger to the last job's completion was 98 s. Full regression, synthesis and
packaging jobs were skipped. No full TVS or ISPY matrix ran on this push.

This establishes a measured short feedback path for this change set. Other
instruction changes select different tests; shared-core changes deliberately
broaden trace coverage. CI publishes the selected scope instead of implying
that every PR runs an identical test set. The temporary qualification-branch
push trigger was retired after this measurement; routine CI uses PRs and main
pushes, with explicit manual choices for deeper checks.
