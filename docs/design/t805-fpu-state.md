# T805 FPU stack and rounding contract

This contract covers tagged floating-point register state, raw loads and stores,
stack manipulation and rounding selectors. The integrated numerical engines,
CPU/FPU overlap and auxiliary priority state are described in the
[numerical contract](t805-fpu-numerics.md). All 432 FP-related TVS1 T805G
cases and synthesis pass; the full repository regression passes 744 tests without skips.
The historical 140-case state milestone keeps its separate scope in the
[FPU implementation plan](t805-fpu-plan.md).

The primary sources are [Inmos (1988)](../reference.md#inmos-acwg), sections
7.2–7.5, 9.2 and appendix G, and
[SGS-Thomson Microelectronics (1996b)](../reference.md#sgs-thomson-t805),
sections 3.3 and 12.6–12.9. Page references below use printed page numbers.

## Registers and representation

The floating-point stack has three registers, `FA`, `FB` and `FC`. Each contains
a floating-point value and a single- or double-length tag. Loads push the old
`FA` into `FB` and the old `FB` into `FC`; stores pop `FB` into `FA` and `FC`
into `FB`. There is no architectural stack-depth counter in this contract
(Inmos, 1988, sections 7.2–7.4, pp.50–52; appendix G.1–G.2, pp.149–150).

The implementation represents each value as its raw IEEE binary32 or binary64
encoding with a precision tag of 32 or 64. A binary32 value occupies the low
32 bits of the implementation's 64-bit value field. Moves preserve those bits,
including signed zero, subnormals and NaN payloads, without using host
floating-point arithmetic. No-round conversion can also retain an internal
53-bit significand behind visible single-length bits until later arithmetic
rounds it. Stack moves and auxiliary saves preserve that shadow; the version 1
observer reports stored-format bits only. This is an implementation
representation: appendix
G.1 defines abstract `unpack.sn`, `unpack.db`, `pack.sn` and `pack.db` operations
and does not prescribe a physical bit layout for single-length values inside
the chip's registers (Inmos, 1988, p.149).

In the tables, unprimed names denote the values before the instruction and
tuples list registers after it. `U` means architecturally undefined. An omitted
state component is unchanged, following the specification convention in
appendix F.2 (Inmos, 1988, p.128). The model retains existing tail contents as a
deterministic choice for undefined slots; callers must not treat those retained
values as architectural guarantees.

## Raw stack movement

Operation codes are hexadecimal secondary `opr` codes. `load32(p)` and
`load64(p)` produce values with the corresponding precision tags. Every
instruction in this table resets rounding to nearest and leaves `FP_Error`
unchanged (Inmos, 1988, appendix G, pp.150–152,155).

| Instruction | Code | Integer `(A', B', C')` | Floating-point `(FA', FB', FC')` | Memory action |
|---|---|---|---|---|
| `fpldnlsn` | `8E` | `(B, C, U)` | `(load32(A), FA, FB)` | Read one word |
| `fpldnldb` | `8A` | `(B, C, U)` | `(load64(A), FA, FB)` | Read two words |
| `fpldnlsni` | `86` | `(C, U, U)` | `(load32(A + 4B), FA, FB)` | Read one indexed word |
| `fpldnldbi` | `82` | `(C, U, U)` | `(load64(A + 8B), FA, FB)` | Read one indexed double; see discrepancy below |
| `fpldzerosn` | `9F` | `(A, B, C)` | `(+0 binary32, FA, FB)` | None |
| `fpldzerodb` | `A0` | `(A, B, C)` | `(+0 binary64, FA, FB)` | None |
| `fpstnlsn` | `88` | `(B, C, U)` | `(FB, FC, U)` | Write binary32 `FA` at `A` |
| `fpstnldb` | `84` | `(B, C, U)` | `(FB, FC, U)` | Write binary64 `FA` at `A` and `A + 4` |
| `fpdup` | `A3` | `(A, B, C)` | `(FA, FA, FB)` | None |
| `fprev` | `A4` | `(A, B, C)` | `(FB, FA, FC)` | None |

Duplication and reversal move each value with its precision tag. Indexed loads
consume both the base address and index; non-indexed loads and stores consume
only the address. All instructions advance to the next instruction
(Inmos, 1988, appendix G, pp.150–152).

### Memory order and supported operands

Addresses are byte addresses. For binary64, the least significant 32-bit word
is at the lower address and the most significant word is at the next word
address. For example, `0x3FF0000000000000` is stored as `0x00000000` at `p`
and `0x3FF00000` at `p + 4`. Address addition wraps in the 32-bit address space
(Inmos, 1988, section 7.3, p.51; appendix F.2.3, p.130; appendix G, p.152).

The specified load/store domain requires word-aligned addresses (`A & 3 == 0`);
double-length accesses do not require eight-byte alignment. Unaligned word
memory accesses have undefined values under appendix F.2.3. This contract does
not assign a hardware alignment exception (Inmos, 1988, pp.130,151–152).

`fpstnlsn` requires a single-length `FA`; `fpstnldb` requires a double-length
`FA`. Section 7.4 states that the FPU does not check the length and that a
mismatched store has undefined behaviour. The initial implementation rejects a
mismatched tag as a scoped implementation policy; this is neither a numerical
conversion nor a silicon precision-checking exception (Inmos, 1988, p.52;
appendix G, p.152).

Raw moves do not set `FP_Error` for NaNs or infinities. The T805's general
description of errors on infinite or NaN inputs must be read with its explicit
list of instructions that can affect `FP_Error`; raw loads, stores, duplication
and reversal are absent from that list (SGS-Thomson Microelectronics, 1996b,
section 12.6, table 12.8, p.62).

### Indexed-double source discrepancy

Section 7.3 defines `fpldnldbi` as `wsubdb; fpldnldb`, which scales the index by
eight bytes (Inmos, 1988, p.52). Appendix G instead reads from
`Index Areg Breg` and the following word (p.152). Appendix F.2.3 defines
`Index x y = x + bytesperword * y` (p.130), so the appendix expression scales
by four bytes. These readings disagree.

Shepherd's published errata sheet (27 November 1990), page 152, lines 6–7,
corrects both occurrences of `Breg` to `Breg × 2`. The implementation applies
that published correction, using `A + 8B`, consistent with section 7.3.
For example, with `A = p` and `B = 1`, it reads the words at `p + 8` and
`p + 12`; the appendix expression would read at `p + 4` and `p + 8`.
Inspection of the archived T805G TVS1 `fpumidb` packet 3 independently supports
the eight-byte reading: index one selects binary64 `0xBFF0000000000000` from
the second pair in the four-word area
`[0x00000000, 0x3FF00000, 0x00000000, 0xBFF00000]`. Word scaling would instead
select `0x000000003FF00000`. The implementation passed the complete `fpumidb` case and all 140 applicable
stack/control cases; see the [qualification record](../verification.md#t805-fpu-stack-and-data-movement).
The independently authored fixture in
`tests/test_t805_fpu.py`,
`test_indexed_double_uses_double_stride_discriminating_fixture`, checks those
two readings. The RTL fixture in `tests/test_fpu_stack_rtl.py` checks the same distinction.
The published correction is in
[Reference corrections and interpretation limits](../reference-errata.md).

## Rounding selection and lifetime

Rounding selectors execute through `fpentry` (`AB`), with the selector in `A`.
Entry consumes that selector: `(A', B', C') = (B, C, U)`. The selectors leave
the FP registers and error flags unchanged (Inmos, 1988, appendix G.3,
p.150; appendix G.4, pp.152–153).

| Selector mnemonic | Selector | Resulting mode |
|---|---|---|
| `fpurn` | `22` | Nearest, with IEEE ties to even |
| `fpurz` | `06` | Towards zero |
| `fpurp` | `04` | Towards positive infinity |
| `fpurm` | `05` | Towards negative infinity |

The selected mode persists through ordinary integer instructions. Another
rounding selector replaces it. Every other FP operation in this milestone,
including raw stack movement and the existing error controls, resets the mode
to nearest at completion. Thus a load or `fpdup` between a selector and a
future rounding operation consumes the selection even though the intervening
instruction performs no numerical rounding. The source requires the selector
immediately before the FP operation whose rounding is to change
(Inmos, 1988, section 7.5.2, p.53; appendix G, pp.150–157).

## Reset and process boundaries

The golden model starts with three binary32 positive zeros, nearest rounding
and a clear FP error flag for reproducibility. These are implementation
initialisation conventions. Section 9.2 says the FPU is not initialised by
reset and explicitly lists its error flag and three registers as uninitialised
(Inmos, 1988, p.73). The nearest-rounding default described in section 7.5.2
does not establish a defined physical register state immediately after reset.

Instructions that can deschedule a process leave the FP registers undefined
from the program's perspective (Inmos, 1988, appendix G.2, p.150). This is
distinct from a high-priority process interrupting a low-priority process:
the chip saves the interrupted FP state internally and restores it on return.
The saved FP registers are held in auxiliary FPU registers and cannot be
examined through the ordinary memory register-save area
(Inmos, 1988, section 9.5.2, p.80; SGS-Thomson Microelectronics, 1996b,
section 3, p.7). The integrated auxiliary bank preserves values, tags,
rounding, FP_Error, no-round shadows and square-root/remainder continuation
state. It is saved on actual low-to-high activation and restored on actual
low resumption; high-to-high dispatch retains the same saved low bank.
Scheduler activation and restore conservatively wait for numerical completion.
Focused model and RTL preemption fixtures check these state properties; exact
T805 interrupt latency and complete external numerical acceptance are separate
qualification scopes. Ordinary switching does not save FP state, and FP_Error
can affect the next process (Inmos, 1988, section 7.10.1, p.64).
