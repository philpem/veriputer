"""TALTWT must read State.s even when the preceding RAM read is unrelated.

Reference: t414b.occ1675–1683. An enabled skip guard makes State.s Ready;
TALTWT reads that word into C, records the current timer and continues.
"""
import unittest
from golden import Machine
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl

BASE = 0x80000070
MARKER = 0x80000f30
READY = 0x80000003
POISON = 0x12345678

SOURCE = '''ajw -8
    ldc 0x12345678
    stl 2
    talt
    ldc 1
    enbs
    ldl 2
    taltwt
    ldc 1
    ldc 0
    diss
    altend
    ldc 0x5a
    ldc 0x80000f30
    stnl 0
    stopp
'''


def assert_ready(test, rows):
    waits = [row for row in rows if row['fn'] == 15 and row['op'] == 0x51]
    test.assertEqual(len(waits), 1, 'TALTWT must commit once')
    wait = waits[0]
    prior = rows[rows.index(wait) - 1]
    test.assertEqual((prior['fn'], prior['op'], prior['A']), (7, 2, POISON))
    test.assertEqual(wait['C'], READY, 'TALTWT must read State.s, not the preceding LDL value')
    time_writes = [new for address, old, new in wait['writes']
                   if address == wait['Wptr'] - 20]
    test.assertEqual(len(time_writes), 1, 'Ready path records Time.s')
    marker = [new for row in rows for address, old, new in row['writes']
              if address == MARKER]
    test.assertEqual(marker, [0x5a], 'Ready skip guard must keep the process runnable')


class TestGolden(unittest.TestCase):
    def test_skip_ready_survives_unrelated_workspace_read(self):
        blob, _ = assemble(SOURCE)
        model = Machine(iptr=BASE, wptr=0x80001000)
        model.mem.load(BASE, blob)
        model.run(100)
        assert_ready(self, model.trace)


class TestRtl(BaseCoreRtl):
    BOOT_LINK = True
    def test_skip_ready_survives_unrelated_workspace_read(self):
        assert_ready(self, self.run_source(SOURCE, 100))


if __name__ == '__main__':
    unittest.main()
