"""Deleting a channel-woken ALT must reload the remaining timer deadline.

Original regression for t414b.occ DeleteFinalStep, lines 729-737: a
nonempty timer queue reloads TNext from the remaining head's Time.s.
Both ALT receivers genuinely wait before a distinct sender wakes the first.
"""
import unittest

from golden import Machine
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl

BASE = 0x80000070
B_WORKSPACE = 0x80000e00
B_DEADLINE = 200
B_CLOCK = 0x80000f30
B_SELECTED = 0x80000f34
A_DELETED = 0x80000f38

SOURCE = '''
    ajw -8
    ldc 0x80000000
    ldc 0x80000f00
    stnl 0
    ldc timer_b - b_started
    ldc 0x80000e00
    startp
b_started:
    ldc sender - sender_started
    ldc 0x80000d00
    startp
sender_started:
    talt
    ldc 20
    ldc 1
    enbt
    ldc 0x80000f00
    ldc 1
    enbc
    taltwt
    ldc 0x80000f00
    ldc 1
    ldc 0
    disc
    ldc 20
    ldc 1
    ldc 0
    dist
    ldc 1
    ldc 0x80000f38
    stnl 0
    altend
    ldc 0x80000f10
    ldc 0x80000f00
    ldc 4
    in
    stopp
timer_b:
    talt
    ldc 200
    ldc 1
    enbt
    taltwt
    ldtimer
    ldc 0x80000f30
    stnl 0
    ldc 200
    ldc 1
    ldc 0
    dist
    ldc 0x80000f34
    stnl 0
    altend
    stopp
sender:
    ldc 5
    tin
    ldc 0x80000f00
    ldc 0x55aa33cc
    outword
    stopp
'''


def assert_deadline(test, rows):
    writes = [(i, addr, old, new) for i, row in enumerate(rows)
              for addr, old, new in row['writes']]
    observed = [new for _, addr, _, new in writes if addr == B_CLOCK]
    test.assertEqual(len(observed), 1, 'remaining timer must eventually run')
    test.assertGreaterEqual(observed[0], B_DEADLINE + 1,
                            'remaining timer fired before its literal deadline')
    test.assertEqual([new for _, addr, _, new in writes if addr == B_SELECTED],
                     [1], 'remaining timer guard must be selected')
    deleted = [i for i, addr, _, new in writes if addr == A_DELETED and new == 1]
    fired = [i for i, addr, _, _ in writes if addr == B_CLOCK]
    test.assertEqual(len(deleted), 1)
    test.assertLess(deleted[0], fired[0])
    waiters = [row['Wptr'] for row in rows
               if row['fn'] == 15 and row['op'] == 0x51
               and any(addr == row['Wptr'] - 12 and new == 0x80000002
                       for addr, old, new in row['writes'])]
    test.assertEqual(sorted(waiters), [B_WORKSPACE, 0x80000fe0],
                     'both timed ALTs must genuinely enter Waiting.p')
    # Require the intended nonempty-delete path, rather than merely exercising
    # a timer that happened not to overlap the channel-woken ALT.
    deletes = [row for row in rows if row['fn'] == 15 and row['op'] == 0x2e
               and row['Wptr'] != B_WORKSPACE and row['B'] == B_WORKSPACE]
    test.assertEqual(len(deletes), 1)
    test.assertEqual(deletes[0]['A'], 0)
    test.assertTrue(any(addr == B_WORKSPACE - 20 and new == B_DEADLINE + 1
                        for _, addr, _, new in writes))
    selections = [row for row in rows if row['fn'] == 15 and row['op'] == 0x2e
                  and row['Wptr'] == B_WORKSPACE]
    test.assertEqual([row['A'] for row in selections], [1])


class TestGolden(unittest.TestCase):
    def test_remaining_timer_keeps_future_deadline(self):
        blob, _ = assemble(SOURCE)
        model = Machine(iptr=BASE, wptr=0x80001000)
        model.mem.load(BASE, blob)
        model.run(20000)
        assert_deadline(self, model.trace)


class TestRtl(BaseCoreRtl):
    BOOT_LINK = True
    def test_remaining_timer_keeps_future_deadline(self):
        assert_deadline(self, self.run_source(SOURCE, 200))


if __name__ == '__main__':
    unittest.main()
