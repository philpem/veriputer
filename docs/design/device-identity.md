# Device identity and diagnostic scope

Device identity preparation precedes the [T805 FPU implementation](t805-fpu-plan.md).
`lddevid` reports a configured number; that number does not select a different
instruction set, reproduce a silicon revision or add an FPU.

## Identity allocations and names

[SGS-Thomson Microelectronics (1995)](../reference.md#sgs-thomson-t400),
section 11.1.1, table 11.3, page 63, allocates these ranges:

| Product | Identity range |
| --- | --- |
| T425 | 0–9 |
| T805 | 10–19 |
| T225 | 40–49 |
| T400 | 50–59 |

The table defines product families, without assigning every individual number
to a published stepping. The tracked ISPY host source,
`third_party/INMOS-ispy/cklib.c`, uses the decimal family and an A–J suffix
convention in `readtp` and `tptostr`. Under that convention, 0 is T425A,
2 is T425C and 16 is T805G. These names describe the identity reported to
diagnostic software. They are not evidence that every allocated revision was
manufactured or that the implementation matches all its behaviour.

The parameter remains independent of `INCLUDE_T800_OPS` and `INCLUDE_T805_FPU`.
Existing defaults remain zero for the processor/model and 2 for TVS2
T425C qualification. A T805 identity used for an integer-reference comparison
does not establish complete T805 support. The qualified integer baseline is
recorded in [TVS2 qualification](../investigations/tvs2-qualification.md).

`rtl/t425/t425_device_ids.vh` defines family minimum/maximum values and named
`DEVICE_ID_T425_A`, `DEVICE_ID_T425_B`, `DEVICE_ID_T425_C` and
`DEVICE_ID_T805_G` constants. Include it inside a module body when using those
names. `tools/device_ids.py` reads that header as the shared source of values.
The processor wrappers and multicore simulation tops expose `DEVICE_ID`;
multicore tops apply the same value to every node.

The simulation, golden trace and TVS runners accept `--device-id T425C`,
`--device-id DEVICE_ID_T425_C` or an unsigned 32-bit number such as
`--device-id 0x2`. Simulation and TVS1 build directories distinguish non-default
IDs; TVS manifests record the selected value and reject a reused executable
with different parameters. TVS1 still selects T425A references; identity
selection does not change its reference corpus. TVS2 reference and identity
selection also remain independent.

## Recommended identity policy

The preferred compatibility identity is **generic T32**, raw unsigned value
`0xFFFFFFC4` (signed −60), conditional on qualification with the intended
bootloaders and FPU-aware software. This is an existing diagnostic software
tag, not a manufacturer allocation or an FPU capability flag. Numeric CLI
selection already works; a proposed `DEVICE_ID_GENERIC_T32` alias remains
future implementation work.

If those compatibility checks require a recognised Inmos family, use the
highest allocated identity in that family:

| Hardware configuration | Fallback ID | Existing RTL/Python constant |
| --- | --- | --- |
| No FPU | 9 | `DEVICE_ID_T425_MAX` |
| FPU present | 19 | `DEVICE_ID_T805_MAX` |

Use numeric `--device-id 9` or `--device-id 19` with the runners; the `_MAX`
constants are not CLI aliases. ISPY displays these values as T425j and T805j.
They are allocation maxima, without evidence of manufactured J revisions or
any promise to reproduce a particular stepping. Keep IDs 2 and 16 for T425C
and T805G reference comparisons. Existing implementation defaults remain
unchanged until the compatibility conditions are resolved.

### ISPY discovery and FTEST selection

The tracked ISPY host source first probes processor word size. Its 32-bit
identification program then tries `lddevid`, with stack sentinels for older
processors. Returning −60 preserves the generic T32 identity. The `class(x)`
macro groups identities by decimal family; `class(-60)` is −60, and
`bpw(-60)` returns four bytes. ISPY consequently loads its normal `CHECK32`
discovery program and reports T32. Generic identity does not bypass discovery.
See `third_party/INMOS-ispy/check.c`, `cklib.c`, `cklib.h` and `checklib.h`.

In [Rabagliati (1991)](../reference.md#inmos-ftest-host), FTEST version 3.0
dispatches functional routines through `switch (class(p->tptype))`. It has
neither a T32 case nor a default. Generic T32 therefore skips **all functional
routines**, leaves the processor untested and prints neither `(OK)` nor
`(BAD)`. This conclusion comes from source inspection; the historical DOS
executables have not been exercised. Family IDs 9 and 19 still select their
respective family tests, including internal microcode tests.

### Bootloader and FPU qualification boundary

The [generic identity evidence record](../investigations/generic-t32-identity.json)
records successful ISPY 3.25 single-node discovery and a serial-bootstrap
program whose five committed instructions match the golden trace, both using
`0xFFFFFFC4`. These checks establish the current integer boot paths only.
The inspected ISPY loader accepts the generic four-byte word size; its program
transfer does not require an FPU family identity.

Generic T32 conveys no FPU capability. Before changing defaults, qualify
representative integer and FP payloads with the intended loaders and tools,
checking explicit FP target selection or capability discovery rather than
assuming it follows from the generic identity. Numerical FPU execution is not
implemented, so that qualification remains pending. Use the family fallback if required.

**Open question: dynamic configuration.** Software that chooses between FPU
and non-FPU program images from the reported processor type needs separate
qualification. Establish how the intended configurator handles generic T32:
whether it selects a non-FPU image, rejects the processor, or supports an
explicit capability override. Exercise image selection and loading on both
hardware configurations, then execute a representative selected payload. No
dynamic configurator has been qualified by the current ISPY and serial-boot
checks. If family recognition is required, qualify the 9/19 fallback policy
with that configurator before choosing deployment defaults.

## FTEST applicability

The original [Inmos functional test sources](../reference.md#inmos-ftest-source)
exercise more than architectural instruction results. In `test425a.occ`,
`CmuxT425a` selects internal microwords, then reads conditional-multiplexer
status with `testlds`. For example, its first `LSUMadd` test emits the bytes
`28 2f fe`: secondary opcode `0x8fe` selects microword `0x0fe` in step mode,
before checking status. Other tests
explicitly use `STEP` on internal division and shifting paths.

This implementation has an instruction FSM and iterative arithmetic units,
without the Inmos ROM or its microword address space. It implements selected
register-test operations, but does not implement arbitrary microword `STEP`.
Consequently, the internal datapath portion of FTEST cannot run unchanged.
Matching the reported device identity cannot make those tests applicable.
Implementing a no-op or fabricated status response would not validate the
datapath that those tests intend to exercise.

Architectural instruction tests can remain useful when separated from the
internal tests. `AluTX` in `testt32a.occ` and `MoveTX` in `testt32b.occ` are
candidates. Do not classify entire source files as architectural: `DpathTX`
and `TimeTX` also use `STEP REV`. The FPU sources add internal test-register
packets and an `fpentry` selector 556 for stepping `fpusave`; ordinary FP
loads/stores cannot substitute for those interfaces. `test80xd.occ` contains
numerical routines worth reviewing separately after the FPU is implemented.

Full unmodified FTEST acceptance is not a prerequisite for the
FPU. Use complete applicable TVS1 numerical cases, TVS2 integer snapshots and
original fixtures for FP state, concurrency and preemption. The T400
datasheet's machine-level breakpoint stepping, section 11.4, is a separate
facility from arbitrary internal microword execution.

## Revision investigation and remaining work

The [recorded ROM audit](../investigations/device-stepping-rom-audit.json)
pins the externally published dump archive and member hashes. Comparing
unique address/microword records, excluding comments, found:

| Comparison | Dump differences |
| --- | --- |
| T425B versus T425C CPU | Only `lddevid` entry `0x17c`; identity changes from 1 to 2 |
| T805D versus T805G CPU | Only `lddevid` entry `0x17c`; identity changes from 13 to 16 |
| T805D versus T805G FPU | Identical 384 entries |
| T800C versus T800D CPU | Identical 720 entries |
| T800C versus T800D FPU | Three changed entries: `0x0ad`, `0x0fe`, `0x0ff` |

These observations come from recovered ROM dumps, not manufacturer errata.
The T800D FPU dump also matches the supplied T801B and T805D/G FPU dumps.
The original `test80xc.occ` source, its remainder revision comment around
lines 985–992, documents
different remainder results for T800C and T800D or later. That is a useful
behavioural discriminator to investigate before choosing FP edge-case policy;
the three ROM changes have not each been assigned a verified functional effect.

Compare recovered microcode as reference evidence only; do not embed ROM
contents in RTL. A difference in a dumped ROM can identify a sequence worth
investigating. Identical ROMs cannot establish identical silicon: link engines,
memory interfaces, datapath logic and physical characteristics also matter.

Before adopting a revision-dependent compatibility policy, identify a primary
erratum or a reproducible behavioural difference, add a discriminating test
and document its scope. Keep family identity, revision naming, instruction
semantics, timing and physical compatibility as separate claims.

[Inmos (1987)](../reference.md#inmos-customer-update-1987) published an actual
customer update containing T800A errata and an A-to-B differences section.
Its readable sections identify external-memory preset, hard-channel concurrency
and RAM retention problems, demonstrating why ROM comparison alone is
insufficient. The transcript loses operators in FP formulae and does not
support a precise reading of the A-to-B change table. This investigation did
not locate manufacturer T425B/C or T805D/G errata or a complete stepping log.
Resolve those gaps with primary documents or discriminating tests before
adding revision-dependent behaviour.

## Validation scope

The [identity qualification record](../investigations/device-identity-qualification.json)
pins targeted TVS2 reports and their source/build manifests. Both zero/FF
`lddevid` snapshots pass against T425C with ID 2 and T805G with ID 16, using
the ordered preparation prefix. These are focused checks, not a new full
690-case qualification. ISPY reports `T425c-20` and the exact single-node
link map with ID 2.

`tests/test_device_ids.py` checks unsigned identities, integer-stack effects,
named CLI selection, simulation/TVS cache isolation and real RTL/golden trace
agreement through ordinary entry and serial bootstrap. Existing serial tests
retain default-ID coverage. No revision-specific behaviour or FPU execution
is qualified by these checks.
