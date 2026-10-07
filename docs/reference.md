# References

Primary sources (fetched locally by `scripts/fetch_docs.sh`; copyrighted
material, reference use only):

- *Transputer Instruction Set: A Compiler Writer's Guide* (Inmos 1988,
  `tis-acwg.pdf`) - the primary ISA reference.
- `t414b.occ` - the T414 high-level microcode in occam: the literal
  semantics we implement, and the arbiter for disputes.
- IMS T425 and IMS T805 datasheets.
- IMS C011 and C012 link adapter datasheets (for the clone).
- Technical note 29, the TRAM specification (pinout).
- Microcode ROM dumps (transputer.net) - cross-reference only, never used
  in RTL.

Community projects worth reading:

- [T42 - Transputer in FPGA](https://ebooks.iospress.nl/doi/10.3233/978-1-61499-949-2-525)
  (Mielke, Zabel, Bruestle) - an open VHDL T425; their TVS verification
  methodology inspired ours.
- [TPCORE / TPCORE2](https://transputer.classiccmp.org/documentation/misc/TPCORE2.pdf)
  (Tokyo Metropolitan University) - FPGA T425 papers.
- [nanochess/transputer](https://github.com/nanochess/transputer) - T805
  emulator with assembler and compilers; a second golden-model opinion.
- [devzendo/transputer-emulator](https://github.com/devzendo/transputer-emulator)
  (Apache-2.0) - same, plus the assembler whose encoding vectors validated
  our `tp_isa.py`.
- [pahihu/t4](https://github.com/pahihu/t4) - runs the Inmos Occam 2
  Toolset; our planned compiler path.
- [JServer / transputeremulator](https://sites.google.com/site/transputeremulator/)
  (Gavin Crate) - T425 microcode listings and explanations.
- [dg1vs/Transputer-TRAM-TangNano](https://github.com/dg1vs/Transputer-TRAM-TangNano) -
  proof that T805 + four links fits a 20K-LUT FPGA.

Internal documents:

- `PLAN.md` (untracked) - the project plan and phase gates.
- `FINDINGS.md` (untracked) - errata: discrepancies between sources and the
  corrections we adopted.
