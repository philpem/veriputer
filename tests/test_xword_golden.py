"""Defined part-word sign extension and measured noncanonical outcomes."""
import unittest
from golden import Machine
from tp_isa import SECONDARY

# Literal (sign mask, input B, result A), including observed noncanonical B.
CASES = (
    (1, 0, 0), (1, 1, 0xffffffff),
    (8, 7, 7), (8, 8, 0xfffffff8), (8, 9, 0xfffffff9),
    (0x80, 0x7f, 0x7f), (0x80, 0x80, 0xffffff80),
    (0x80, 0xff, 0xffffffff),
    (0x80, 0x12345601, 0x12345601),
    (0x80, 0x12345680, 0xffffff80),
    (0x80000000, 0x7fffffff, 0x7fffffff),
    (0x80000000, 0x80000001, 0x80000001),
    # TVS2 T425C/T805G snapshot xword: noncanonical bound compatibility.
    (0x0c0b0a09, 0x100f0e0d, 0xf7efefef),
)


class TestXwordGolden(unittest.TestCase):
    def test_sign_fill_stack_and_error(self):
        for mask, value, expected in CASES:
            for error in (False, True):
                with self.subTest(mask=mask, value=value, error=error):
                    m = Machine()
                    m.A, m.B, m.C = mask, value, 0x76543210
                    m.error = error
                    status = m.StatusReg
                    m._secondary(SECONDARY['xword'])
                    self.assertEqual((m.A, m.B, m.C),
                                     (expected, 0x76543210, 0x76543210))
                    self.assertEqual(m.StatusReg, status)
