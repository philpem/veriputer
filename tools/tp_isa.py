"""Transputer instruction-set tables, encoder and decoder (T414/T425/T800 integer set).

Ground truth:
- Direct function nibbles from the T414 high-level microcode (transputer.net
  /iset/occ/t414b.occ), cross-checked against devzendo's validated assembler
  (Apache-2.0; local copies in docs/external/devzendo/).
- pfix/nfix operand-register semantics (BuildNextInstruction, t414b.occ):

      Oreg := Oreg | (byte & 0xF)
      pfix: Oreg := Oreg << 4
      nfix: Oreg := ~(((Oreg << 4) | 0xF))          (32-bit)

  (The .occ sketch's nfix line omits the |0xF; the validated devzendo test
  vectors pin the exact behaviour:
      ldc -1  = [nfix 0, ldc 0xf]        ldc -40  = [nfix 2, ldc 0x8]
      ldc 257 = [pfix 1, pfix 0, ldc 1]  ldc -257 = [nfix 1, pfix 0xf, ldc 0xf])
"""

M32 = 0xFFFFFFFF

# ---------------------------------------------------------------------------
# 4-bit direct (primary) functions: nibble value
F = {
    'j': 0x0, 'ldlp': 0x1, 'pfix': 0x2, 'ldnl': 0x3, 'ldc': 0x4,
    'ldnlp': 0x5, 'nfix': 0x6, 'ldl': 0x7, 'adc': 0x8, 'call': 0x9,
    'cj': 0xA, 'ajw': 0xB, 'eqc': 0xC, 'stl': 0xD, 'stnl': 0xE, 'opr': 0xF,
}
FNAMES = {v: k for k, v in F.items()}

F_PFIX, F_NFIX, F_OPR = F['pfix'], F['nfix'], F['opr']
F_REL = (F['j'], F['cj'], F['call'])          # operand is a byte offset relative to next insn

# ---------------------------------------------------------------------------
# Secondary (opr) functions: value used as the opr operand.
# Sources: t414b.occ (T414 set); devzendo parser (later additions).
SECONDARY = {
    'rev': 0x00, 'ret': 0x20, 'ldpi': 0x1B, 'gajw': 0x3C, 'gcall': 0x06,
    'mint': 0x42, 'lend': 0x21, 'csub0': 0x13, 'ccnt1': 0x4D,
    'testerr': 0x29, 'seterr': 0x10, 'stoperr': 0x55,
    'clrhalterr': 0x57, 'sethalterr': 0x58, 'testhalterr': 0x59,
    'bsub': 0x02, 'wsub': 0x0A, 'bcnt': 0x34, 'wcnt': 0x3F,
    'lb': 0x01, 'sb': 0x3B, 'move': 0x4A,
    'and': 0x46, 'or': 0x4B, 'xor': 0x33, 'not': 0x32,
    'shl': 0x41, 'shr': 0x40,
    'add': 0x05, 'sub': 0x0C, 'mul': 0x53, 'div': 0x2C, 'rem': 0x1F,
    'gt': 0x09, 'diff': 0x04, 'sum': 0x52, 'prod': 0x08, 'fmul': 0x72, 'postnormsn': 0x6C,
    'startp': 0x0D, 'endp': 0x03, 'runp': 0x39, 'stopp': 0x15, 'ldpri': 0x1E,
    'start': 0x1FF,
    'in': 0x07, 'out': 0x0B, 'outword': 0x0F, 'outbyte': 0x0E, 'resetch': 0x12,
    'alt': 0x43, 'altwt': 0x44, 'altend': 0x45, 'enbs': 0x49, 'diss': 0x30,
    'enbc': 0x48, 'disc': 0x2F, 'ldtimer': 0x22, 'tin': 0x2B,
    'talt': 0x4E, 'taltwt': 0x51, 'enbt': 0x47, 'dist': 0x2E,
    'xword': 0x3A, 'cword': 0x56, 'xdble': 0x1D, 'csngl': 0x4C,
    'ladd': 0x16, 'lsub': 0x38, 'lsum': 0x37, 'ldiff': 0x4F, 'lmul': 0x31,
    'ldiv': 0x1A, 'lshl': 0x36, 'lshr': 0x35, 'norm': 0x19,
    'testpranal': 0x2A, 'saveh': 0x3E, 'savel': 0x3D,
    'pop': 0x79,
    'sthf': 0x18, 'sthb': 0x50, 'stlf': 0x1C, 'stlb': 0x17, 'sttimer': 0x54,
    'ldmemstartval': 0x7E,
    # undocumented register-test instructions (Harriman, Transputer Instruction
    # Set Appendix, Nov 1988, "Register Testing Operation Codes" table). Present
    # on all transputers (T212/T222/T414/T425/T800/T801/M212) with identical
    # opcodes; omitted from the t425.pdf opcode tables. testpranal (0x2A) is the
    # documented sibling and stays separate. Gated in RTL by INCLUDE_TEST_OPS.
    'testlds': 0x23, 'testlde': 0x24, 'testldd': 0x25,
    'teststs': 0x26, 'testste': 0x27, 'teststd': 0x28,
    'testhardchan': 0x2D,
    # debugger support (t425.pdf table 11.20; tn61 \\S"Breakpoint instructions").
    # NOTE: tn61/T425 order is B2=clrj0break, B3=setj0break, B4=testj0break
    # (some T805-era summaries list set/test/clear in a different order).
    'break': 0xB1, 'clrj0break': 0xB2, 'setj0break': 0xB3,
    'testj0break': 0xB4,
    'timerdisableh': 0x7A, 'timerdisablel': 0x7B,
    'timerenableh': 0x7C, 'timerenablel': 0x7D,
    # --- added after T414 (T425/T800 era; presence per chip finalised in Phase 2) ---
    'wsubdb': 0x81, 'lddevid': 0x17C, 'fpentry': 0xAB,
    # "Additional instructions on IMS T800" (ACWG D.5.1 / F.4; also present on
    # the T425). Gated in RTL by INCLUDE_T800_OPS (default off).
    'dup': 0x5A, 'move2dinit': 0x5B, 'move2dall': 0x5C,
    'move2dnonzero': 0x5D, 'move2dzero': 0x5E,
    'crcword': 0x74, 'crcbyte': 0x75, 'bitcnt': 0x76,
    'bitrevword': 0x77, 'bitrevnbits': 0x78, 'wsubdb': 0x81,
    'roundsn': 0x6D,  # round and pack IEEE single
    'unpacksn': 0x63,  # unpack IEEE single and classify operand
    'cflerr': 0x73,  # T425 packed single infinity/NaN error check
    'ldinf': 0x71,  # T425 software-floating support (ACWG 7.11.3)
    'fptesterr': 0x9C,
}

# Shared instruction-availability inventory. DEVICE_ID describes identity only;
# it never selects an instruction set. Numerical FP operations require both
# the T800 integer extension and the separate T805 FPU gate.
TEST_OPS = frozenset({
    'testldd', 'testlde', 'testlds', 'teststd', 'testste', 'teststs',
    'testhardchan',
})
T800_OPS = frozenset({
    'dup', 'wsubdb', 'move2dinit', 'move2dall', 'move2dnonzero', 'move2dzero',
    'crcword', 'crcbyte', 'bitcnt', 'bitrevword', 'bitrevnbits',
})
T805_EXCLUDED_OPS = frozenset({
    'unpacksn', 'postnormsn', 'roundsn', 'ldinf', 'cflerr',
})
# IMS T805 tables 12.23--12.29, secondary opcodes only (not fpentry selectors).
T805_FPU_KNOWN_OPS = {
    'fpldnlsn': 0x8E, 'fpldnldb': 0x8A,
    'fpldnlsni': 0x86, 'fpldnldbi': 0x82,
    'fpldzerosn': 0x9F, 'fpldzerodb': 0xA0,
    'fpldnladdsn': 0xAA, 'fpldnladddb': 0xA6,
    'fpldnlmulsn': 0xAC, 'fpldnlmuldb': 0xA8,
    'fpstnlsn': 0x88, 'fpstnldb': 0x84, 'fpstnli32': 0x9E,
    'fpentry': 0xAB, 'fprev': 0xA4, 'fpdup': 0xA3,
    'fpchkerror': 0x83, 'fptesterr': 0x9C,
    'fpgt': 0x94, 'fpeq': 0x95, 'fpordered': 0x92,
    'fpnan': 0x91, 'fpnotfinite': 0x93,
    'fprtoi32': 0x9D, 'fpi32tor32': 0x96, 'fpi32tor64': 0x98,
    'fpb32tor64': 0x9A, 'fpint': 0xA1,
    'fpadd': 0x87, 'fpsub': 0x89, 'fpmul': 0x8B, 'fpdiv': 0x8C,
    'fpremfirst': 0x8F, 'fpremstep': 0x90,
}
# ACWG Appendix G: fpentry controls and numerical selectors.
T805_FPENTRY_SELECTORS = {
    'fpuseterr': 0x23, 'fpuclrerr': 0x9C,
    'fpurn': 0x22, 'fpurz': 0x06, 'fpurp': 0x04, 'fpurm': 0x05,
    'fpusqrtfirst': 0x01, 'fpusqrtstep': 0x02, 'fpusqrtlast': 0x03,
    'fpur32tor64': 0x07, 'fpur64tor32': 0x08,
    'fpuexpdec32': 0x09, 'fpuexpinc32': 0x0A, 'fpuabs': 0x0B,
    'fpunoround': 0x0D, 'fpuchki32': 0x0E, 'fpuchki64': 0x0F,
    'fpudivby2': 0x11, 'fpumulby2': 0x12,
}
T805_FPU_OPS = frozenset(T805_FPU_KNOWN_OPS)
T805_FPU_FUTURE_OPS = frozenset(T805_FPU_KNOWN_OPS) - T805_FPU_OPS
# Only implemented operations enter the encoder/decoder's public table.
SECONDARY.update({name: T805_FPU_KNOWN_OPS[name] for name in T805_FPU_OPS})
SECNAMES = {v: k for k, v in SECONDARY.items()}


def validate_instruction_options(*, include_t800_ops=False,
                                 include_t805_fpu=False):
    """Reject unsupported gate combinations, independently of device identity."""
    if include_t805_fpu and not include_t800_ops:
        raise ValueError('INCLUDE_T805_FPU requires INCLUDE_T800_OPS')


def secondary_unavailability(name, *, include_test_ops=True,
                            include_t800_ops=False, include_t805_fpu=False):
    """Return the availability restriction, or None for an enabled operation.

    Availability describes currently supported secondary decoding. For fpentry
    it covers only T805_FPENTRY_SELECTORS; other selectors remain unsupported.
    Known future T805 instructions are always reported unimplemented.
    """
    validate_instruction_options(include_t800_ops=include_t800_ops,
                                 include_t805_fpu=include_t805_fpu)
    if name in TEST_OPS and not include_test_ops:
        return 'disabled by INCLUDE_TEST_OPS'
    if name in T800_OPS and not include_t800_ops:
        return 'disabled by INCLUDE_T800_OPS'
    if name in T805_EXCLUDED_OPS and include_t805_fpu:
        return 'unavailable with INCLUDE_T805_FPU'
    if name in T805_FPU_FUTURE_OPS:
        return 'not implemented'
    if name in T805_FPU_OPS and name != 'fptesterr' and not include_t805_fpu:
        return 'disabled by INCLUDE_T805_FPU'
    if name not in SECONDARY:
        return 'not implemented'
    return None


def is_secondary_available(name, **options):
    """Whether a named secondary is enabled by the selected instruction gates."""
    return secondary_unavailability(name, **options) is None


# ---------------------------------------------------------------------------
# Encoding

def encode_direct(op_nibble: int, arg: int) -> bytes:
    """Encode a direct instruction (op_nibble << 4 | operand) with full operand.

    Port of the validated algorithm in devzendo DirectInstructionEncoder
    (from "The Transputer Handbook", Graham & King, p24). arg is a signed
    32-bit integer.
    """
    if not -0x80000000 <= arg <= 0x7FFFFFFF:
        raise ValueError(f"operand {arg} out of 32-bit signed range")
    out = bytearray()
    if arg < 0:
        _step(out, (~arg) >> 4, True)     # arithmetic shift; ~arg >= 0 for arg < 0
    elif arg > 15:
        _step(out, arg >> 4, False)
    out.append((op_nibble << 4) | (arg & 0xF))
    return bytes(out)


def _step(out: bytearray, a: int, neg: bool) -> None:
    if a > 15:
        _step(out, a >> 4, neg)
        out.append(0x20 | ((~a if neg else a) & 0xF))
    else:
        out.append((0x60 if neg else 0x20) | (a & 0xF))


def encode_opr(value: int) -> bytes:
    """Encode a secondary instruction: pfix* then opr, building `value` in Oreg."""
    if not 0 <= value <= 0x7FFFFFFF:
        raise ValueError(f"secondary value {value} out of range")
    nibbles = []
    v = value
    while v:
        nibbles.append(v & 0xF)
        v >>= 4
    if not nibbles:
        nibbles = [0]
    out = bytearray(0x20 | n for n in reversed(nibbles[1:]))
    out.append(0xF0 | nibbles[0])
    return bytes(out)


def encode_secondary(name: str) -> bytes:
    return encode_opr(SECONDARY[name])


def encode_rel(op_nibble: int, addr: int, target: int) -> bytes:
    """Encode a relative direct instruction (j/cj/call) at `addr` reaching `target`.

    The offset is target - (addr + len(encoding)); length depends on the
    offset, so iterate to a fixed point (devzendo's convergence approach).
    """
    length = 1
    for _ in range(12):
        enc = encode_direct(op_nibble, target - (addr + length))
        if len(enc) == length:
            return enc
        length = len(enc)
    raise ValueError("relative encoding did not converge")


# ---------------------------------------------------------------------------
# Decoding (hardware semantics)

def decode_next(mem, iptr: int):
    """Decode one instruction at mem[iptr]. Returns (next_iptr, fn_nibble, operand).

    `mem` supports indexing with ints (bytes). Raises IndexError past the end.
    """
    oreg = 0
    while True:
        b = mem[iptr]
        iptr += 1
        oreg = (oreg | (b & 0xF)) & M32
        fn = (b >> 4) & 0xF
        if fn == F_PFIX:
            oreg = (oreg << 4) & M32
        elif fn == F_NFIX:
            oreg = (~(((oreg << 4) & M32) | 0xF)) & M32
        else:
            return iptr, fn, oreg
