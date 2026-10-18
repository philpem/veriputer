"""Explicit UNPACKSN RTL boundaries independent of golden calculations."""
from tests.core_edge_utils import BaseCoreRtl
from tests.test_unpacksn_golden import CASES


class TestUnpacksnRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_classes_stack_and_error(self):
        for value, fraction, exponent, kind in CASES:
            for error in (False, True):
                with self.subTest(value=value, error=error):
                    source = (f'ldc 5\nldc {value}\n' +
                              ('seterr\n' if error else '') +
                              'unpacksn\ntesterr\nstopp\n')
                    records = self.run_source(source, 5 + int(error))
                    record = records[2 + int(error)]
                    self.assertEqual((record['A'], record['B'], record['C']),
                                     (fraction, exponent, 20 + kind))
                    self.assertEqual(records[3 + int(error)]['A'], int(not error))

    def test_class_accumulator_wraps(self):
        records = self.run_source('ldc 0xffffffff\nldc 0x7f800001\n'
                                  'unpacksn\nstopp\n', 4)
        self.assertEqual(tuple(records[2][reg] for reg in ('A', 'B', 'C')),
                         (0x100, 255, 0xffffffff))
