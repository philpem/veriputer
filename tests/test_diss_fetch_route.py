"""Word-end diss must finish its selection read/write sequencer.

Reference t414b.occ 775-787 (IsThisSelectedProcess), 1589-1597 (o.diss).
The guard returns TRUE and writes its offset to the selection word.
"""
import unittest
import shutil
from tpasm import assemble
from tests.test_event_alt import build_harness,run_harness

@unittest.skipUnless(shutil.which('verilator'),'verilator not installed')
class TestDissFetchRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.exe=build_harness('event_move')

    def test_word_end_selection_sequencer(self):
        body='alt\nldc 1\nenbs\naltwt\nldc 1\nldc 7\n'
        source='ajw -16\n'+body
        pad=(2-len(assemble(source)[0]))%4
        prefix='ajw -16\n'+'ldc 0\n'*pad+body
        diss_pc=0x80000070+len(assemble(prefix)[0])
        self.assertEqual((diss_pc+1)&3,3)
        source=prefix+'diss\nstl 1\nloop: j loop\n'
        r=run_harness(self.exe,source,-1)
        diss=[x for x in r if x[0]=='T' and x[2:4]==['f','30']]
        self.assertEqual(len(diss),1,'diss was skipped at the word boundary')
        self.assertEqual(int(diss[0][1],16),diss_pc)
        self.assertEqual(diss[0][4],'00000001')
        self.assertTrue(any(x[0]=='W' and x[1:3]==['80000fc0','00000007'] for x in r))
        self.assertTrue(any(x[0]=='W' and x[1:3]==['80000fc4','00000001'] for x in r))
