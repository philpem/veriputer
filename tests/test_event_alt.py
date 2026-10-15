"""T425 section 6: ALT readiness does not acknowledge an event input."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest
from golden import (Machine, EVENT_WORD, NOT_PROCESS_P, STATE_S, READY_P,
                    WAITING_P, NONE_SELECTED, GOTO_SNP_BIT)
from tpasm import assemble
ROOT = Path(__file__).resolve().parents[1]


def build_harness(name, genvars=(), tag=''):
    obj = ROOT / 'obj' / (name + tag + '_focused')
    wrapper = ROOT / 'tb' / (name + '_dut.v')
    top = name + '_dut' if wrapper.exists() else 't425_top'
    inputs = list(all_sources(ROOT, headers=True)) + [ROOT / 'tb' / ('tb_' + name + '.cpp')]
    if wrapper.exists(): inputs.append(wrapper)
    if (obj / name).exists() and (obj / name).stat().st_mtime >= max(p.stat().st_mtime for p in inputs):
        return str(obj / name)
    obj.parent.mkdir(parents=True, exist_ok=True)
    cmd = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
           '--top-module', top, '--Mdir', str(obj), '-o', name,
           '-CFLAGS', '-std=c++17']
    cmd += list(genvars)
    cmd += [str(p) for p in sorted(all_sources(ROOT))]
    if wrapper.exists(): cmd.append(str(wrapper))
    cmd += [str(ROOT / 'tb' / ('tb_' + name + '.cpp'))]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stdout + r.stderr)
    return str(obj / name)


def run_harness(exe, source, *args):
    blob, _ = assemble(source)
    with tempfile.TemporaryDirectory() as d:
        image = Path(d) / 'image.bin'; image.write_bytes(blob)
        r = subprocess.run([exe, str(image), *map(str, args)], capture_output=True, text=True)
        if r.returncode: raise AssertionError(r.stdout[-3000:] + r.stderr)
        return [line.split() for line in r.stdout.splitlines()]


class TestEventAltGolden(unittest.TestCase):
    def machine(self, pri):
        m=Machine(); m._update_wdesc(0x80000e00|pri)
        m.wword(EVENT_WORD,NOT_PROCESS_P); m._op_alt()
        return m

    def enable(self,m):
        m.A=1;m.B=EVENT_WORD;m._op_enbc()

    def test_ready_before_and_during_enable_both_priorities(self):
        for pri in (0,1):
            for before in (False,True):
                with self.subTest(pri=pri,before=before):
                    m=self.machine(pri);m.event_req=before;self.enable(m)
                    m.event_req=True
                    if not before:self.assertTrue(m._event_consume(pri))
                    self.assertEqual(m.rword(m.Wptr+4*STATE_S),READY_P)
                    self.assertFalse(m.event_waiting);self.assertFalse(m.event_ack)
                    self.assertFalse(m._event_consume(pri))
                    m._op_altwt();m.A=9;m.B=1;m.C=EVENT_WORD;m._op_disc()
                    self.assertEqual(m.A,1);self.assertEqual(m.rword(m.Wptr),9)
                    self.assertFalse(m.event_ack)
                    m.B=EVENT_WORD;m._op_in();self.assertTrue(m._event_consume(pri))
                    self.assertTrue(m.event_ack);self.assertFalse(m.event_waiting)
                    m.B=EVENT_WORD;m._op_in();self.assertFalse(m._event_consume(pri))
                    m.event_req=False;m._service_event_level();m.event_req=True
                    self.assertTrue(m._event_consume(pri))

    def test_parked_and_competing_guard(self):
        for pri in (0,1):
            m=self.machine(pri);self.enable(m);m._op_altwt()
            self.assertEqual(m.rword(m.Wptr+4*STATE_S),WAITING_P)
            m.event_req=True;self.assertTrue(m._event_consume(pri))
            self.assertEqual(m.rword(m.Wptr+4*STATE_S),READY_P)
            self.assertFalse(m.event_ack);self.assertFalse(m.event_waiting)
            m.A=7;m.B=1;m._op_diss();m.A=9;m.B=1;m.C=EVENT_WORD;m._op_disc()
            self.assertEqual(m.A,0);self.assertEqual(m.rword(m.Wptr),7)
            self.assertFalse(m.event_enabled);self.assertFalse(m.event_ack)


@unittest.skipUnless(shutil.which('verilator'),'verilator not installed')
class TestEventAltRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.exe=build_harness('event_move')

    def test_dynamic_alt(self):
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
        cases=[(source,0),(source,6)]
        high_prefix='ajw -16\nldc high - here\nldpi\nhere: ldc 0x80000cfc\nstnl 0\nldc 0x80000d00\nrunp\nlow: j low\nhigh:\n'
        cases += [(high_prefix+source,0),(high_prefix+source,13)]
        for source,trigger in cases:
            with self.subTest(trigger=trigger):
                recs=run_harness(self.exe,source,trigger)
                traces=[r for r in recs if r[0]=='T']
                disc=[r for r in traces if int(r[3],16)==0x2f and r[2]=='f']
                self.assertTrue(disc);self.assertEqual(int(disc[0][4],16),1)
                pins=[r for r in recs if r[0]=='P']
                self.assertTrue(any(r[5]=='1' for r in pins))
                # All enbc/altwt/disc activity is before the consuming input.
                first_ack=next(i for i,r in enumerate(recs) if r[0]=='P' and r[5]=='1')
                self.assertTrue(any(r[0]=='T' and r[3]=='7' for r in recs[:first_ack]))
                first_wait=next(i for i,r in enumerate(recs) if r[0]=='P' and r[4]=='1')
                self.assertTrue(any(r[0]=='T' and r[3]=='2f' for r in recs[:first_wait]))

    def test_held_request_and_rearm(self):
        source="ajw -16\n" + ("ldc 0x80000800\nldc 0x80000020\nldc 1\nin\n"*2) + "loop: j loop\n"
        r=run_harness(self.exe,source,0,-1,-1,-1,0,2000,2100)
        pins=[x for x in r if x[0]=='P']
        held=[x for x in pins if 1200<=int(x[1])<2000]
        self.assertTrue(held);self.assertTrue(all(x[4]=='1' for x in held))
        self.assertTrue(any(x[4]=='1' and x[5]=='0' for x in pins if 2000<=int(x[1])<2100))
        self.assertTrue(any(x[4]=='0' and x[5]=='1' for x in pins if int(x[1])>2100))

    def test_competing_skip_leaves_event_unconsumed(self):
        source='''
            ajw -16
            alt
            ldc 0x80000020
            ldc 1
            enbc
            ldc 1
            enbs
            altwt
            ldc 1
            ldc 23
            diss
            ldc 0x80000020
            ldc 1
            ldc 9
            disc
        loop: j loop
        '''
        r=run_harness(self.exe,source,0)
        disc=next(x for x in r if x[0]=='T' and x[2:4]==['f','2f'])
        self.assertEqual(disc[4],'00000000')
        self.assertTrue(all(x[4:6]==['0','0'] for x in r if x[0]=='P'))
