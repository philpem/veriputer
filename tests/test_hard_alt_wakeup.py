"""A parked hard-link ALT wakes through State.s at Wptr - 12.

Reference: t414b.occ HandleChannelRequest. A second genuine CPU returns the
local outputter's known data over the unchanged parallel Link1/Link2 connection.
"""
import json
import shutil
import unittest

from tests.soc2_utils import ROOT, run_pair
from tpasm import assemble


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestRtl(unittest.TestCase):
    def test_hard_alt_waiting_wakeup(self):
        source = (ROOT / 'tests/channels/chan_alt.asm').read_text()
        main, peer = source.split('peer:\n')
        # Keep the original STARTP and parked ALT scheduling sequence. The
        # main and its local peer now use opposite directions of Link1.
        source = (main.replace('0x80000B00', '0x80000014') + 'peer:\n' +
                  peer.replace('0x80000B00', '0x80000004'))
        # The original child sends one completion byte after OUT16. It
        # remains blocked on that second transfer while the remote CPU echoes
        # the data, keeping the real link engine live until main's selected IN.
        source = source.rsplit('        stopp', 1)[0] + '        ldc 0x80000b20\n        ldc 0x80000004\n        ldc 1\n        out\n        stopp\n'
        words = (0x11223344, 0x55667788, 0x99aabbcc, 0xddeeff00)
        echo = '''
            ajw -128
            ldc 0x80000000
            ldc 0x80000018
            stnl 0
            ldc 0x80000000
            ldc 0x80000008
            stnl 0
            ldc 0x80000b00
            ldc 0x80000018
            ldc 16
            in
            ldc 0x80000b00
            ldc 0x80000008
            ldc 16
            out
            ldc 0x80000b80
            ldc 0x80000018
            ldc 1
            in
            stopp
        '''
        (records, peer_records), directory = run_pair(
            self, assemble(source)[0], assemble(echo)[0], steps=400)
        self.assertTrue(any(r['fn'] == 15 and r['op'] == 7 for r in records),
                        'ALT never resumed to execute its selected input')
        state_address = 0x80001000 - 16 - 12
        writes = [write for row in records for write in row['writes']]
        self.assertTrue(any(w[0] == state_address and w[2] == 0x80000002 for w in writes),
                        'main never parked with State.s=Waiting.p')
        self.assertTrue(any(w[0] == state_address and w[2] == 0x80000003 for w in writes),
                        'the hard-link event never marked the parked main Ready.p')
        self.assertTrue(any(r['fn'] == 15 and r['op'] == 7 for r in peer_records))
        self.assertEqual(sum(r['fn'] == 15 and r['op'] == 11 for r in records), 2)
        self.assertEqual(sum(r['fn'] == 15 and r['op'] == 7 for r in peer_records), 2)
        self.assertTrue(any(r['fn'] == 15 and r['op'] == 11 for r in peer_records))
        memory = json.loads((directory / 'mem0.json').read_text())
        self.assertEqual([memory[f'{0x80000b10+4*i:08x}'] for i in range(4)], list(words))
        remote = json.loads((directory / 'mem1.json').read_text())
        self.assertEqual(remote['80000b80'] & 255, words[0] & 255,
                         'remote never accepted the final completion token')
