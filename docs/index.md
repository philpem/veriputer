# Transputer T425 in Verilog

This project implements the Inmos T425 integer processor in synthesisable
Verilog-2001. Development and verification use Verilator simulation, a Python
golden model and external results recorded from transputer silicon.

The implementation includes integer instructions, two-priority scheduling,
timers, link boot, channel transfers and C011/C012 link adaptors. Optional
integer instructions and faster arithmetic implementations are configurable.
The [HDL user guide](hdl-user-guide.md) explains those choices and their
integration requirements.

Accurate instruction timing covers documented internal-memory and scheduler
paths. It does not certify every instruction or asynchronous response bound.
The physical T425 external memory interface, board integration and placed and
routed timing remain separate work. See the
[Phase 8 design](design/phase8-mem-bus.md) for the external bus proposal.

## Choose a document

| Document | Purpose |
| --- | --- |
| [HDL user guide](hdl-user-guide.md) | Configure a core, connect its interfaces and compare algorithm tradeoffs |
| [Architecture](architecture.md) | Understand execution, memory, scheduling, links and timing contracts |
| [Verification](verification.md) | Run simulation, silicon-vector checks and FPGA mapping checks |
| [Maintenance](maintenance.md) | Follow coding conventions and required gates when changing the design |
| [Glossary](glossary.md) | Look up transputer terms |
| [References and acknowledgements](reference.md) | Find the primary documents and validation sources |
| [Serial BITREV investigation](investigations/bitrev-serial-area.md) | Review the measured reason for retaining parallel reversal |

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
| `rtl/t425/` | Processor, memory, arithmetic units, links and adaptors |
| `tools/tp_isa.py` | Instruction encoding and decoding tables |
| `tools/tpasm.py` | Assembler for test programs |
| `tools/golden.py` | Instruction-level reference model |
| `tb/` | Verilator harnesses and HDL test wrappers |
| `scripts/` | Build, simulation, TVS and synthesis tools |
| `tests/` | Unit tests and assembly corpus |
| `docs/` | User documentation and design notes |
| `PLAN.md` | Working plan and session handoff; local updates remain uncommitted |

The design notes include historical assessments and proposals. Their status
introductions distinguish those records from current RTL behaviour.

!!! note
    The reference microcode and external documents are not part of the RTL.
    Fetch them into the ignored `docs/external/` directory with
    `scripts/fetch_docs.sh`; do not commit copyrighted reference material.
