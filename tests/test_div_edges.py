from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    def test_minint_divisor_sign(self):
        for op in ('div', 'rem'):
            for divisor in (1, -1, 0):
                with self.subTest(op=op, divisor=divisor):
                    records = self.run_source(
                        f'ldc -0x80000000\nldc {divisor}\n{op}\n'
                        'testerr\nstopp\n', 5)
                    expected = (0x80000000 if op == 'div' else 0)
                    self.assertEqual(records[2]['A'], expected if divisor == 1
                                     else divisor & 0xffffffff)
                    self.assertEqual(records[3]['A'], int(divisor == 1))
