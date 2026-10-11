"""Analyse pin lifecycle, T425 3.8/Table 3.3; timer heads are preserved RAM."""
from pathlib import Path
import tempfile
import subprocess
import unittest
import shutil
from golden import (Machine, ERROR_FLAG, HALT_ON_ERROR_BIT, MOVE_BIT,
                    GOTO_SNP_BIT, TIMER_BASE, NOT_PROCESS_P, ROM_ENTRY)
from tpasm import assemble
from tests.test_event_alt import build_harness

INITIAL='''
 ajw -16
 ldc 0x80000090
 teststs
 setj0break
 stoperr
'''
BOOT='''
 rev
 ldc 0x80000000
 ldc 0x80000024
 stnl 0
 ldc 0x80000000
 ldc 0x80000028
 stnl 0
 testlds
 testpranal
loop: j loop
'''


class TestAnalyseGolden(unittest.TestCase):
    def test_snapshot_reset_and_flags(self):
        m=Machine(iptr=0x80000070,wptr=0x80001000);blob,_=assemble(INITIAL);m.mem.load(0x80000070,blob)
        m.mem.w32(TIMER_BASE,0x80000b00);m.mem.w32(TIMER_BASE+4,0x80000b80)
        for _ in range(4):m.step()
        m.analyse=True;m.step();self.assertTrue(m.halted)
        halted_i=m.Iptr;halted_w=m.WdescReg
        m.TEnabled=[True,True]
        m.reset(analyse=True,bootfromrom=True)
        self.assertEqual((m.A,m.B),(halted_i,halted_w))
        self.assertEqual(m.StatusReg,ERROR_FLAG|HALT_ON_ERROR_BIT)
        self.assertTrue(m.j0break);self.assertFalse(any(m.TEnabled))
        self.assertEqual(m.rword(TIMER_BASE),0x80000b00)
        self.assertIsNone(m.step());self.assertEqual(m.Iptr,ROM_ENTRY)
        m.reset(analyse=True,bootfromrom=False,boot_iptr=0x80000070,boot_wptr=0x800000a0,boot_c=0x80000010)
        self.assertEqual((m.A,m.B,m.C),(halted_i,halted_w,0x80000010))
        self.assertFalse(any(m.TEnabled));m.analyse=False
        blob,_=assemble(BOOT);m.mem.load(0x80000070,blob)
        for _ in range(7):m.step()
        self.assertEqual(m.rword(TIMER_BASE),NOT_PROCESS_P)
        self.assertEqual(m.rword(TIMER_BASE+4),NOT_PROCESS_P)
        m.reset(analyse=False)
        self.assertEqual(m.StatusReg,0);self.assertFalse(m.j0break)

    def test_start_disables_alarms_preserves_heads(self):
        m=Machine();m.TEnabled=[True,True];m.mem.w32(TIMER_BASE,0x80000b00)
        m._op_start()
        self.assertFalse(any(m.TEnabled));self.assertEqual(m.rword(TIMER_BASE),0x80000b00)


@unittest.skipUnless(shutil.which('verilator'),'verilator not installed')
class TestAnalyseRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.exe=build_harness('analyse_bootstrap')

    def run_sequence(self,rom,boot=BOOT):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'halt.bin';b=Path(d)/'boot.bin'
            a.write_bytes(assemble(INITIAL)[0]);b.write_bytes(assemble(boot)[0])
            r=subprocess.run([self.exe,str(a),str(b),str(int(rom))],capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            return [s.split() for s in r.stdout.splitlines()]

    def test_dynamic_rom_and_link_bootstrap(self):
        for rom in (False,True):
            with self.subTest(rom=rom):
                r=self.run_sequence(rom);h=next(s for s in r if s[0]=='HALT');q=next(s for s in r if s[0]=='RESET')
                self.assertEqual(int(h[1],16),0x80000070+len(assemble(INITIAL)[0]));self.assertEqual(q[1:3],h[1:3]);self.assertEqual(int(q[5],16),0x80000080)
                self.assertEqual(q[6:9],['1','0','0']);self.assertEqual(q[9:],['80000b00','80000b80'])
                if rom:self.assertIn(['ROM_RELEASE','1'],r)
                else:
                    b=next(s for s in r if s[0]=='BOOT')
                    self.assertEqual(b[1],'80000070')
                    self.assertEqual(b[4:6],[h[2],h[1]]) # first rev swaps retained A/B
                    self.assertEqual(b[6],'80000010')
                    self.assertEqual(int(b[7],16),((0x80000070+len(assemble(BOOT)[0])+3)&~3))
                    self.assertTrue(any(s[0]=='T' and s[-2:]==['80000000','80000000'] for s in r))

    def test_program_initializes_heads_before_reusing_timer(self):
        boot=BOOT.replace('loop: j loop', 'ldtimer\nldc 2\nadd\ntin\nldc 91\nloop: j loop')
        r=self.run_sequence(False,boot)
        tin=next(i for i,s in enumerate(r) if s[0]=='T' and s[1:3]==['f','2b'])
        done=next(i for i,s in enumerate(r) if s[0]=='T' and s[3]=='0000005b')
        self.assertLess(tin,done)
        self.assertEqual(r[done][-2:],['80000000','80000000'])
