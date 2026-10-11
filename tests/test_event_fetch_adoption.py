"""An event service at a word-end prefix must not adopt over diverted decode.

Before the gate, pfix 4 at #8000007f is skipped and altwt (#44) executes
as rev (#04); this checks the executed operation independently of the model.
"""
import unittest
import shutil
from tests.test_event_alt import build_harness,run_harness

@unittest.skipUnless(shutil.which('verilator'),'verilator not installed')
class TestEventFetchAdoption(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.exe=build_harness('event_move')
    def test_event_interrupts_word_end_prefix(self):
        source='''
            ajw -16
            alt
            ldc 0x80000020
            ldc 1
            enbc
            altwt
            ldc 0x80000020
            ldc 1
            ldc 9
            disc
            ldc 0x80000800
            ldc 0x80000020
            ldc 1
            in
        loop: j loop
        '''
        r=run_harness(self.exe,source,5)
        at=[x for x in r if x[0]=='T' and x[1]=='8000007f']
        self.assertEqual(len(at),1)
        self.assertEqual(at[0][2:4],['f','44'])
        self.assertTrue(any(x[0]=='T' and x[2:4]==['f','2f'] and x[4]=='00000001' for x in r))
