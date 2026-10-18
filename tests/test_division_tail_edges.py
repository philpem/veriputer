"""Literal register-tail compatibility, independent of golden agreement."""
from tests.core_edge_utils import BaseCoreRtl
from tests.division_tail_vectors import VECTORS, source


class TestDivisionTailsRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_literal_vectors(self):
        for op, a, b, c, ra, rb, rc, error in VECTORS:
            for sticky in (False, True):
                with self.subTest(op=op, a=a, b=b, sticky=sticky):
                    rows = self.run_source(source(op, a, b, c, sticky),
                                           6 + int(sticky))
                    record = rows[3 + int(sticky)]
                    self.assertEqual((record['A'], record['B'], record['C']),
                                     (ra, rb, rc))
                    self.assertEqual(rows[4 + int(sticky)]['A'],
                                     int(not (error or sticky)))

    def test_halt_on_error_transition(self):
        for op in ('div', 'rem', 'ldiv'):
            for sticky in (False, True):
                with self.subTest(op=op, sticky=sticky):
                    text = (('seterr\n' if sticky else '') +
                            f'sethalterr\nldc 0\nldc 7\nldc 0\n{op}\nldc 99\n')
                    rows = self.run_source(text, 6 + int(sticky))
                    self.assertEqual(len(rows), 6 + int(sticky) if sticky else 5)
                    if sticky:
                        self.assertEqual(rows[-1]['A'], 99)
