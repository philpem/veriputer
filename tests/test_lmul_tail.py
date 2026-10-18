"""LMUL RTL checks against literal results, not golden calculations."""
from tests.core_edge_utils import BaseCoreRtl
from tests.test_lmul_tail_golden import CASES


class TestLmulTailRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_results_and_sticky_error(self):
        for inputs, expected in CASES:
            for error in (False, True):
                with self.subTest(inputs=inputs, error=error):
                    a, b, c = inputs
                    source = (f'ldc {c}\nldc {b}\nldc {a}\n' +
                              ('seterr\n' if error else '') +
                              'lmul\ntesterr\nstopp\n')
                    records = self.run_source(source, 6 + int(error))
                    record = records[3 + int(error)]
                    self.assertEqual(tuple(record[reg] for reg in ('A', 'B', 'C')),
                                     expected)
                    self.assertEqual(records[4 + int(error)]['A'], int(not error))
