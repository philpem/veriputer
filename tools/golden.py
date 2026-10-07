"""golden.py - instruction-level Transputer model (T414/T425 integer core).

Executable specification, written directly from the T414 high-level
microcode (docs/external/t414b.occ). Grows alongside Phase 2; unimplemented
secondary ops raise with their names so test corpora stay inside the
implemented set.

Memory is sparse (dict of word cells) so huge workspaces cost nothing.
Every executed instruction appends a trace record; the Phase 1 harness
diffs these against RTL traces.
"""

from tp_isa import F, F_OPR, SECONDARY, FNAMES, SECNAMES, decode_next

M32 = 0xFFFFFFFF
MIN_INT = 0x80000000
MACHINE_TRUE, MACHINE_FALSE = 1, 0


def s32(v):
    v &= M32
    return v - 0x100000000 if v & 0x80000000 else v


class SparseMem:
    """Word-granular sparse memory; reads of untouched cells return 0.

    Phase 2a scope: when `ram_range` is set, only that address window is
    accessible - any other address raises, matching the RTL's fatal-error
    behaviour (external bus arrives in Phase 2c). None = no check (unit tests).
    """

    def __init__(self, ram_range=None):
        self.words = {}
        self.ram_range = ram_range

    def _check(self, addr):
        if self.ram_range is not None:
            lo, hi = self.ram_range
            if not (lo <= (addr & M32) < hi):
                raise MemoryError(f"access outside on-chip RAM: {addr & M32:#x}")

    def r32(self, addr):
        self._check(addr)
        return self.words.get(addr & ~3 & M32, 0)

    def w32(self, addr, val):
        self._check(addr)
        self.words[addr & ~3 & M32] = val & M32

    def r8(self, addr):
        self._check(addr)
        return (self.words.get(addr & ~3 & M32, 0) >> ((addr & 3) * 8)) & 0xFF

    def w8(self, addr, val):
        self._check(addr)
        a = addr & ~3 & M32
        shift = (addr & 3) * 8
        cur = self.words.get(a, 0)
        self.words[a] = (cur & ~(0xFF << shift) | (val & 0xFF) << shift) & M32

    def load(self, addr, data):
        for i, b in enumerate(data):
            self.w8(addr + i, b)


class Machine:
    def __init__(self, iptr=0, wptr=0, ram_range=None):
        self.mem = SparseMem(ram_range=ram_range)
        self.A = self.B = self.C = 0
        self.Wptr = wptr & M32
        self.Iptr = iptr & M32
        self.error = False
        self.halterr = False
        self.halted = False
        self.trace = []
        self._writes = []

    # -- memory -------------------------------------------------------------
    def rword(self, addr):
        return self.mem.r32(addr)

    def wword(self, addr, val):
        self._writes.append((addr & M32, self.mem.r32(addr), val & M32))
        self.mem.w32(addr, val)

    def rbyte(self, addr):
        return self.mem.r8(addr)

    def wbyte(self, addr, val):
        self._writes.append((addr & M32, self.mem.r8(addr), val & 0xFF))
        self.mem.w8(addr, val)

    # -- register stack helpers ---------------------------------------------
    def push(self, v):
        self.C, self.B, self.A = self.B, self.A, v & M32

    def pop(self):
        self.A, self.B = self.B, self.C          # C unchanged (per t414b.occ cj)

    def _overflow(self, v):
        if not -0x80000000 <= v <= 0x7FFFFFFF:
            self.error = True
        return v & M32

    # -- execution ----------------------------------------------------------
    def step(self):
        """Execute one instruction. Returns the trace record."""
        pc = self.Iptr
        self._writes = []
        next_iptr, fn, op = decode_next(self._mem_bytes_view, pc)
        self.Iptr = next_iptr & M32
        if fn == F_OPR:
            self._secondary(op)
        else:
            self._direct(fn, op)
        rec = {
            'pc': pc, 'fn': fn, 'op': op,
            'mnem': FNAMES[fn] if fn != F_OPR else 'opr',
            'A': self.A, 'B': self.B, 'C': self.C,
            'Wptr': self.Wptr, 'Iptr': self.Iptr,
            'writes': self._writes,
        }
        self.trace.append(rec)
        return rec

    def run(self, steps):
        for _ in range(steps):
            self.step()
            if self.halted:
                break

    # memory view shim: decode_next wants byte indexing
    class _ByteView:
        def __init__(self, mem):
            self.mem = mem

        def __getitem__(self, addr):
            return self.mem.r8(addr)

    @property
    def _mem_bytes_view(self):
        return Machine._ByteView(self.mem)

    # -- direct instructions (t414b.occ Primary()) ---------------------------
    def _direct(self, fn, op):
        if fn == F['ldl']:
            self.push(self.rword(self.Wptr + 4 * op))
        elif fn == F['stl']:
            self.wword(self.Wptr + 4 * op, self.A)
            self.A, self.B = self.B, self.C
        elif fn == F['ldlp']:
            self.push(self.Wptr + 4 * op)
        elif fn == F['ldnl']:
            self.A = self.rword(self.A + 4 * op)
        elif fn == F['stnl']:
            self.wword(self.A + 4 * op, self.B)
            self.A = self.C
        elif fn == F['ldnlp']:
            self.A = (self.A + 4 * op) & M32
        elif fn == F['eqc']:
            self.A = MACHINE_TRUE if self.A == op else MACHINE_FALSE
        elif fn == F['ldc']:
            self.push(op)
        elif fn == F['adc']:
            self.A = self._overflow(s32(self.A) + op)
        elif fn == F['j']:
            self.Iptr = (self.Iptr + op) & M32       # + TimeSlice (scheduler: Phase 3)
        elif fn == F['cj']:
            if self.A == 0:
                self.Iptr = (self.Iptr + op) & M32
            else:
                self.pop()
        elif fn == F['call']:
            self.wword(self.Wptr - 4, self.C)
            self.wword(self.Wptr - 8, self.B)
            self.wword(self.Wptr - 12, self.A)
            self.wword(self.Wptr - 16, self.Iptr)
            self.A = self.Iptr
            self.Wptr = (self.Wptr - 16) & M32
            self.Iptr = (self.Iptr + op) & M32
        elif fn == F['ajw']:
            self.Wptr = (self.Wptr + 4 * op) & M32
        else:
            raise NotImplementedError(f"direct fn {fn:#x} ({FNAMES.get(fn)})")

    # -- secondary instructions (t414b.occ Secondary()) ----------------------
    def _secondary(self, op):
        name = SECNAMES.get(op, f"opr_{op:#x}")
        try:
            handler = self._SEC_HANDLERS[name]
        except KeyError:
            raise NotImplementedError(f"secondary op {name} ({op:#x})")
        handler(self)

    def _op_rev(self):
        self.Oreg = self.A
        self.A, self.B = self.B, self.Oreg

    def _op_ldpi(self):
        self.A = (self.Iptr + s32(self.A)) & M32

    def _op_gajw(self):
        temp = self.Wptr
        self.Wptr = self.A
        self.A = temp

    def _op_gcall(self):
        temp = self.Iptr
        self.Iptr = self.A
        self.A = temp

    def _op_mint(self):
        self.push(MIN_INT)

    def _op_bsub(self):
        self.A = (self.A + s32(self.B)) & M32
        self.B = self.C

    def _op_wsub(self):
        self.A = (self.A + 4 * s32(self.B)) & M32
        self.B = self.C

    def _op_bcnt(self):
        self.A = (self.A * 4) & M32

    def _op_lb(self):
        self.A = self.rbyte(self.A)

    def _op_sb(self):
        self.wbyte(self.A, self.B)
        self.A = self.C

    def _op_and(self):
        self.A &= self.B
        self.B = self.C

    def _op_or(self):
        self.A = self.B | self.A
        self.B = self.C

    def _op_xor(self):
        self.A = self.B ^ self.A
        self.B = self.C

    def _op_not(self):
        self.A = ~self.A & M32

    def _op_shl(self):
        n = self.A
        self.A = ((self.B << n) & M32) if n < 32 else 0
        self.B = self.C

    def _op_shr(self):
        n = self.A
        self.A = (s32(self.B) >> n) & M32 if n < 32 else 0
        self.B = self.C

    def _op_add(self):
        self.A = self._overflow(s32(self.B) + s32(self.A))
        self.B = self.C

    def _op_sub(self):
        self.A = self._overflow(s32(self.B) - s32(self.A))
        self.B = self.C

    def _op_mul(self):
        self.A = self._overflow(s32(self.B) * s32(self.A))
        self.B = self.C

    def _op_diff(self):
        self.A = (self.B - self.A) & M32
        self.B = self.C

    def _op_sum(self):
        self.A = (self.B + self.A) & M32
        self.B = self.C

    def _op_prod(self):
        self.A = (self.B * self.A) & M32
        self.B = self.C

    def _op_gt(self):
        self.A = MACHINE_TRUE if s32(self.B) > s32(self.A) else MACHINE_FALSE
        self.B = self.C

    def _op_csub0(self):
        if self.B >= self.A:                       # unsigned compare (t414b.occ)
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_testerr(self):
        self.push(MACHINE_FALSE if self.error else MACHINE_TRUE)
        self.error = False

    def _op_seterr(self):
        self.error = True

    def _op_ret(self):
        self.Iptr = self.rword(self.Wptr)          # slot 0: return address
        self.Wptr = (self.Wptr + 16) & M32         # AtWord(Wptr, 4)

    def _op_div(self):
        if (self.B == MIN_INT and self.A == 0xFFFFFFFF) or self.A == 0:
            self.error = True                      # A unchanged on error
        else:
            q = abs(s32(self.B)) // abs(s32(self.A))
            if (s32(self.B) < 0) != (s32(self.A) < 0):
                q = -q
            self.A = q & M32                       # occam / truncates toward zero
        self.B = self.C

    def _op_rem(self):
        if (self.B == MIN_INT and self.A == 0xFFFFFFFF) or self.A == 0:
            self.error = True
        else:
            r = abs(s32(self.B)) % abs(s32(self.A))
            self.A = (r if s32(self.B) >= 0 else -r) & M32   # sign of dividend
        self.B = self.C

    def _op_wcnt(self):
        self.C = self.B
        self.B = self.A & 3
        self.A = (s32(self.A) >> 2) & M32          # arithmetic shift

    def _op_ccnt1(self):
        if self.B == 0 or self.B > self.A:         # unsigned compare
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_clrhalterr(self):
        self.halterr = False

    def _op_sethalterr(self):
        self.halterr = True

    def _op_testhalterr(self):
        self.push(MACHINE_TRUE if self.halterr else MACHINE_FALSE)

    def _op_xword(self):
        a = self.A                                  # unsigned bound
        self.A = (self.B & M32) if (self.B & M32) < a else ((self.B & M32) - 2 * a) & M32
        self.B = self.C

    def _op_cword(self):
        # .occ shows OR between the two conditions; AND gives the standard
        # "valid in [-A, A-1]" check - see FINDINGS.md F2.
        bu, au = self.B & M32, self.A & M32
        if bu >= au or bu < ((-au) & M32):
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_xdble(self):
        self.C = self.B
        self.B = 0xFFFFFFFF if s32(self.A) < 0 else 0

    def _op_csngl(self):
        if (s32(self.A) < 0 and self.B != 0xFFFFFFFF) or \
           (s32(self.A) >= 0 and self.B != 0):
            self.error = True
        self.B = self.C

    def _op_ladd(self):
        t = s32(self.B) + s32(self.A) + (self.C & 1)
        self.A = self._overflow(t)

    def _op_lsub(self):
        t = s32(self.B) - s32(self.A) - (self.C & 1)
        self.A = self._overflow(t)

    def _op_lsum(self):
        total = (self.B & M32) + (self.A & M32) + (self.C & 1)
        if total > 0x100000000:
            self.B = 1
            total -= 0x100000000
        else:
            self.B = 0
        self.A = total & M32

    def _op_ldiff(self):
        total = (self.B & M32) - (self.A & M32) - (self.C & 1)
        if total >= 0:
            self.B = 0
        else:
            total += 0x100000000
            self.B = 1
        self.A = total & M32

    def _op_lmul(self):
        prod = (self.B & M32) * (self.A & M32) + (self.C & M32)
        self.B = (prod >> 32) & M32
        self.A = prod & M32

    def _op_ldiv(self):
        au, bu, cu = self.A & M32, self.B & M32, self.C & M32
        if cu >= au:
            self.error = True                      # quotient would overflow
        else:
            temp = (cu << 32) + bu
            self.B = (temp % au) & M32
            self.A = (temp // au) & M32

    def _op_lshl(self):
        if self.A <= 64:
            temp = (((self.C & M32) << 32) | (self.B & M32)) << self.A
            self.A = temp & M32
            self.B = (temp >> 32) & M32

    def _op_lshr(self):
        if self.A <= 64:
            temp = ((self.C & M32) << 32) | (self.B & M32)
            temp >>= self.A
            self.A = temp & M32
            self.B = (temp >> 32) & M32

    def _op_move(self):
        # copy A bytes from B to C; A/B/C unchanged (params by value).
        # Byte-sequential; overlapping regions follow the read-as-you-go
        # order (non-overlapping is the tested case; see FINDINGS.md).
        length = s32(self.A)
        src, dst = self.C & M32, self.B & M32   # .occ: source=C, dest=B
        for i in range(length):
            b = self.mem.r8((src + i) & M32)
            self.wbyte((dst + i) & M32, b)

    def _op_norm(self):
        v = ((self.B & M32) << 32) | (self.A & M32)
        if v == 0:
            self.C = 64
        else:
            self.C = 0
            while not (v & 0x8000000000000000):
                v = (v << 1) & 0xFFFFFFFFFFFFFFFF
                self.C += 1
            self.B = (v >> 32) & M32
            self.A = v & M32

    _SEC_HANDLERS = {
        'rev': _op_rev, 'ldpi': _op_ldpi, 'gajw': _op_gajw, 'gcall': _op_gcall,
        'mint': _op_mint, 'bsub': _op_bsub, 'wsub': _op_wsub, 'bcnt': _op_bcnt,
        'lb': _op_lb, 'sb': _op_sb, 'and': _op_and, 'or': _op_or, 'xor': _op_xor,
        'not': _op_not, 'shl': _op_shl, 'shr': _op_shr, 'add': _op_add,
        'sub': _op_sub, 'mul': _op_mul, 'diff': _op_diff, 'sum': _op_sum,
        'prod': _op_prod, 'gt': _op_gt, 'csub0': _op_csub0,
        'testerr': _op_testerr, 'seterr': _op_seterr,
        'ret': _op_ret, 'div': _op_div, 'rem': _op_rem, 'wcnt': _op_wcnt,
        'ccnt1': _op_ccnt1, 'clrhalterr': _op_clrhalterr,
        'sethalterr': _op_sethalterr, 'testhalterr': _op_testhalterr,
        'xword': _op_xword, 'cword': _op_cword, 'xdble': _op_xdble,
        'csngl': _op_csngl, 'ladd': _op_ladd, 'lsub': _op_lsub,
        'lsum': _op_lsum, 'ldiff': _op_ldiff, 'lmul': _op_lmul,
        'ldiv': _op_ldiv, 'lshl': _op_lshl, 'lshr': _op_lshr,
        'move': _op_move, 'norm': _op_norm,
    }
