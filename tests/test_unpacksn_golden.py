"""Original UNPACKSN outcomes from t414b.occ and IEEE field boundaries."""
import unittest
from golden import Machine
from tp_isa import SECONDARY, encode_opr

CASES = (
    (0x00000000, 0x00000000, 0, 0),
    (0x80000000, 0x00000000, 0, 0),
    (0x00000001, 0x00000100, 1, 1),
    (0x007fffff, 0x7fffff00, 1, 1),
    (0x00800000, 0x80000000, 1, 1),
    (0x3f800000, 0x80000000, 127, 1),
    (0xbf800000, 0x80000000, 127, 1),
    (0x7f7fffff, 0xffffff00, 254, 1),
    (0x7f800000, 0x00000000, 255, 2),
    (0xff800000, 0x00000000, 255, 2),
    (0x7f800001, 0x00000100, 255, 3),
    (0x7fc00000, 0x40000000, 255, 3),
    (0xffffffff, 0x7fffff00, 255, 3),
)


class TestUnpacksnGolden(unittest.TestCase):
    def test_encoding(self):
        self.assertEqual(SECONDARY['unpacksn'], 0x63)
        self.assertEqual(encode_opr(0x63), bytes([0x26, 0xf3]))

    def test_classes_stack_and_error(self):
        for value, fraction, exponent, kind in CASES:
            for error in (False, True):
                with self.subTest(value=value, error=error):
                    m = Machine(include_test_ops=False, include_t800_ops=False)
                    m.A, m.B, m.C = value, 5, 0x12345678
                    m.error = error
                    status = m.StatusReg
                    m._secondary(0x63)
                    self.assertEqual((m.A, m.B, m.C),
                                     (fraction, exponent, 20 + kind))
                    self.assertEqual(m.StatusReg, status)

    def test_class_accumulator_wraps(self):
        m = Machine()
        m.A, m.B, m.C = 0x7f800001, 0xffffffff, 9
        m._secondary(0x63)
        self.assertEqual((m.A, m.B, m.C), (0x100, 255, 0xffffffff))
