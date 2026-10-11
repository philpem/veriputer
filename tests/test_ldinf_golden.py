"""Original LDINF boundaries from ACWG 7.11.3 and t414b.occ 2063–2067."""
import unittest
from golden import Machine
from tp_isa import SECONDARY, encode_opr


class TestLdinfGolden(unittest.TestCase):
    def test_encoding(self):
        self.assertEqual(SECONDARY['ldinf'], 0x71)
        self.assertEqual(encode_opr(0x71), bytes([0x27, 0xf1]))

    def test_stack_and_error_boundaries(self):
        for a, b in ((0, 0xffffffff), (0x80000000, 0x7fffffff),
                     (0x7f800000, 0xff800000)):
            for error in (False, True):
                with self.subTest(a=a, b=b, error=error):
                    m = Machine(include_t800_ops=False, include_test_ops=False)
                    m.A, m.B, m.C = a, b, 0x12345678
                    m.error = error
                    status = m.StatusReg
                    m._secondary(0x71)
                    self.assertEqual((m.A, m.B, m.C), (0x7f800000, a, b))
                    self.assertEqual(m.StatusReg, status)

    def test_repeated_push(self):
        m = Machine()
        m.A, m.B, m.C = 1, 2, 3
        for _ in range(3):
            m._secondary(0x71)
        self.assertEqual((m.A, m.B, m.C), (0x7f800000,) * 3)
