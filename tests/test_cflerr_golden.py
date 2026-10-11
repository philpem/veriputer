"""Original packed-single class boundaries from ACWG 7.11.3."""
import unittest
from golden import Machine
from tp_isa import SECONDARY, encode_opr


class TestCflerrGolden(unittest.TestCase):
    def test_encoding(self):
        self.assertEqual(SECONDARY['cflerr'], 0x73)
        self.assertEqual(encode_opr(0x73), bytes([0x27, 0xf3]))

    def test_classes_and_sticky_error(self):
        cases = ((0, False), (0x80000000, False), (1, False),
                 (0x007fffff, False), (0x00800000, False),
                 (0x7f7fffff, False), (0xff7fffff, False),
                 (0x7f800000, True), (0xff800000, True),
                 (0x7f800001, True), (0x7fc00000, True),
                 (0xff800001, True), (0xffffffff, True))
        for value, exceptional in cases:
            for initial_error in (False, True):
                with self.subTest(value=value, initial_error=initial_error):
                    m = Machine(include_test_ops=False, include_t800_ops=False)
                    m.A, m.B, m.C = value, 0x12345678, 0x87654321
                    m.error = initial_error
                    m._secondary(0x73)
                    self.assertEqual((m.A, m.B, m.C),
                                     (value, 0x12345678, 0x87654321))
                    self.assertEqual(m.error, initial_error or exceptional)

    def test_halt_only_on_new_error(self):
        for initial_error in (False, True):
            m = Machine()
            m.A = 0x7f800000
            m.error = initial_error
            m.halterr = True
            m._secondary(0x73)
            self.assertEqual(m.error_halt, not initial_error)
