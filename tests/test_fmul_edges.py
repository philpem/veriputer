"""Independent fractional-multiply RTL result and error-transition checks."""
from tests.core_edge_utils import BaseCoreRtl
from tests.fmul_vectors import VECTORS, FLOORS


class TestFmulRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_vectors(self):
        for (left, right, expected, error), floor in zip(VECTORS, FLOORS):
            with self.subTest(left=left, right=right):
                rows = self.run_source(f'ldc 77\nldc {left}\nldc {right}\n'
                                       'fmul\ntesterr\nstopp\n', 6)
                self.assertEqual((rows[3]['A'], rows[3]['B'], rows[3]['C']),
                                 (expected, 77, floor))
                self.assertEqual(rows[3]['op'], 0x72)
                self.assertEqual(rows[4]['A'], int(not error))

    def test_sticky_error(self):
        rows = self.run_source('seterr\nldc 0x40000000\nldc 0x40000000\n'
                               'fmul\ntesterr\nstopp\n', 6)
        self.assertEqual(rows[3]['A'], 0x20000000)
        self.assertEqual(rows[4]['A'], 0)

    def test_halt_on_error_transition(self):
        for old_error in (False, True):
            with self.subTest(old_error=old_error):
                source = ('seterr\n' if old_error else '') + (
                    'sethalterr\nldc -0x80000000\nldc -0x80000000\n'
                    'fmul\nldc 99\n')
                rows = self.run_source(source, 5 + int(old_error))
                self.assertEqual(rows[3 + int(old_error)]['A'], 0x80000000)
                self.assertEqual(len(rows), 5 + int(old_error) if old_error else 4)
                if old_error:
                    self.assertEqual(rows[-1]['A'], 99)
