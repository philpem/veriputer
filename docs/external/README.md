# External reference material

Everything in this directory (except this README) is **downloaded reference material** and is
**git-ignored** — most of it is (c) Inmos / SGS-Thomson / STMicroelectronics and must not be
committed or redistributed. Run `scripts/fetch_docs.sh` to populate it.

| File | Source | Purpose |
|------|--------|---------|
| `tis-acwg.pdf` | transputer.net/iset/pdf/tis-acwg.pdf | *Transputer Instruction Set: A Compiler Writer's Guide* — primary ISA reference |
| `tis-acwg-errata.txt` | transputer.net/iset/errata/ | Errata for the above |
| `tis-sum.pdf` | transputer.net/iset/pdf/tis-sum.pdf | Instruction set summary (T805 datasheet ch. 12) |
| `appendix.pdf` / `appendix.html` | transputer.net/iset/appendix/ | *Transputer Instruction Set: Appendix* (1988) |
| `t425.pdf`, `t805.pdf` | transputer.net/ibooks/dsheets/ | Chip datasheets |
| `c011.pdf`, `c012.pdf` | transputer.net/ibooks/dsheets/ | Link adapter datasheets (for the standalone link-adapter clone) |
| `tn29.pdf` | transputer.net/tn/29/ | Dual-In-Line Transputer Modules (TRAMs): Inmos Technical Note 29, 720TCH-029-00 |
| `tn51.pdf` | transputer.net/tn/51/ | Simpler real-time programming with the transputer (timer rates: hi 1 us, lo 64 us) |
| `tn61.pdf` | transputer.net/tn/61/ | Debugging/breakpointing support |
| `ucode.zip` (+ individual `.rom`) | transputer.net/iset/ucode/ | Microcode ROM dumps — **reference/cross-check only, never used in RTL** (Inmos IP) |

Other references (browse, don't mirror here):
- T42 - Transputer in FPGA (Mielke/Zabel/Bruestle, IOS Press 2019) — open VHDL T425; TVS verification methodology
- TPCORE / TPCORE2 (Tokyo Metropolitan University) — FPGA T425 papers
- github.com/nanochess/transputer — T805 emulator + assembler (golden-model cross-check)
- github.com/devzendo/transputer-emulator (Apache-2.0) — golden-model cross-check
- github.com/pahihu/t4 — runs the Inmos Occam 2 Toolset (toolchain path)
- github.com/dg1vs/Transputer-TRAM-TangNano — proof a T805+4 links fits a 20K-LUT FPGA
- OSS CAD Suite (github.com/YosysHQ/oss-cad-suite-build) — no-root fallback for Verilator/Yosys

| `t414b.occ` | transputer.net/iset/occ/ | T414 high-level microcode (occam) — literal CPU semantics; primary golden-model reference |
| JServer (Gavin Crate) | https://sites.google.com/site/transputeremulator/ | T425 microcode listings + explanations |
