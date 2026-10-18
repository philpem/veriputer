import unittest
from golden import Machine
from tests.core_edge_utils import BaseCoreRtl

class TestGolden(unittest.TestCase):
    def test_logical_shift(self):
        for n in (0, 1, 16, 31, 32, 33):
            m = Machine()
            m.A, m.B = n, 0xffffffff
            m._op_shr()
            self.assertEqual(m.A, 0xffffffff >> n if n < 32 else 0)


class TestRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_logical_shift(self):
        for n in (0, 1, 16, 31, 32, 33):
            with self.subTest(n=n):
                records = self.run_source(f'ldc -1\nldc {n}\nshr\nstopp\n', 4)
                self.assertEqual(records[2]['A'],
                                 0xffffffff >> n if n < 32 else 0)
