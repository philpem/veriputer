# Transputer T425 in Verilog

This project implements the Inmos T425 integer processor in synthesisable
Verilog-2001. Development and verification use Verilator simulation, a Python
golden model and external results recorded from transputer silicon.

The implementation includes integer instructions, two-priority scheduling,
timers, link boot, channel transfers and C011/C012 link adaptors. Optional
integer instructions, T805 floating-point execution and faster arithmetic
implementations are configurable.
The [HDL user guide](hdl-user-guide.md) explains those choices and their
integration requirements.

Accurate instruction timing covers documented internal-memory and scheduler
paths. It does not certify every instruction or asynchronous response bound.
The optional attached T425 memory interface implements configuration, refresh
and external DMA ownership. Physical board integration remains unqualified. Historical placed-and-routed
measurements apply only to their recorded source, device and configuration. See the [HDL user guide](hdl-user-guide.md) for the
implemented interface and its integration limits.

## Choose a document

| Document | Purpose |
| --- | --- |
| [HDL user guide](hdl-user-guide.md) | Configure a core, connect its interfaces and compare algorithm tradeoffs |
| [Architecture](architecture.md) | Understand execution, memory, scheduling, links and timing contracts |
| [Verification](verification.md) | Run simulation, silicon-vector checks and FPGA mapping checks |
| [Maintenance](maintenance.md) | Follow coding conventions and required gates when changing the design |
| [Glossary](glossary.md) | Look up transputer terms |
| [References and acknowledgements](reference.md) | Find Harvard citations for primary documents and validation sources |
| [Source errata](reference-errata.md) | Check corrected source readings and their regression evidence |
| [Findings and decisions](decisions.md) | Read what was considered, tested and adopted |

## Start verification

Install Python 3, Verilator 5.x, GNU Make and Yosys. The full test gate includes
syntax, lint, unit tests and the assembly corpus. Run:

```sh
make smoke
make test
make synth-check
```

External TVS data is optional and stays outside the repository. See
[Verification](verification.md) for the directory parameter and result matrix.
Build the documentation with `make docs`; for a strict check, run
`python3 -m mkdocs build --strict`.

## Repository layout

| Path | Contents |
| --- | --- |
| `rtl/t425/` | Processor, memory, arithmetic units, links and public wrappers |
| `rtl/adapters/` | Independent C011/C012 link adaptors |
| `rtl/simulation/` | Simulation compositions and network tops |
| `tools/tp_isa.py` | Instruction encoding and decoding tables |
| `tools/tpasm.py` | Assembler for test programs |
| `tools/golden.py` | Instruction-level reference model |
| `tb/` | Verilator harnesses and HDL test wrappers |
| `scripts/` | Build, simulation, TVS and synthesis tools |
| `tests/` | Unit tests and assembly corpus |
| `docs/` | User documentation and design notes |
| `docs/decisions.md` | Settled findings and design decisions; the [development story](history/development.md) summarises earlier work |

The contracts describe implemented behaviour. Historical measurements elsewhere
identify their original source and configuration; they do not qualify a later build.

!!! note
    The reference microcode and external documents are not part of the RTL.
    Use the public sources on the [References](reference.md) page.
    `scripts/fetch_docs.sh` optionally downloads copies for offline reading;
    those copies are excluded from version control.
