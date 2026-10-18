"""ROUNDSN RTL expected values are independent of the golden algorithm."""
from tests.core_edge_utils import BaseCoreRtl
from tests.test_roundsn_golden import CASES


class TestRoundsnRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_rounding_and_register_results(self):
        for inputs, expected in CASES:
            for error in (False, True):
                with self.subTest(inputs=inputs, error=error):
                    a, b, c = inputs
                    source = (f'ldc {c}\nldc {b}\nldc {a}\n' +
                              ('seterr\n' if error else '') +
                              'roundsn\ntesterr\nstopp\n')
                    records = self.run_source(source, 6 + int(error))
                    record = records[3 + int(error)]
                    self.assertEqual(tuple(record[reg] for reg in ('A', 'B', 'C')),
                                     expected)
                    self.assertEqual(records[4 + int(error)]['A'], int(not error))
