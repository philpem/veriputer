import unittest
from golden import Machine
from tests.core_edge_utils import BaseCoreRtl

class TestGolden(unittest.TestCase):
    def test_exact_long_sum_carry(self):
        for a, b, carry in ((0xffffffff, 1, 0), (0xffffffff, 0, 1),
                            (0x80000000, 0x80000000, 0)):
            m = Machine()
            m.A, m.B, m.C = a, b, carry
            m._op_lsum()
            self.assertEqual((m.A, m.B), (0, 1))


class TestRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_exact_long_sum_carry(self):
        records = self.run_source('ldc 1\nldc -1\nldc 0\nlsum\nstopp\n', 5)
        self.assertEqual((records[3]['A'], records[3]['B']), (0, 1))
