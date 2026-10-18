"""XWORD RTL boundaries use explicit outcomes independent of golden."""
from tests.core_edge_utils import BaseCoreRtl
from tests.test_xword_golden import CASES


class TestXwordRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_sign_fill_stack_and_error(self):
        for mask, value, expected in CASES:
            for error in (False, True):
                with self.subTest(mask=mask, value=value, error=error):
                    source = ('ldc 0x76543210\n' +
                              f'ldc {value}\nldc {mask}\n' +
                              ('seterr\n' if error else '') +
                              'xword\ntesterr\nstopp\n')
                    records = self.run_source(source, 6 + int(error))
                    record = records[3 + int(error)]
                    self.assertEqual(tuple(record[reg] for reg in ('A', 'B', 'C')),
                                     (expected, 0x76543210, 0x76543210))
                    self.assertEqual(records[4 + int(error)]['A'], int(not error))
