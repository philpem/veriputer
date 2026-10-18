from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_minint_divisor_sign(self):
        for op in ('div', 'rem'):
            for divisor in (1, -1, 0):
                with self.subTest(op=op, divisor=divisor):
                    records = self.run_source(
                        f'ldc -0x80000000\nldc {divisor}\n{op}\n'
                        'testerr\nstopp\n', 5)
                    valid = divisor != 0 and (op == 'rem' or divisor == 1)
                    expected = (0x80000000 if op == 'div' else 0)
                    self.assertEqual(records[2]['A'], expected if valid
                                     else (0x80000000 if op == 'rem'
                                           else divisor & 0xffffffff))
                    self.assertEqual(records[3]['A'], int(valid))

    def test_remainder_sign_and_preserved_stack(self):
        # ACWG remainder erratum, plus truncation toward zero.
        for dividend, divisor, expected in ((-0x80000000, -1, 0),
                (-0x80000000, 3, 0xfffffffe), (-7, 3, 0xffffffff),
                (7, -3, 1), (-0x80000000, -0x80000000, 0)):
            with self.subTest(dividend=dividend, divisor=divisor):
                records = self.run_source(
                    f'ldc 0x12345678\nldc {dividend}\nldc {divisor}\n'
                    'rem\ntesterr\nstopp\n', 6)
                self.assertEqual(records[3]['A'], expected)
                self.assertEqual(records[3]['B'], 0x12345678)
                self.assertEqual(records[4]['A'], 1)
