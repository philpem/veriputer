# Host-link transports

Veriputer uses two different host interfaces. The TVS harnesses drive the
simulated link lanes directly. ISPY uses a socket adapter implementing its
host LINK API. A separate historical TBOLDR mock helped establish loader
behaviour; it is not required to build or run either harness.

## TBOLDR and the lifecycle audit

Brüstle's `tboldr` loads a boot stream through a host link backend. Its command
sequence matters to TVS2 because Reset, Analyse and retained RAM/process state
change the snapshots observed by the next program. The inspected release was
`tboldr` 1.1.0.0, built on 26 September 2022; see
[Brüstle (2022)](../reference.md#brustle-host-tools).

An authored `linkio.so` test double logged the published loader's API calls.
Ordinary loading called OpenLink, ResetLink, WriteLink and CloseLink; `-a`
substituted AnalyseLink. A separate libusb interceptor checked the published
LINKUSB backend's subsystem-reset operations without opening hardware. Those
observations established the loader lifecycle used by the ordered TVS2 runner.
They did not test data transfer to the RTL or establish the identity of the
executable used for the original silicon captures.

The audit mock fabricated zero-filled read results and stubbed readiness/error
queries. Its loader signatures were inferred rather than taken from an SDK.
It had no simulator bridge and was removed after the lifecycle findings were
incorporated into the runner. No current test depends on that audit workspace.

## What the TVS harnesses actually use

`scripts/run_tvs1.py` builds and invokes `tb/tb_tvs1.cpp`, which feeds the boot
program and input packets into the RTL's parallel link and collects output.
`scripts/run_tvs2.py` uses `tb/tb_tvs2.cpp` to execute the command-file sequence
in one persistent processor instance: Poke prefill, completion of accepted
writes, Reset or Analyse, load, execution and Peek. These drivers implement the
required wire/lifecycle behaviour themselves; they do not load `linkio.so` or
invoke the external `tboldr` executable.

The external TVS programs and silicon reference data remain required inputs.
The optional historical audit mock is not. See the
[TVS1](../verification/silicon.md#external-tvs1-silicon-references) and
[TVS2](../verification/silicon.md#external-tvs2-memory-snapshots) replay instructions.

## ISPY's implemented socket transport

`tb/verilatorlink.c` implements the INMOS ISPY LINK API and is compiled with
the pristine ISPY sources. Simulator harnesses such as `tb/tb_ispy.cpp` expose
a parallel link through an AF_UNIX stream socket. The transport, protocol and
fixtures are tracked in veriputer; no sibling transport workspace is needed.
The ISPY API and the inferred TBOLDR ABI have different signatures and return
conventions, so their libraries are not interchangeable.

The protocol uses little-endian fields. The maintained implementation in
`tb/verilatorlink.c` and `tb/ispy_read_protocol.h` defines these frames:

| Frame | Purpose |
| --- | --- |
| `D`, 16-bit length, payload | Write bytes towards the simulated link |
| `V` / `v` | Negotiate protocol version 1 |
| `r`, 32-bit count, 64-bit microsecond duration | Request a read with a simulated-time deadline |
| `d`, length, payload; then `t`, length 1, status | Return data and completion/expiry status |
| `P` / `p` | Query read readiness without consuming bytes |
| `R` | Reset |
| `A` | Pulse Analyse |
| `E` / `e` | Query the Error pin |
| `Q` | End the simulator session |

Read expiry follows simulated time; a wall-clock watchdog bounds a broken or
stalled host connection. The socket name comes from OpenLink's name, then
`ISPYSOCK`, then `/tmp/t425-ispy.sock`. Existing ISPY tests check exact network
maps and transport deadline behaviour; see
[Verification](../verification.md).

## Requirements for a future TBOLDR simulator backend

Running the actual loader, Peek and Poke executables against the simulator
would need a separate adapter for their ABI. It must preserve processor/RAM
state across client reconnects, acknowledge consumption rather than merely
socket acceptance, drain Poke writes before Reset, and implement the reviewed
Analyse/reset sequence. `tb/tb_ispy.cpp` currently ends its session on client
close; its Analyse pulse alone is not that loader sequence.

Such a backend would require explicit partial-transfer, timeout, readiness and
error semantics. It would belong in veriputer if adopted by its harnesses.
The current TVS runners already provide the required validation path, so no
TBOLDR socket backend is necessary for their operation.
