# References and acknowledgements

These references support the instruction model, hardware interfaces, verification
and documentation. Entries are alphabetical by author and use Harvard
author–date notation. Letter suffixes distinguish works by the same author with
the same year or no known date. Dates identify the cited edition where known;
`n.d.` means that a publication date has not been established. Online references
were accessed in October 2026.

The T414 transcription supplies instruction procedures. Hardware data sheets
supply device-specific behaviour, and independent encoders and implementations
provide cross-checks. Resolve disagreements by comparing primary descriptions
with independent encoding or silicon results; include the evidence and resulting
decision in the published design or verification documentation.

## Source errata

The [Source errata](reference-errata.md) page records errors and ambiguous
readings that affect this implementation. It identifies each source location,
our corrected interpretation and the tracked test evidence. Compatibility
choices for undefined results are labelled separately from source errors.

## Other useful documents and tools

| Resource | What it is useful for | Obtain it |
| --- | --- | --- |
| ACWG instruction manual, summary and published errata | Stack effects, instruction domains and documented timings | Reference downloader below |
| T414 high-level microcode transcription and Harriman appendix | Scheduler/channel procedures, START and test-instruction interpretation | Reference downloader below |
| T425/T805 datasheets | Device pins, clocks, memory configuration and external bus protocol | Reference downloader below |
| C011/C012 datasheets and technical notes 29/51/61 | Host adaptors, TRAM conventions and debugging interfaces | Reference downloader below |
| Recovered ROMs and decoded listings | Cross-checking reference interpretations; never implementation ROMs | Reference downloader and [microcode comparison tools](https://github.com/philpem/transputer-microcode-comparison) |
| D7205A Occam toolset and pahihu t4 emulator | Compiling the end-to-end Occam fixtures and checking the bootstrap/model against an independent emulator | Pinned installer below |
| Michael Brüstle's TVS | Comparing RTL results with real transputer silicon captures | Request the suite from Michael; supply its unpacked path |

### Download reference documents

```sh
bash scripts/fetch_docs.sh
# Or choose a local directory outside the checkout:
bash scripts/fetch_docs.sh /path/to/reference-documents
```

The default destination is ignored `docs/external/`. Existing nonempty files
are reused; downloads are not needed for ordinary builds. These are the
publishers' reference materials and retain their original attribution and
rights. Do not commit them or use recovered microcode as RTL.

### Install the optional Occam toolchain

On Linux x86-64 with Python 3.12 or later:

```sh
python3 scripts/setup_occam.py
bash scripts/build_occam.sh compute
make test-one T=tests.test_occam_virtual
make test-one T=tests.test_occam_btl
```

The installer downloads t4's Linux executable and the D7205A distribution from
[pahihu/t4](https://github.com/pahihu/t4) at pinned revision
`2f1bade58941c8e8f810a260d933b77714288bae`, verifying both SHA-256 digests.
It installs under `~/.local/opt/t4` and `~/d7205` and writes
`~/.local/opt/t4-env.sh`. It refuses to overwrite an existing installation.
These third-party binaries and compiler libraries remain outside Git. The
upstream distribution documents its authorship and toolset origin.

For a separate installation, pass `--root /path/to/installation-home` and set
`VERIPUTER_OCCAM_ENV` to that root's `.local/opt/t4-env.sh` when invoking
`build_occam.sh`. The existing test modules check the default home locations.
Other host architectures need a separately built or supported t4 executable;
the pinned installer deliberately rejects them.

Hosted CI's HDL setup installs Verilator, Yosys, Icarus Verilog and ordinary
build packages.
The manual **regression** and **full** selections additionally run the Occam
installer before `make test`. Routine quick checks do not install the compiler.
The separate toolchain-cache diagnostic measures HDL APT packages, not Occam.
Without the optional compiler, local Occam fixtures report skips; those skips
are not evidence of compiled-program acceptance.

### Obtain TVS separately

Ask Michael Brüstle for the suite and retain it as distributed. It is not
bundled here, downloaded by the reference script or reconstructed from our
fixtures. Unpack it outside the checkout and pass its root to the runners:

```sh
make tvs1 TVS_DIR=/path/to/unpacked/tvs
make tvs2 TVS_DIR=/path/to/unpacked/tvs
```

The expected root contains the original `one/` and `two/` directories. The
runners read programs, inputs and reference outputs in place; generated
results go to the checkout's ignored build area. Use the
[verification guide](verification/silicon.md#external-tvs1-silicon-references) for
profile selection and full-suite acceptance. The optional hosted TVS workflow
requires a maintainer-provided private archive and checksum; it does not
provide public access to the suite.

## Bibliography

<a id="acorn-style"></a>

Acorn Computers (1991) *Acorn technical publications style guide*. Issue 2, July.
Available at: [Centre for Computing History
catalogue](https://www.computinghistory.org.uk/det/34494/Acorn-Technical-Publications-Style-Guide/).
The original prose guide behind the documentation skill.

<a id="brustle-linkusb"></a>

Brüstle, M. (2014) *LINKUSB hardware description: a device driver writer's guide*.
Mike's Technical Note 3, April; revision 7 January 2025. Available at:
[author's hardware guide](https://www.transputer.net/tn/m03/mbtch003.html).
Sections 2.3.1 and 4.2.4 identify subsystem Reset/Analyse pins and distinguish
external Reset control from interface initialisation.

<a id="brustle-host-tools"></a>

Brüstle, M. (2022) *Transputer host utilities*. Software build 26 September;
`tboldr` version 1.1.0.0 and Peek/Poke version 1.0.0.6. Available at:
[author's binary archive](https://bin.transputer.net/bin2/bin.zip).
The [reset findings](decisions.md#reset-and-silicon-compatibility) summarise
mocked API observations and source-ROM audits. This identifies the inspected
release; the original capture executable was unavailable. Detailed audit
inventories remain in Git history.

<a id="inmos-t414-microcode"></a>
<a id="inmos-microcode"></a>

Brüstle, M. (n.d.) *T414 high-level microcode*. Occam transcription based on Roger
Shepherd’s transputer specification of 27 September 1988. Available at: [transputer.net
transcription](https://transputer.net/iset/occ/t414b.occ). The transcription date is
unknown; 1988 dates the underlying specification. The main source for instruction
procedures in the golden model and RTL.

<a id="crate-jserver"></a>

Crate, G. (n.d.-a) *JServer transputer emulator*. Available at: [author’s project
site](https://sites.google.com/site/transputeremulator/). Secondary reference for T425
microcode analysis.

<a id="crate-t425-decoded"></a>

Crate, G. (n.d.-b) *T425 uCode complete listing decoded*. Available at: [decoded
listing](https://sites.google.com/site/transputeremulator/Home/t425-ucode-complete-listing-decoded).
Secondary reference for microinstruction sequencing.

<a id="crate-t425-columns"></a>

Crate, G. (n.d.-c) *T425 uCode magic*. Available at:
[author's analysis and column definitions](https://sites.google.com/site/transputeremulator/Home/t425-ucode-magic).
Register-write, shift and feedback control definitions for cross-checking the
recovered CPU ROM; no ROM contents are used as RTL implementation code.

<a id="dg1vs-tangnano"></a>

dg1vs (n.d.) *Transputer-TRAM-TangNano*. Available at: [GitHub
repository](https://github.com/dg1vs/Transputer-TRAM-TangNano). FPGA implementation used
for resource-budget comparisons.

<a id="graham-king-handbook"></a>

Graham, I. and King, T. (1990) *The transputer handbook*. Hemel Hempstead: Prentice
Hall. ISBN 0-13-929134-2. Available at: [archived
book](https://www.transputer.net/iset/isbn-013929134-2/tthb.pdf). Describes the
operand-accumulation algorithm used by the assembler.

<a id="gumbley-emulator"></a>

Gumbley, M. (n.d.-a) *transputer-emulator*. Available at: [GitHub
repository](https://github.com/devzendo/transputer-emulator). An independent emulator
available for golden-model cross-checks.

<a id="gumbley-assembler"></a>

Gumbley, M. (n.d.-b) *transputer-macro-assembler*. Available at: [GitHub
repository](https://github.com/devzendo/transputer-macro-assembler). Its
`TestDirectInstructionEncoder` vectors validate the instruction encodings in
`tools/tp_isa.py`.

<a id="inmos-appendix"></a>
<a id="harriman"></a>

Harriman, G. (1988) *Transputer instruction set: appendix*. 29 November. Available at:
[archived appendix](https://transputer.net/iset/appendix/appendix.html). Describes
`start`, `testhardchan` and internal register test instructions.

<a id="highfield-emulator"></a>

Highfield, J. (n.d.) *Transputer emulator*. Available at: [maintained t4
derivative](https://github.com/pahihu/t4). The derivative credits Highfield’s original
emulator; see the separate pahihu entry for the tool used by this project.

<a id="inmos-compiler-guide"></a>
<a id="inmos-acwg"></a>
<a id="inmos-compiler-writers-guide"></a>

Inmos (1988) *Transputer instruction set: a compiler writer’s guide*. 72-TRN-119-05.
Prentice Hall. ISBN 0-13-929100-8. Available at: [archived
guide](https://transputer.net/iset/pdf/tis-acwg.pdf). Read with the [published errata
sheet](https://transputer.net/iset/errata/tis-acwg-errata.txt).

<a id="inmos-debug"></a>

Inmos (1989) *Support for debugging/breakpointing in transputers*. Technical note 61,
72-TCH-061, January. Available at: [archived technical
note](https://transputer.net/tn/61/tn61.pdf). Defines breakpoint and debugging
instructions.

<a id="inmos-trams"></a>

Inmos (n.d.-a) *Dual-in-line transputer modules (TRAMs)*. Technical note 29,
72-TCH-029-00. Available at: [archived technical
note](https://transputer.net/tn/29/tn29.pdf). Defines TRAM pinouts and electrical
interfaces.

<a id="inmos-microcode-roms"></a>

Inmos (n.d.-b) *Transputer microcode ROM dumps*. T425 revision C and T805 revision D.
Available at: [archive](https://transputer.net/iset/ucode/ucode.zip), [T425
ROM](https://transputer.net/iset/ucode/t425c.rom) and [T805
ROM](https://transputer.net/iset/ucode/t805d.rom). Used for reference and cross-checks;
the RTL does not include the ROM contents.

<a id="lowrisc-verilog"></a>
<a id="lowrisc"></a>

lowRISC (n.d.) *Verilog coding style guide*. Available at: [official style
guide](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md). RTL
conventions follow this guide with the Verilog-2001 deviations described in
[Maintenance](maintenance.md).

<a id="may-prefix-patent"></a>

May, M.D. (1988) *Microcomputer with prefixing functions*. US patent US4724517A,
published 9 February; filed 16 November 1983. Available at: [published
patent](https://patents.google.com/patent/US4724517A/en). Describes prefix functions and
instruction fetching.

<a id="mielke-t42"></a>

Mielke, U., Zabel, M. and Bruestle, M. (2019) ‘T42 – Transputer in FPGA’, in
*Communicating process architectures 2017 & 2018*. Concurrent Systems Engineering
Series, vol. 72. Amsterdam: IOS Press, pp. 525–533. Available at:
[doi:10.3233/978-1-61499-949-2-525](https://doi.org/10.3233/978-1-61499-949-2-525).
Prior T425 implementation and verification reference.

<a id="nanochess-transputer"></a>

nanochess (n.d.) *transputer*. Available at: [GitHub
repository](https://github.com/nanochess/transputer). T805 emulator, assembler,
compilers and operating system available for independent cross-checks.

<a id="packer-timers"></a>

Packer, J. (1988) *Simpler real-time programming with the transputer*. Inmos technical
note 51, 72-TCH-051-00, May. Available at: [archived technical
note](https://transputer.net/tn/51/tn51.pdf). Describes the two timer rates and
scheduling behaviour.

<a id="pahihu-t4"></a>

pahihu (n.d.) *t4: Highfield’s Inmos T414/T800 transputer emulator to run the Inmos
occam 2 toolset*. Available at: [GitHub repository](https://github.com/pahihu/t4). Runs
the occam toolchain used for integration tests.

<a id="philpem-doc-style"></a>
<a id="philpem"></a>

philpem (2026) *Technical documentation style guide*. `tech-doc-style` skill. Available
at: [published skill](https://gist.github.com/philpem/471686267a8a714cc6aa6c522a55ac6f).
Adapts the Acorn guide for documentation prose. This project uses Harvard author–date
references.

<a id="sgs-thomson-c011"></a>

SGS-Thomson Microelectronics (1995a) *IMS C011: link adaptor*. 42 1412 08, July.
Available at: [archived data sheet](https://transputer.net/ibooks/dsheets/c011.pdf).
Defines the serial protocol and two parallel interface modes.

<a id="sgs-thomson-c012"></a>

SGS-Thomson Microelectronics (1995b) *IMS C012: link adaptor*. 42 1413 05, September.
Available at: [archived data sheet](https://transputer.net/ibooks/dsheets/c012.pdf).
Defines the link adaptor’s memory-mapped registers and interrupt interface.

<a id="sgs-thomson-t400"></a>

SGS-Thomson Microelectronics (1995) *IMS T400: low-cost 32-bit transputer with
2 links*. 42 1452 05, July. Available at: [archived data
sheet](https://www.transputer.net/ibooks/dsheets/t400.pdf). Section 11.1.1,
page 63, allocates the `lddevid` product identity ranges.

<a id="inmos-ftest-source"></a>

Inmos (n.d.) *Transputer functional test sources*. Available at: [archived
Occam source directory](https://wotug.org/parallel/vendors/inmos/archive-server/checkocc/).
`test425a.occ` includes internal microword tests; `checklib.occ` defines
support tags and constants. The archive date does not establish a release date.

<a id="inmos-ftest-host"></a>

Rabagliati, A. (1991) *FTEST: transputer functional test*. Version 3.0,
25 January. Inmos. Available at: [archived host source](https://wotug.org/parallel/vendors/inmos/archive-server/checksrc/ftest.c)
and [supporting source directory](https://wotug.org/parallel/vendors/inmos/archive-server/checksrc/).
The family dispatcher leaves generic T32 processors untested.

<a id="inmos-customer-update-1987"></a>

Inmos (1987) *Customer technical update*. Issue 1, March, 72-TRN-124-00.
Available at: [archived document transcript](https://manualzilla.com/doc/5974913/custom-technical-update).
Manufacturer errata for early transputers, including T800A. Some scanned
formulae and the revision-change table are not legible in the transcript.

<a id="sgs-thomson-t425"></a>
<a id="inmos-t425"></a>

SGS-Thomson Microelectronics (1996a) *IMS T425: 32-bit transputer*. 42 1426 07,
February. Available at: [archived data
sheet](https://transputer.net/ibooks/dsheets/t425.pdf). Primary hardware reference for
pins, boot, memory, links and instruction coverage.

<a id="sgs-thomson-t805"></a>
<a id="inmos-t805"></a>

SGS-Thomson Microelectronics (1996b) *IMS T805: 32-bit floating-point transputer*. 42
1440 06, February. Available at: [archived data
sheet](https://transputer.net/ibooks/dsheets/t805.pdf). Related-device reference; its
floating-point unit defines the optional T805 extension enabled by
`INCLUDE_T805_FPU`.

<a id="sgs-thomson-isa-summary"></a>

SGS-Thomson Microelectronics (1996c) *Transputer instruction set summary*. Chapter 12 of
the IMS T805 data sheet. Available at: [archived
chapter](https://transputer.net/iset/pdf/tis-sum.pdf). Summarises instruction encodings
and product coverage.

<a id="snyder-verilator"></a>

Snyder, W. et al. (n.d.) *Verilator*. Version 5.032. Available at: [official
repository](https://github.com/verilator/verilator). Simulation and lint engine used for
RTL verification.

<a id="tanaka-tpcore"></a>

Tanaka, M., Fukuchi, N., Ooki, Y. and Fukunaga, C. (2004) ‘Design of a transputer core
and implementation in an FPGA’, in *Communicating process architectures 2004*.
Amsterdam: IOS Press, pp. 361–372. Available at: [conference programme and paper
links](https://www.wotug.org/cpa2004/programme.shtml). Prior T425 FPGA core.

<a id="wolf-yosys"></a>

Wolf, C. et al. (n.d.) *Yosys open synthesis suite*. Version 0.52. Available at:
[official repository](https://github.com/YosysHQ/yosys). Used by the synthesisability
gate.

## Acknowledgements

Michael Brüstle maintains the [transputer documentation archive](https://transputer.net),
with a [ClassicCmp mirror](https://transputer.classiccmp.org). These archives
preserve the primary documents used throughout the project.

Matt Gumbley (DevZendo) published encoding test vectors and open sources that
helped establish the instruction encodings. Claus Meder, Gavin Crate and Michael
Brüstle’s microcode analyses provide secondary checks on instruction sequencing.
