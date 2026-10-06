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
        ua, ub = self.A, self.B
        if ua == 0 or ub >= ua:                    # unsigned compare, T414 form
            self.error = True
        self.A = self.B
        self.B = self.C

    def _op_testerr(self):
        self.push(MACHINE_FALSE if self.error else MACHINE_TRUE)
        self.error = False

    def _op_seterr(self):
        self.error = True

    _SEC_HANDLERS = {
        'rev': _op_rev, 'ldpi': _op_ldpi, 'gajw': _op_gajw, 'gcall': _op_gcall,
        'mint': _op_mint, 'bsub': _op_bsub, 'wsub': _op_wsub, 'bcnt': _op_bcnt,
        'lb': _op_lb, 'sb': _op_sb, 'and': _op_and, 'or': _op_or, 'xor': _op_xor,
        'not': _op_not, 'shl': _op_shl, 'shr': _op_shr, 'add': _op_add,
        'sub': _op_sub, 'mul': _op_mul, 'diff': _op_diff, 'sum': _op_sum,
        'prod': _op_prod, 'gt': _op_gt, 'csub0': _op_csub0,
        'testerr': _op_testerr, 'seterr': _op_seterr,
    }
