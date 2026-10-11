"""Original round-nearest boundaries and measured T425A register outcomes."""
import unittest
from golden import Machine
from tp_isa import SECONDARY, encode_opr

# Each tuple is (input A/B/C, expected A/B/C), written independently.
CASES = (
    ((0, 0x80000000, 127), (0x3f800000, 0x3f800000, 0)),
    ((0, 0x80000080, 127), (0x3f800000, 0x3f800000, 0)),
    ((1, 0x80000080, 127), (0x3f800001, 0x3f800001, 0)),
    ((0, 0x80000081, 127), (0x3f800001, 0x3f800001, 0)),
    ((0, 0x80000180, 127), (0x3f800002, 0x3f800002, 0)),
    ((0, 0xffffff80, 254), (0x7f800000, 0x7f800000, 0)),
    ((0, 0x81234567, 255), (0x7f800000, 0x81234567, 0x02468ace)),
    ((0xffffffff, 0x80000000, 256), (0x7f800000, 0x80000000, 0)),
    ((0, 0x80000000, 0xffffffff), (0xff800000, 0xff800000, 0x007fffff)),
    ((0, 0, 0x80000000), (0, 0, 0x00400000)),
)


class TestRoundsnGolden(unittest.TestCase):
    def test_encoding(self):
        self.assertEqual(SECONDARY['roundsn'], 0x6d)
        self.assertEqual(encode_opr(0x6d), bytes([0x26, 0xfd]))

    def test_rounding_and_register_results(self):
        for inputs, expected in CASES:
            for error in (False, True):
                with self.subTest(inputs=inputs, error=error):
                    m = Machine(include_test_ops=False, include_t800_ops=False)
                    m.A, m.B, m.C = inputs
                    m.error = error
                    status = m.StatusReg
                    m._secondary(0x6d)
                    self.assertEqual((m.A, m.B, m.C), expected)
                    self.assertEqual(m.StatusReg, status)
