"""A parked hard-link ALT wakes through State.s at Wptr - 12.

Reference: t414b.occ HandleChannelRequest.
"""
from tests.core_edge_utils import BaseCoreRtl, ROOT


class TestRtl(BaseCoreRtl):
    def test_hard_alt_waiting_wakeup(self):
        source = (ROOT / 'tests/channels/chan_alt.asm').read_text()
        main, peer = source.split('peer:\n')
        source = (main.replace('0x80000F00', '0x80000010') + 'peer:\n' +
                  peer.replace('0x80000F00', '0x80000000'))
        records = self.run_source(source, 80, loopback=True)
        self.assertTrue(any(r['fn'] == 15 and r['op'] == 7 for r in records),
                        'ALT never resumed to execute its selected input')
