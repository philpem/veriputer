"""An ALT wake flag must not wake an unrelated later soft-channel waiter.

Reference: t414b.occ Input/Output 998-1085 and SaveRegsPendingSoftIO:
only output to a Waiting.p ALT receiver adds Run(peer) after parking.
An empty channel parks either direction without Run. These original programs
park the receiver on a timer before it becomes the distinct later sender.
"""
import unittest

from golden import Machine
from tpasm import assemble

from tests.core_edge_utils import BaseCoreRtl

BASE = 0x80000070
MARKER = 0x80000f30
OBSERVED = 0x80000f34
PAYLOAD = 0x80000f38


def program(timed=False):
    start_alt = ('talt\nldc 1000000\nldc 1\nenbt\n' if timed else 'alt\n')
    wait = 'taltwt\n' if timed else 'altwt\n'
    cancel = 'ldc 1000000\nldc 1\nldc 0\ndist\n' if timed else ''
    return '''ajw -8
        ldc 0x80000000
        ldc 0x80000f00
        stnl 0
        ldc 0x80000000
        ldc 0x80000f04
        stnl 0
        ldc first_sender - first_started
        ldc 0x80000e00
        startp
    first_started:
    ''' + start_alt + '''ldc 0x80000f00
        ldc 1
        enbc
    ''' + wait + '''ldc 0x80000f00
        ldc 1
        ldc 0
        disc
    ''' + cancel + '''altend
        ldc 0x80000f10
        ldc 0x80000f00
        ldc 4
        in
        ldtimer
        adc 20
        tin
        ldc 1
        ldc 0x80000f30
        stnl 0
        ldc 0x80000f04
        ldc 0x11223344
        outword
        stopp
    first_sender:
        ldc 0x80000f00
        ldc 0x5a
        outword
        ldc 0x80000f20
        ldc 0x80000f04
        ldc 4
    later_input:
        in
        ldc 0x80000f30
        ldnl 0
        ldc 0x80000f34
        stnl 0
        ldc 0x80000f20
        ldnl 0
        ldc 0x80000f38
        stnl 0
        stopp
    '''


def assert_delivery(test, rows):
    events = [(i, address, new) for i, row in enumerate(rows)
              for address, old, new in row['writes']]
    positions = {}
    # Reject any early read of the zero marker or unfilled receive buffer,
    # even if a later legitimate rendezvous produces the right value too.
    for address, expected in ((OBSERVED, 1), (PAYLOAD, 0x11223344)):
        test.assertEqual([new for _, addr, new in events if addr == address],
                         [expected], hex(address))
    for address, expected in ((OBSERVED, 1), (PAYLOAD, 0x11223344), (MARKER, 1)):
        matches = [i for i, addr, value in events if addr == address and value == expected]
        test.assertEqual(len(matches), 1, (hex(address), expected, events[-20:]))
        positions[address] = matches[0]
    test.assertLess(positions[MARKER], positions[OBSERVED])
    # The first sender's later input must park on the empty channel, not
    # rendezvous with a descriptor left by its own spurious resumption.
    waits = [row for row in rows if row['fn'] == 15 and row['op'] == 7
             and any(address == 0x80000f04 and old == 0x80000000
                     and new == 0x80000e01 for address, old, new in row['writes'])]
    test.assertEqual(len(waits), 1)


class TestGolden(unittest.TestCase):
    def test_distinct_sender_releases_later_waiter(self):
        for timed in (False, True):
            with self.subTest(timed=timed):
                blob, _ = assemble(program(timed))
                m = Machine(iptr=BASE, wptr=0x80001000)
                m.mem.load(BASE, blob)
                m.run(5000)
                assert_delivery(self, m.trace)


class TestRtl(BaseCoreRtl):
    BOOT_LINK = True
    def test_distinct_sender_releases_later_waiter(self):
        for timed in (False, True):
            with self.subTest(timed=timed):
                rows = self.run_source(program(timed), 200)
                assert_delivery(self, rows)


if __name__ == '__main__':
    unittest.main()
