from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    def test_link_word_byte_read_uses_reserved_bank(self):
        for lane in range(4):
            with self.subTest(lane=lane):
                records = self.run_source(
                    'ldc 0xd4c3b2a1\nldc 0x80000000\nstnl 0\n'
                    f'ldc {0x80000000 + lane}\nlb\nstopp\n', 6)
                self.assertEqual(records[4]['A'], (0xd4c3b2a1 >> (8 * lane)) & 255)

    def test_link_word_byte_merge(self):
        for lane in range(4):
            with self.subTest(lane=lane):
                records = self.run_source(
                    'ldc 0x12345678\nldc 0x80000000\nstnl 0\nldc 0xaa\n'
                    f'ldc {0x80000000 + lane}\nsb\n'
                    'ldc 0x80000000\nldnl 0\nstopp\n', 9)
                mask = 0xff << (8 * lane)
                self.assertEqual(records[7]['A'],
                                 (0x12345678 & ~mask) | (0xaa << (8 * lane)))
