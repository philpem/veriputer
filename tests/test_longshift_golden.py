"""Long shift arithmetic boundaries and measured T425A compatibility."""
import unittest
from golden import Machine
from tp_isa import SECONDARY

# Literal double-word boundary results; C duplicates the high word.
CASES = (
    (0, (0x12345679, 0x89abcdef, 0x89abcdef),
        (0x12345679, 0x89abcdef, 0x89abcdef)),
    (31, (0x80000000, 0x891a2b3c, 0x891a2b3c), (0x13579bde, 1, 1)),
    (32, (0, 0x12345679, 0x12345679), (0x89abcdef, 0, 0)),
    (63, (0, 0x80000000, 0x80000000), (1, 0, 0)),
    (64, (0, 0, 0), (0, 0, 0)),
    (65, (0, 0, 0), (0, 0, 0)),
    (0xffffffff, (0, 0, 0), (0, 0, 0)),
)


class TestLongshiftGolden(unittest.TestCase):
    def test_boundaries_and_sticky_error(self):
        for count, left, right in CASES:
            for op, expected in (('lshl', left), ('lshr', right)):
                for error in (False, True):
                    with self.subTest(count=count, op=op, error=error):
                        m = Machine()
                        m.A, m.B, m.C = count, 0x12345679, 0x89abcdef
                        m.error = error
                        status = m.StatusReg
                        m._secondary(SECONDARY[op])
                        self.assertEqual((m.A, m.B, m.C), expected)
                        self.assertEqual(m.StatusReg, status)
