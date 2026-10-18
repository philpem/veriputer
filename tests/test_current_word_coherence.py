"""Current decoded-word coherence under the project's instruction trace contract.

Reference: t414b.occ BuildNextInstruction, 1097-1117 (RIndexByte per byte).
ACWG 11.1 (printed p91) documents silicon prefetch but does not define its
self-modifying-code interlock. These tests establish project-model parity,
not an independently measured silicon timing or self-modification guarantee.
"""
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import GeneratedSources, build_model

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from tpasm import assemble
from tests.core_edge_utils import ROOT

BASE=0x80000070


def word_source(store_position=1,prefixed=False,nonalias=False,store='stl'):
    instruction=('pfix 0\n' if prefixed else '')+store+' 0\n'
    body='adc 0\n'*store_position+instruction+'next: ldc 1\nstopp\n'
    # Begin with the original word and alter the following opcode. Also
    # overwrite the executing store itself, without re-executing that byte.
    prefix_count=int(prefixed)
    next_byte=store_position+prefix_count+1
    if next_byte>=4:raise ValueError('next opcode must remain in current word')
    initial=assemble(body)[0][:4].ljust(4,b'\0')
    modified=bytearray(initial)
    modified[store_position+prefix_count]=0x40
    if prefixed:modified[store_position]=0x23
    modified[next_byte]=0x42
    replacement=int.from_bytes(modified,'little')
    address='target+0x80000170' if nonalias else 'target+0x80000070'
    setup='ldc '+address+'\ngajw\n'
    if store=='stnl':
        setup+=f'ldc {replacement}\nldc '+address+'\n'
    else:setup+=f'ldc {replacement}\n'
    for padding in range(8):
        source=setup+'j target\n'+'.byte '+','.join(['0']*padding or ['0'])+'\ntarget: '+body
        blob,labels=assemble(source)
        if labels['target']%4==0:return source,labels,replacement
    raise AssertionError('could not align target word')


def byte_source(change_prefix=False):
    body='adc 0\nsb\nnext: '+('pfix 1\nldc 2\n' if change_prefix else 'ldc 1\n')+'stopp\n'
    new_byte=0x20 if change_prefix else 0x42
    for padding in range(8):
        source=f'ldc {new_byte}\nldc target+0x80000073\nj target\n'
        source+='.byte '+','.join(['0']*padding or ['0'])+'\ntarget: '+body
        _,labels=assemble(source)
        if labels['target']%4==0:return source,labels,new_byte
    raise AssertionError('could not align target word')


@unittest.skipUnless(shutil.which('verilator'),'verilator required')
class TestCurrentWordCoherence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build=tempfile.TemporaryDirectory(prefix='t425-current-word-')
        cls.addClassCleanup(cls.build.cleanup)
        wd=Path(cls.build.name)
        # Freeze the core and all dependency sources for both builds. The slow
        # fixture connects an always-busy engine observation to the core only,
        # selecting its existing routed-store path without changing that core.
        rtl=wd/'rtl';rtl.mkdir()
        for src in all_sources(ROOT):shutil.copy2(src,rtl/src.name)
        selected=os.environ.get('T425_CURRENT_CORE')
        if selected:shutil.copy2(selected,rtl/'t425_core.v')
        # Materialise both wrappers before taking one immutable source snapshot.
        for routed in (False,True):
            variant=wd/('slow.v' if routed else 'fast.v')
            top=(rtl/'t425_top.v').read_text()
            if routed:
                original='.eng_busy_i     (eng_busy)'
                if original not in top:raise AssertionError('engine connection changed')
                top=top.replace(original,".eng_busy_i     (1'b1)")
            variant.write_text(top)
        snapshot=GeneratedSources.capture(wd)
        cls.exes={}
        for routed in (False,True):
            variant=wd/('slow.v' if routed else 'fast.v')
            obj=wd/('slow' if routed else 'fast')
            sources=[str(p) for p in sorted(rtl.glob('*.v')) if p.name!='t425_top.v']
            cmd=['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc','--exe','--build','-j','2','-Wno-fatal',
                 '--top-module','t425_top','--Mdir',str(obj),'-o','current_word',
                 '-CFLAGS','-std=c++17',*sources,str(variant),str(ROOT/'tb/tb_t425.cpp')]
            cls.exes[routed]=str(build_model(
                cmd,root=ROOT,generated_sources=snapshot,timeout=None))

    def run_source(self,source,routed=False):
        blob,labels=assemble(source)
        with tempfile.TemporaryDirectory(prefix='current-word-run-') as d:
            image=Path(d)/'image.bin';trace=Path(d)/'trace.jsonl';image.write_bytes(blob)
            # Stop at the consuming ldc, before a forced busy observation
            # could keep idle pumping. Prefix bytes are not commit records.
            wanted=BASE+labels['next']
            header=source.split('j target',1)[0]
            body=source.split('target:',1)[1].split('next:',1)[0]
            budget=len(header.strip().splitlines())+2
            budget+=sum(bool(x.strip()) and not x.strip().startswith('pfix ')
                        for x in body.splitlines())
            cmd=[self.exes[routed],'--mem-load',str(image),'--mem-base',hex(BASE),
                 '--max-instructions',str(budget),'--max-cycles','5000','--trace-out',str(trace)]
            r=subprocess.run(cmd,capture_output=True,text=True,
                             env={**os.environ,'TB_TIMING':'1'})
            self.last_cycles=int(re.search(r'COMMITS \d+ cycles (\d+)',r.stderr).group(1))
            self.assertIn(r.returncode,(0,3),r.stdout+r.stderr)
            records=[json.loads(x) for x in trace.read_text().splitlines()]
            next_rec=next((x for x in records if x['pc']==wanted),None)
            self.assertIsNotNone(next_rec,r.stdout+r.stderr)
            return records,next_rec

    def test_literal_current_word_reproducer(self):
        source,_,replacement=word_source()
        source=source.replace(str(replacement),'0x2142d080')
        for routed in (False,True):
            with self.subTest(routed=routed):
                _,nxt=self.run_source(source,routed)
                self.assertEqual(nxt['A'],2)

    def test_word_stores_reload_remaining_bytes(self):
        for routed in (False,True):
            for store in ('stl','stnl'):
                for position,prefixed in ((0,False),(1,False),(2,False),(0,True),(1,True)):
                    with self.subTest(routed=routed,store=store,position=position,prefixed=prefixed):
                        source,labels,_=word_source(position,prefixed,store=store)
                        records,nxt=self.run_source(source,routed)
                        self.assertEqual(nxt['A'],2)
                        commits=[x for x in records if x['fn']==(13 if store=='stl' else 14)]
                        self.assertEqual(len(commits),1)
                        self.assertEqual(commits[0]['op'],0)
                        self.assertEqual(commits[0]['pc'],BASE+labels['target']+position)

    def test_byte_store_and_changed_prefix(self):
        for routed in (False,True):
            for prefix in (False,True):
                with self.subTest(routed=routed,prefix=prefix):
                    source,_,_=byte_source(prefix)
                    records,nxt=self.run_source(source,routed)
                    self.assertEqual(nxt['A'],2)
                    self.assertEqual(sum(x['fn']==15 and x['op']==0x3b for x in records),1)

    def test_nonalias_stores_leave_current_word_unchanged(self):
        for routed in (False,True):
            for store in ('stl','stnl'):
                for position,prefixed in ((0,False),(1,False),(2,False),(0,True),(1,True)):
                    source,_,_=word_source(position,prefixed,True,store)
                    _,nxt=self.run_source(source,routed)
                    self.assertEqual(nxt['A'],1)
                    if os.environ.get('T425_CURRENT_CYCLES'):
                        print('NONALIAS',routed,store,position,prefixed,self.last_cycles)
