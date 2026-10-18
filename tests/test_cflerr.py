"""CFLERR RTL checks against explicit class outcomes, independent of golden."""
from tests.core_edge_utils import BaseCoreRtl


class TestCflerrRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_classes_and_sticky_error(self):
        cases = ((0, False), (0x80000000, False), (1, False),
                 (0x007fffff, False), (0x00800000, False),
                 (0x7f7fffff, False), (0xff7fffff, False),
                 (0x7f800000, True), (0xff800000, True),
                 (0x7f800001, True), (0x7fc00000, True),
                 (0xff800001, True), (0xffffffff, True))
        for value, exceptional in cases:
            for initial_error in (False, True):
                with self.subTest(value=value, initial_error=initial_error):
                    source = ('ldc 0x87654321\nldc 0x12345678\n' +
                              f'ldc {value}\n' +
                              ('seterr\n' if initial_error else '') +
                              'cflerr\ntesterr\nstopp\n')
                    records = self.run_source(source, 6 + int(initial_error))
                    record = records[3 + int(initial_error)]
                    self.assertEqual((record['A'], record['B'], record['C']),
                                     (value, 0x12345678, 0x87654321))
                    self.assertEqual(records[4 + int(initial_error)]['A'],
                                     int(not (initial_error or exceptional)))
