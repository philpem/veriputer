"""LMUL arithmetic and measured T425A C outcomes, independent vectors."""
import unittest
from golden import Machine
from tp_isa import SECONDARY

# Literal input A/B/C and output A/B/C, including low-to-high carry.
CASES = (
    ((0, 0xffffffff, 0x12345678), (0x12345678, 0, 0)),
    ((1, 0xffffffff, 1), (0, 1, 1)),
    ((0xffffffff, 0xffffffff, 0), (1, 0xfffffffe, 0xfffffffe)),
    ((0xffffffff, 0xffffffff, 0xffffffff), (0, 0xffffffff, 0xffffffff)),
    ((0x80000000, 2, 0xffffffff), (0xffffffff, 1, 1)),
    ((0x10001, 0x10001, 0x11111111), (0x11131112, 1, 1)),
)


class TestLmulTailGolden(unittest.TestCase):
    def test_results_and_sticky_error(self):
        for inputs, expected in CASES:
            for error in (False, True):
                with self.subTest(inputs=inputs, error=error):
                    m = Machine()
                    m.A, m.B, m.C = inputs
                    m.error = error
                    status = m.StatusReg
                    m._secondary(SECONDARY['lmul'])
                    self.assertEqual((m.A, m.B, m.C), expected)
                    self.assertEqual(m.StatusReg, status)
