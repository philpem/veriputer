"""LDINF RTL assertions use explicit reference outcomes, independent of golden."""
from tests.core_edge_utils import BaseCoreRtl


class TestLdinfRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_stack_and_error_boundaries(self):
        for a, b in ((0, 0xffffffff), (0x80000000, 0x7fffffff),
                     (0x7f800000, 0xff800000)):
            for error in (False, True):
                with self.subTest(a=a, b=b, error=error):
                    # SETERR preserves the stack; TESTERR returns !Error.
                    source = (f'ldc {b}\nldc {a}\n' +
                              ('seterr\n' if error else '') +
                              'ldinf\ntesterr\nstopp\n')
                    records = self.run_source(source, 5 + int(error))
                    record = records[2 + int(error)]
                    self.assertEqual((record['A'], record['B'], record['C']),
                                     (0x7f800000, a, b))
                    self.assertEqual(records[3 + int(error)]['A'], int(not error))

    def test_repeated_push(self):
        records = self.run_source('ldc 1\nldinf\nldinf\nldinf\nstopp\n', 5)
        self.assertEqual(tuple(records[3][reg] for reg in ('A', 'B', 'C')),
                         (0x7f800000,) * 3)
