from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    BOOT_LINK = True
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
