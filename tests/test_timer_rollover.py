from tests.core_edge_utils import BaseCoreRtl

class TestRtl(BaseCoreRtl):
    BOOT_LINK = True
    def test_timer_rollover_wait(self):
        records = self.run_source('ldc -16\nsttimer\nldc 16\ntin\n'
                                  'ldtimer\nstopp\n', 6)
        self.assertLess(records[4]['A'], 0x80000000)
        self.assertGreaterEqual(records[4]['A'], 17)
