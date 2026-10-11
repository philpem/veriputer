"""End-to-end test: tpasm assembles a program, the golden model executes it."""

import unittest

from tpasm import assemble
from golden import Machine, s32


PROG = """
        ; compute 6 + 7 * 3 into slot 0, then spin
        ldc 3
        ldc 7
        mul          ; A = 21
        ldc 6
        add          ; A = 27
        ajw -4       ; make a workspace slot
        stl 0        ; slot 0 = 27
        ldl 0
        adc 1        ; A = 28
        stl 0
        spin:
        j spin       ; halt loop
"""

PROG2 = """
        ; memory ops via ldnl/stnl and byte ops
        ajw -8
        ldc 0x1234
        stl 1         ; slot 1 = 0x1234
        ldlp 1
        ldnl 0        ; A = slot 1 = 0x1234  (ldlp 1 -> addr of slot 1; ldnl 0 same slot)
        adc -0x1234   ; A = 0
        cj done
        ldc 1
        stl 2         ; mark failure
        done:
        j done
"""


class TestAsmGolden(unittest.TestCase):
    def run_prog(self, text, steps=100):
        blob, labels = assemble(text)
        m = Machine()
        m.mem.load(0, blob)
        for _ in range(steps):
            m.step()
        return m, labels

    def test_arithmetic(self):
        m, labels = self.run_prog(PROG)
        self.assertEqual(s32(m.A), 0)                      # drained by final stl
        self.assertEqual(s32(m.rword(m.Wptr + 0)), 28)     # slot 0
        self.assertIn('spin', labels)

    def test_spin_terminates_on_halt_loop(self):
        m, _ = self.run_prog(PROG, steps=1000)
        # all trace entries after the first spin should be the same pc
        spins = [r['pc'] for r in m.trace if r['mnem'] == 'j']
        self.assertEqual(len(set(spins[-2:])), 1)

    def test_memory_ops(self):
        m, labels = self.run_prog(PROG2)
        self.assertIn('done', labels)
        self.assertEqual(s32(m.A), 0)          # cj taken
        self.assertEqual(s32(m.rword(m.Wptr + 4)), 0x1234)   # slot 1 (Wptr already -8)
        self.assertEqual(s32(m.rword(m.Wptr + 8)), 0)        # slot 2 untouched

    def test_call_and_stack_push(self):
        # call pushes C,B,A,ret at Wptr-4..-16, Wptr := Wptr-16, A := return addr;
        # ret restores Iptr from slot 0 and Wptr += 16.
        prog = """
                ldc 1
                call sub
                stl 0          ; executes after ret: mem[Wptr] = A
                spin: j spin
                sub:
                ldc 5
                ret
        """
        blob, labels = assemble(prog)
        m = Machine()
        m.mem.load(0, blob)
        m.step()               # ldc 1   -> A=1
        m.step()               # call sub
        self.assertEqual(labels['sub'], 5)
        self.assertEqual(s32(m.A), 2)              # return address
        self.assertEqual(s32(m.Wptr), s32(-16))    # Wptr pushed by 4 words
        self.assertEqual(s32(m.rword(m.Wptr + 4)), 1)    # saved A (old) at Wptr+4
        self.assertEqual(s32(m.rword(m.Wptr + 0)), 2)    # saved return addr
        m.step()               # sub: ldc 5 -> A=5
        m.step()               # ret -> Iptr=2, Wptr restored
        self.assertEqual(s32(m.Wptr), 0)
        rec = m.step()         # stl 0 -> mem[0] = 5
        self.assertEqual(s32(m.rword(0)), 5)
        self.assertEqual(rec['pc'], 2)


class TestRemainderErratum(unittest.TestCase):
    def test_minint_remainder_negative_one(self):
        # ACWG p135 erratum: this valid remainder must not raise Error.
        for old_error in (False, True):
            m = Machine()
            m.A, m.B, m.C = 0xffffffff, 0x80000000, 0x12345678
            m.error = old_error
            m._op_rem()
            self.assertEqual((m.A, m.B), (0, 0x12345678))
            self.assertEqual(m.error, old_error)
