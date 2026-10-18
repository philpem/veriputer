from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_signed_multiply_error(self):
        cases = [(-1, -1), (-2, 3), (-0x80000000, 1), (0x40000000, 2),
                 (-0x80000000, -1), (0x7fffffff, 1), (0, -1)]
        bounds = (-0x80000000, -65536, -1, 0, 1, 65536, 0x7fffffff)
        cases.extend((a, b) for a in bounds for b in bounds)
        for b, a in cases:
            with self.subTest(a=a, b=b):
                records = self.run_source(
                    f'ldc {b}\nldc {a}\nmul\ntesterr\nstopp\n', 5)
                product = a * b
                self.assertEqual(records[2]['A'], product & 0xffffffff)
                self.assertEqual(records[3]['A'],
                                 int(-0x80000000 <= product <= 0x7fffffff))
