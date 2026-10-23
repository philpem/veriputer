"""A high hard-channel wake preserves the completed branch's continuation.

t414b.occ: j/cj update IptrReg (1166-1177); Run saves that register
(560-576, 479-490); the main loop accepts high channel tokens at boundaries
(2176-2182). Real input-lane arrivals exercise RunRequest and ReadyRequest.
"""
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import GeneratedSources, build_model

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tpasm import assemble
from cpu_boot import build_link_image
from tests.test_event_alt import event_software_setup
from golden import Machine, SAVE_BASE, IPTR_INT_SAVE, STATE_S, WAITING_P, READY_REQUEST, RUN_REQUEST
from tests.core_edge_utils import ROOT

BASE = 0x80000070


def program(ready, conditional, alignment):
    wait = '''alt
        ldc 0x80000010
        ldc 1
        enbc
        altwt
        ldc 0x80000010
        ldc 1
        ldc 0
        disc
        altend
    ''' if ready else ''
    for padding in range(4):
        source = '''ajw -16
            ldc high+0x80000070
            ldc 0x80000cfc
            stnl 0
            ldc 0x80000d00
            runp
            ldc 0
        ''' + 'adc 0\n' * padding + 'branch: ' + ('cj' if conditional else 'j') + ''' branch
            ldc 99
            stopp
        high:
        ''' + wait + '''ldc 0x80000800
            ldc 0x80000010
            ldc 1
            in
            ldc 77
            stopp
        '''
        blob, labels = assemble(source)
        if labels['branch'] % 4 == alignment:
            return blob, labels
    raise AssertionError('branch alignment unavailable')


class TestEngineWakePcGolden(unittest.TestCase):
    def test_channel_wake_saves_post_branch_iptr(self):
        # Golden already implements the reference: a serviced token saves
        # the architectural Iptr, not the last decoded sequential address.
        for token in (RUN_REQUEST, READY_REQUEST):
            for conditional in (False, True):
                with self.subTest(token=token, conditional=conditional):
                    source = ('ldc 0\n' if conditional else '') + 'branch: ' + (
                        'cj' if conditional else 'j') + ' branch\nldc 99\n'
                    blob, labels = assemble(source)
                    m = Machine(iptr=BASE, wptr=0x80000e00)
                    m._update_wdesc(0x80000e01)
                    m.mem.load(BASE, blob)
                    if conditional: m.step()
                    m.step()
                    expected = BASE + labels['branch']
                    self.assertEqual(m.Iptr, expected)
                    m.wword(0x80000010, 0x80000d00)
                    m.wword(0x80000cfc, BASE + len(blob))
                    m.wword(0x80000d00 + 4 * STATE_S, WAITING_P)
                    m._handle_channel_request(token, 4)
                    self.assertEqual(m.rword(SAVE_BASE + 4 * IPTR_INT_SAVE), expected)


@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestEngineWakePcRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='t425-engine-wake-pc-')
        cls.addClassCleanup(cls.build.cleanup)
        wd = Path(cls.build.name)
        rtl = wd / 'rtl'; rtl.mkdir()
        for src in all_sources(ROOT):
            shutil.copy2(src, rtl / src.name)
        if os.environ.get('T425_ENGINE_WAKE_CORE'):
            shutil.copy2(os.environ['T425_ENGINE_WAKE_CORE'], rtl / 't425_core.v')
        snapshot = GeneratedSources.capture(wd)
        obj = wd / 'obj'
        cmd = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
               '--top-module', 't425_top', '-GENABLE_OBSERVATION=1', '-GSELF_TICK=0', '--Mdir', str(obj),
               '-o', 'engine_wake_pc', '-CFLAGS', '-std=c++17']
        cmd += [str(p) for p in sorted(rtl.glob('*.v'))]
        cmd += [str(ROOT / 'tb/tb_engine_wake_pc.cpp')]
        cls.exe = str(build_model(cmd, root=ROOT, generated_sources=snapshot, timeout=None))

    def test_real_link_wakes_after_taken_branch(self):
        for ready in (False, True):
            for conditional in (False, True):
                for alignment in range(4):
                    with self.subTest(ready=ready, conditional=conditional, alignment=alignment):
                        blob, labels = program(ready, conditional, alignment)
                        expected = BASE + labels['branch']
                        artifacts = ROOT / 'sim/build/engine-wake-pc'
                        artifacts.mkdir(parents=True, exist_ok=True)
                        image = Path(tempfile.mkdtemp(prefix='case-', dir=artifacts)) / 'image.bin'
                        image.write_bytes(blob)
                        image.with_name(image.name + '.boot').write_bytes(build_link_image(
                            blob, software_setup=event_software_setup(source_data=False)).stream)
                        r = subprocess.run([self.exe, str(image), hex(expected)],
                                           capture_output=True, text=True)
                        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr)
                        rows = [line.split() for line in r.stdout.splitlines()]
                        fired = rows.index(['FIRE'])
                        saves = [int(row[2], 16) for row in rows[fired:]
                                 if row[0] == 'W' and row[1] == '80000030']
                        # ALT selection can then block on its consuming in,
                        # producing a second legitimate RunRequest wake.
                        self.assertTrue(saves)
                        self.assertEqual(saves, [expected] * len(saves))
                        traces = [row for row in rows if row[0] == 'T']
                        high_done = next(i for i, row in enumerate(traces)
                                         if row[4] == '0000004d' and row[7] == '80000d00')
                        self.assertTrue(any(int(row[1], 16) == expected and row[7] != '80000d00'
                                            for row in traces[high_done + 1:]))
                        self.assertFalse(any(row[4] == '00000063' for row in traces))
