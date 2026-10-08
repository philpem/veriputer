"""Phase 4d-2b: queue-pointer stores (FINDINGS F13/F18).

The T425 "processor initialisation" ops stlf/sthf/stlb/sthb store A into the
scheduler queue front/back registers and pop the stack (t425.pdf table 11.10;
pahihu t4 emulator p.c cases 0x17/0x18/0x1c/0x50). `fptesterr` (0x9C) is the
T425 no-FPU test: it pushes TRUE (t425.pdf table 11.30).

These are golden-model unit tests; the RTL side is trace-diffed by
tests/asm/sec_ptrstore.asm and exercised end-to-end by the occam .btl boot.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import Machine, MACHINE_TRUE   # noqa: E402


class TestQueuePointerStores(unittest.TestCase):
    def make(self):
        # no ram_range: these ops touch registers only
        m = Machine()
        m.A, m.B, m.C = 0x55, 0x44, 0x33
        return m

    def test_sthf_high_front(self):
        m = self.make()
        m._op_sthf()
        self.assertEqual(m.FptrReg[0], 0x55)
        self.assertEqual(m.FptrReg[1], 0x80000000)   # other front untouched
        self.assertEqual((m.A, m.B, m.C), (0x44, 0x33, 0x33))

    def test_sthb_high_back(self):
        m = self.make()
        m._op_sthb()
        self.assertEqual(m.BptrReg[0], 0x55)
        self.assertEqual((m.A, m.B, m.C), (0x44, 0x33, 0x33))

    def test_stlf_low_front(self):
        m = self.make()
        m._op_stlf()
        self.assertEqual(m.FptrReg[1], 0x55)
        self.assertEqual(m.FptrReg[0], 0x80000000)   # high front untouched
        self.assertEqual((m.A, m.B, m.C), (0x44, 0x33, 0x33))

    def test_stlb_low_back(self):
        m = self.make()
        m._op_stlb()
        self.assertEqual(m.BptrReg[1], 0x55)
        self.assertEqual((m.A, m.B, m.C), (0x44, 0x33, 0x33))

    def test_dispatch_via_secondary(self):
        # the ops are reachable through the normal secondary dispatch
        m = self.make()
        m._secondary(0x18)      # sthf
        self.assertEqual(m.FptrReg[0], 0x55)
        m = self.make()
        m._secondary(0x1C)      # stlf
        self.assertEqual(m.FptrReg[1], 0x55)

    def test_fptesterr_pushes_true(self):
        m = self.make()
        m._op_fptesterr()
        self.assertEqual(m.A, MACHINE_TRUE)
        self.assertEqual((m.B, m.C), (0x55, 0x44))


if __name__ == '__main__':
    unittest.main()
