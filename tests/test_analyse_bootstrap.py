"""Analyse pin lifecycle, T425 3.8/Table 3.3; timer heads are preserved RAM."""
from pathlib import Path
import tempfile
import subprocess
import unittest
import shutil
from golden import (Machine, ERROR_FLAG, HALT_ON_ERROR_BIT, MOVE_BIT,
                    GOTO_SNP_BIT, TIMER_BASE, NOT_PROCESS_P, ROM_ENTRY)
from tpasm import assemble
from cpu_boot import build_link_image
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import build_model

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


# These expected snapshots qualify the repository's post-instruction policy;
# T425 3.9 does not resolve branch/scheduler ordering against its +1 wording.
def control_flow_cases():
    prefix='ajw -16\nldc 0\nteststs\n'
    cases=[]
    source=prefix+'setj0break\nj 4\nafter:\n'
    _,labels=assemble(source)
    cases.append(('single-byte-j',source,0x80000070+labels['after']+4,0x80000fc1))
    for backward in (False,True):
        body='setj0break\n'+('j -32' if backward else 'j target')+'\nafter:\n'
        if not backward: body+='.org 0x190\ntarget: ldc 99\n'
        source=prefix+body
        _,labels=assemble(source)
        expected=0x80000070+(labels['after']-32 if backward else labels['target'])
        cases.append(('prefixed-j-back' if backward else 'prefixed-j-forward',source,expected,0x80000fc1))
    source=prefix+'ldc 2\nldc 0x80000c04\nstnl 0\nsetj0break\nldc 0x80000c00\nldc 32\nlend\nafter:\n'
    _,labels=assemble(source)
    cases.append(('taken-lend',source,0x80000070+labels['after']-32,0x80000fc1))
    source=prefix+'setj0break\nldc 0\nldc 0x80000c00\nstartp\nafter:\n'
    _,labels=assemble(source)
    cases.append(('startp-queued-child',source,0x80000070+labels['after'],0x80000fc1))
    for count in (1,2):
        source=prefix+f'ldc 0x80000200\nldc 0x80000c00\nstnl 0\nldc {count}\nldc 0x80000c04\nstnl 0\nsetj0break\nldc 0x80000c00\nendp\nafter:\n'
        _,labels=assemble(source)
        cases.append((f'endp-count-{count}',source,0x80000200 if count==1 else 0x80000070+labels['after'],0x80000c01 if count==1 else 0x80000fc1))
    return cases


class TestAnalyseGolden(unittest.TestCase):
    def test_control_flow_snapshot_policy(self):
        for name,source,expected_i,expected_w in control_flow_cases():
            with self.subTest(case=name):
                m=Machine(iptr=0x80000070,wptr=0x80001000)
                m.mem.load(0x80000070,assemble(source)[0])
                for _ in range(100):
                    record=m.step()
                    if record and record['fn']==15 and record['op']==0xb3:
                        m.analyse=True
                    if m.debug_stopped: break
                self.assertTrue(m.debug_stopped)
                m.reset(analyse=True,bootfromrom=True)
                self.assertEqual((m.A,m.B),(expected_i,expected_w))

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
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[1]
        cls.exe=build_model([
            'verilator','--cc','--exe','--build','-j','2','-Wno-fatal',
            '-I'+str(root/'rtl/t425'),'--top-module','analyse_bootstrap_dut',
            '--Mdir',str(root/'obj/analyse_bootstrap_boot'),'-o','analyse_bootstrap',
            '-CFLAGS','-std=c++17',*map(str,all_sources(root)),
            str(root/'tb/analyse_bootstrap_dut.v'),str(root/'tb/tb_analyse_bootstrap.cpp')])

    def run_sequence(self,rom,boot=BOOT,initial=INITIAL,mode=None):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'halt.bin';b=Path(d)/'boot.bin'
            a.write_bytes(assemble(initial)[0]);b.write_bytes(assemble(boot)[0])
            setup='ldc 0x80000b00\nldc 0x80000024\nstnl 0\nldc 0x80000b80\nldc 0x80000028\nstnl 0\n'
            a.with_name(a.name+'.boot').write_bytes(
                build_link_image(a.read_bytes(),software_setup=setup).stream)
            r=subprocess.run([self.exe,str(a),str(b),str(int(rom)), *([mode] if mode else [])],capture_output=True,text=True)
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

    def test_outstanding_input_continues_after_analyse_halt(self):
        initial=INITIAL.replace('0x80000090', '0').replace(' ajw -16', ' ajw -16\n ldc 0x80000000\n ldc 0x80000010\n stnl 0').replace('stoperr', 'ldc 0x80000c00\nldc 0x80000010\nldc 3\nin')
        r=self.run_sequence(False,initial=initial,mode='input')
        self.assertIn(['INPUT','3','3'],r)
        h=next(s for s in r if s[0]=='HALT')
        self.assertEqual(int(h[1],16),0x80000070+len(assemble(initial)[0]))
        self.assertEqual(int(h[2],16),0x80000fc1)

    def test_error_halt_single_byte_adc_snapshot(self):
        initial=INITIAL.replace('0x80000090','0x80').replace('stoperr','ldc 0x7fffffff\nadc 1')
        expected=0x80000070+len(assemble(initial)[0])+1
        for rom in (False,True):
            r=self.run_sequence(rom,initial=initial,mode='error')
            h=next(s for s in r if s[0]=='HALT')
            q=next(s for s in r if s[0]=='RESET')
            self.assertEqual(int(h[1],16),expected)
            self.assertEqual(int(q[1],16),expected)
            self.assertEqual(q[2],h[2])

    def test_error_halt_prefixed_adc_snapshot(self):
        initial=INITIAL.replace('0x80000090','0x80').replace('stoperr','ldc 0x7fffffff\nadc 16')
        expected=0x80000070+len(assemble(initial)[0])+1
        r=self.run_sequence(False,initial=initial,mode='error')
        q=next(s for s in r if s[0]=='RESET')
        self.assertEqual(int(q[1],16),expected)
        self.assertEqual(int(q[2],16),0x80000fc1)

    def test_analyse_control_flow_snapshot_policy(self):
        for name,initial,expected_i,expected_w in control_flow_cases():
            for rom in (False,True):
                with self.subTest(case=name,rom=rom):
                    r=self.run_sequence(rom,initial=initial)
                    q=next(s for s in r if s[0]=='RESET')
                    self.assertEqual((int(q[1],16),int(q[2],16)),(expected_i,expected_w))

    def test_outstanding_output_completes_after_error_halt(self):
        initial="""
ajw -16
ldc 0x80000000
ldc 0x80000020
stnl 0
ldc 0x00434241
ldc 0x80000c00
stnl 0
ldc controller+0x80000070
ldc 0x80000cfc
stnl 0
setj0break
ldc 0x80000d00
runp
ldc 0x80000c00
ldc 0x80000000
ldc 3
out
ldc 99
loop: j loop
controller:
ldc 0x80000e00
ldc 0x80000020
ldc 1
in
sethalterr
seterr
ldc 88
"""
        r=self.run_sequence(False,initial=initial,mode='output_error')
        self.assertIn(['OUTPUT_ERROR','3','3'],r)
        h=next(s for s in r if s[0]=='HALT')
        self.assertEqual(int(h[2],16),0x80000d00)

    def test_outstanding_input_completes_after_error_halt(self):
        initial="""
ajw -16
ldc 0x80000000
ldc 0x80000020
stnl 0
ldc controller+0x80000070
ldc 0x80000cfc
stnl 0
setj0break
ldc 0x80000d00
runp
ldc 0x80000c00
ldc 0x80000010
ldc 3
in
ldc 99
loop: j loop
controller:
ldc 0x80000e00
ldc 0x80000020
ldc 1
in
sethalterr
seterr
ldc 88
"""
        r=self.run_sequence(False,initial=initial,mode='input_error')
        self.assertIn(['INPUT_ERROR','3','3'],r)
        h=next(s for s in r if s[0]=='HALT')
        self.assertEqual(int(h[2],16),0x80000d00)
