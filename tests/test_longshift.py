"""Long shift RTL checks use literal outcomes independent of golden."""
from tests.core_edge_utils import BaseCoreRtl
from tests.test_longshift_golden import CASES


class TestLongshiftRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_boundaries_and_sticky_error(self):
        for count, left, right in CASES:
            for op, expected in (('lshl', left), ('lshr', right)):
                for error in (False, True):
                    with self.subTest(count=count, op=op, error=error):
                        source = ('ldc 0x89abcdef\nldc 0x12345679\n' +
                                  f'ldc {count}\n' +
                                  ('seterr\n' if error else '') +
                                  f'{op}\ntesterr\nstopp\n')
                        records = self.run_source(source, 6 + int(error))
                        record = records[3 + int(error)]
                        self.assertEqual(tuple(record[reg] for reg in ('A', 'B', 'C')),
                                         expected)
                        self.assertEqual(records[4 + int(error)]['A'], int(not error))
