# References and acknowledgements

This page records the documents and tools the implementation was built from,
in Harvard style, and what each one contributed. Every entry links to the
original source; `scripts/fetch_docs.sh` simply mirrors the copyrighted
documents into the git-ignored `docs/external/` folder for offline use.

## Instruction model and ISA descriptions

The execution semantics of the core are taken from the T414 high-level
microcode (item 1 below): a literal occam transcription of the CPU's
instruction procedures. `tools/golden.py` implements it directly, and the RTL
cites the corresponding procedures case by case. The ISA reference (item 2)
and the appendices (item 3) supply the instruction set summary and the
calling/boot conventions.

1. Inmos (1988) *T414 high level microcode*. Occam transcription of the
   T414 CPU microcode, 27 September. [transputer.net](https://transputer.net/iset/occ/t414b.occ)
   (Accessed: October 2026). Local copy: `docs/external/t414b.occ`.

2. Inmos (1988) *Transputer instruction set: a compiler writer's guide*.
   72-TRN-119-05. Hemel Hempstead: Prentice Hall. ISBN 0-13-929100-8.
   [Document](https://transputer.net/iset/pdf/tis-acwg.pdf) and
   [errata sheet](https://transputer.net/iset/errata/tis-acwg-errata.txt)
   (Accessed: October 2026). Local copies: `docs/external/tis-acwg.pdf`,
   `docs/external/tis-acwg-errata.txt`. The errata sheet should be read
   alongside the guide; discrepancies we find independently are recorded in
   `FINDINGS.md`.

3. Inmos (1988) *Transputer instruction set: appendix*.
   [transputer.net](https://transputer.net/iset/appendix/appendix.html)
   (Accessed: October 2026). Local copy: `docs/external/appendix.html`.

4. Inmos (1988) *Transputer instruction set: summary* - chapter 12 of the
   IMS T805 datasheet. [transputer.net](https://transputer.net/iset/pdf/tis-sum.pdf)
   (Accessed: October 2026).

## Hardware descriptions

5. Inmos (1991) *IMS T425 transputer data sheet*.
   [transputer.net](https://transputer.net/ibooks/dsheets/t425.pdf)
   (Accessed: October 2026). Local copy: `docs/external/t425.pdf`.

6. Inmos (1991) *IMS T805 transputer data sheet*.
   [transputer.net](https://transputer.net/ibooks/dsheets/t805.pdf)
   (Accessed: October 2026). Local copy: `docs/external/t805.pdf`.

7. Inmos (1989) *The TRAM specification*. Technical note 29.
   [transputer.net](https://transputer.net/tn/29/tn29.pdf) (Accessed:
   October 2026). Defines the TRAM pinout used for the EP2C5 wrapper: four
   links, `notError`, `Reset`, `Analyse`, 5MHz `ClockIn`, `LinkSpeedA/B`.

8. Inmos (1989) *Support for debugging and breakpointing in transputers*.
   Technical note 61 (72-TCH-061).
   [transputer.net](https://transputer.net/tn/61/tn61.pdf) (Accessed:
   October 2026).

9. SGS-Thomson Microelectronics (1993) *IMS C011 link adapter data sheet*.
   [transputer.net](https://transputer.net/ibooks/dsheets/c011.pdf)
   (Accessed: October 2026). Local copy: `docs/external/c011.pdf`.

10. SGS-Thomson Microelectronics (1993) *IMS C012 link adapter with DMA
    data sheet*. [transputer.net](https://transputer.net/ibooks/dsheets/c012.pdf)
    (Accessed: October 2026). Local copy: `docs/external/c012.pdf`.

11. Inmos (1988) *Transputer microcode ROM dumps* (T425 revision C, T805
    revision D, CPU and FPU). [transputer.net](https://transputer.net/iset/ucode/ucode.zip)
    (Accessed: October 2026). Reference and cross-check only; **never used
    in the RTL** (Inmos intellectual property).

## Tools, validation sources and prior implementations

12. Gumbley, M. (2023) *transputer-macro-assembler*. Apache License 2.0.
    [GitHub](https://github.com/devzendo/transputer-macro-assembler)
    (Accessed: October 2026). **Source of the encoding ground truth**: the
    `TestDirectInstructionEncoder` vectors validate `tools/tp_isa.py`, and
    its encoder documents the Handbook algorithm. Local copies of the
    referenced sources in `docs/external/devzendo/`.

13. Gumbley, M. (2020) *transputer-emulator*. Apache License 2.0.
    [GitHub](https://github.com/devzendo/transputer-emulator) (Accessed:
    October 2026). Planned golden-model cross-check.

14. Graham, I. and King, T. (1990) *The Transputer Handbook*. Hemel
    Hempstead: Prentice Hall. ISBN 0-13-929134-2. The operand-accumulation
    algorithm (p. 24) behind the encoder in item 12 and `tp_isa.py`.

15. Highfield, J. (n.d.) *Transputer emulator*. Distributed via the
    transputer documentation archive; the community reference
    implementation, recommended by item 1's host site. Planned
    golden-model cross-check.

16. Crate, G. (n.d.) *JServer transputer emulator and T425 microcode
    listings*. [Google Sites](https://sites.google.com/site/transputeremulator/)
    (Accessed: October 2026). T425 microcode analyses used as a secondary
    reference.

17. Mielke, U., Zabel, M. and Bruestle, M. (2019) 'T42 - Transputer in
    FPGA', in *Concurrent Systems Engineering Series*, volume 72.
    Amsterdam: IOS Press, pp. 525-533. doi:
    [10.3233/978-1-61499-949-2-525](https://doi.org/10.3233/978-1-61499-949-2-525).
    A binary-compatible open VHDL T425; its TVS verification methodology
    (per-instruction data sweeps against real silicon) inspired our
    golden-model diffing.

18. Tanaka, M., Fukuchi, N., Ooki, Y. and Fukunaga, C. (2011) 'A design of
    transputer core and its implementation in an FPGA', in *Communicating
    Process Architectures 2011*. Amsterdam: IOS Press.
    [transputer.classiccmp.org](https://transputer.classiccmp.org/documentation/misc/TPCORE.pdf)
    (Accessed: October 2026).

19. nanochess (2026) *transputer: T805 emulator, assembler, Pascal compiler,
    operating system, and K&R C compiler*.
    [GitHub](https://github.com/nanochess/transputer) (Accessed: October
    2026). Planned golden-model cross-check.

20. pahihu (2023) *t4: Highfield's Inmos T414/T800 transputer emulator to
    run the Inmos Occam 2 Toolset*.
    [GitHub](https://github.com/pahihu/t4) (Accessed: October 2026). The
    planned compiler path for program-level tests.

21. dg1vs (2025) *Transputer-TRAM-TangNano*.
    [GitHub](https://github.com/dg1vs/Transputer-TRAM-TangNano) (Accessed:
    October 2026). Demonstrates a T805 with four links in a 20K-LUT FPGA;
    our resource-budget sanity check.

22. Wolf, C. et al. (2026) *Yosys open synthesis suite*. Version 0.52.
    [GitHub](https://github.com/YosysHQ/yosys) (Accessed: October 2026).
    The synthesizability gate (`make synth-check`).

23. Snyder, W. et al. (2025) *Verilator*. Version 5.032.
    [GitHub](https://github.com/verilator/verilator) (Accessed: October
    2026). The simulation engine for all RTL verification.

## Acknowledgements

- The transputer documentation archive ([transputer.net](https://transputer.net))
  and the [classiccmp mirror](https://transputer.classiccmp.org) preserve
  the primary documents this project could not exist without.
- Matt Gumbley (DevZendo) published the encoding test vectors and open
  sources that pinned down the instruction encodings, including the nfix
  behaviour recorded in `FINDINGS.md` (F1).
- Claus Meder, Gavin Crate and Michael Bruestle's microcode analyses
  (item 16, item 11's host) document the microinstruction sequences the
  clean-room design is checked against.

!!! note
    If a source disagrees with the independent test vectors, the vectors win
    and the discrepancy is recorded in `FINDINGS.md`. Both the nfix finding
    (F1) and the `cword` condition-shape finding (F2) arose this way.
