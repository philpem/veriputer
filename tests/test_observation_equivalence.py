"""Compare explicit observation opt-in with the implicit production default.

Programs finish through literal parallel-link transcripts. Trace/retirement
signals never schedule inputs or control the test's completion boundary.
"""
import json
import hashlib
import contextlib
import io
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.observation_programs import CANDIDATE_CASES
from scripts.rtl_sources import sources_for
from scripts.verilator_cache import build_model

ROOT=Path(__file__).resolve().parents[1]
PROFILES={
    'integer-external':dict(SELF_TICK=0,SYNC_TICK=0,ACCURATE_INSTRUCTION_TIMING=0,
                            INCLUDE_T800_OPS=0,INCLUDE_T805_FPU=0,READ_LATENCY=1),
    'integer-virtual-accurate':dict(SELF_TICK=1,SYNC_TICK=0,ACCURATE_INSTRUCTION_TIMING=1,
                                    INCLUDE_T800_OPS=0,INCLUDE_T805_FPU=0,READ_LATENCY=5),
    'fp-external-sync':dict(SELF_TICK=0,SYNC_TICK=1,ACCURATE_INSTRUCTION_TIMING=0,
                            INCLUDE_T800_OPS=1,INCLUDE_T805_FPU=1,READ_LATENCY=2),
}
MATRIX={
    'integer-external':(0,1,2,6),
    'integer-virtual-accurate':(0,1,7),
    'fp-external-sync':(3,4,5,8),
}


class ObservationBuildSelection(unittest.TestCase):
    def test_trace_runners_opt_in_and_preserve_an_explicit_disabled_request(self):
        from scripts import run_sim
        for top in ('t425_top', 'boot', 'ispy', 'timer'):
            for requested in (None, 0, 1):
                with self.subTest(top=top, requested=requested), \
                        mock.patch.object(run_sim.verilator_cache, 'build_model',
                                          return_value=ROOT / 'obj/fixture/sim') as compile_run, \
                        mock.patch.object(run_sim, 'publish_executable'), \
                        contextlib.redirect_stdout(io.StringIO()):
                    genvars = [] if requested is None else [f'-GENABLE_OBSERVATION={requested}']
                    run_sim.build(top, genvars=genvars)
                    command = compile_run.call_args.args[0]
                    self.assertEqual([flag for flag in command
                                      if flag.startswith('-GENABLE_OBSERVATION=')],
                                     [f'-GENABLE_OBSERVATION={1 if requested is None else requested}'])


@unittest.skipUnless(shutil.which('verilator'),'Verilator required')
class PublicObservationEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wrapper=ROOT/'tb/observation_pair.v'
        driver=ROOT/'tb/tb_observation_pair.cpp'
        if not wrapper.is_file() or not driver.is_file():
            raise RuntimeError('missing observation-pair wrapper or driver')
        cls.executables={}
        cls.recipes={}
        for name,parameters in PROFILES.items():
            command=['verilator','--cc','--exe','--build','-j','2','-Wno-fatal',
                     '-I'+str(ROOT/'rtl/t425'),'--top-module','observation_pair',
                     *[f'-G{key}={value}' for key,value in parameters.items()],
                     '--Mdir',str(ROOT/'obj/observation-pair'/name),'-o','observation_pair',
                     '-CFLAGS','-O2 -std=c++17',*map(str,sources_for('t425_top')),
                     str(ROOT/'tb/sim_rom.v'),str(wrapper),str(driver)]
            cls.recipes[name]=command
            cls.executables[name]=build_model(command,root=ROOT,timeout=None)

    def run_case(self,case,profile):
        executable=Path(self.executables[profile])
        base=Path(os.environ.get('PR9_ARTIFACT_DIR','sim/build/cpu-boot-traces/pr9-equivalence'))
        base.mkdir(parents=True,exist_ok=True)
        directory=Path(tempfile.mkdtemp(prefix=case.name+'-',dir=base)).resolve()
        for name,data in [('rom.bin',case.image),('cold.btl',case.cold),
                          ('warm.btl',case.warm),('expected.bin',case.expected)]:
            (directory/name).write_bytes(data)
        (directory/'program_builder.py').write_bytes(Path(__file__).with_name('observation_programs.py').read_bytes())
        for name,source in case.assembly:
            (directory/(name+'.asm')).write_text(source)
        manifest=executable.parent/'manifest.json'
        identity={'path':str(executable),'sha256':hashlib.sha256(executable.read_bytes()).hexdigest(),
                  'recipe':self.recipes[profile],
                  'cache_manifest':str(manifest) if manifest.is_file() else None}
        if manifest.is_file():
            identity['cache_manifest_sha256']=hashlib.sha256(manifest.read_bytes()).hexdigest()
            (directory/'build-manifest.json').write_bytes(manifest.read_bytes())
        (directory/'case.json').write_text(json.dumps({'name':case.name,'rom':case.rom,
            'policy':case.policy,'expected_hex':case.expected.hex(),'profile':profile,
            'parameters':PROFILES[profile],'build_identity':identity,
            'assembly_files':[name+'.asm' for name,_ in case.assembly]})+'\n')
        command=[str(executable),'rom' if case.rom else 'link',
                 *[str(directory/name) for name in ('rom.bin','cold.btl','warm.btl','expected.bin')],
                 str(directory/'public.jsonl'),case.policy]
        (directory/'command.json').write_text(json.dumps(command)+'\n')
        process=subprocess.run(command,capture_output=True,text=True,timeout=30)
        (directory/'stdout.txt').write_text(process.stdout)
        (directory/'stderr.txt').write_text(process.stderr)
        self.assertEqual(process.returncode,0,f'{directory}: {process.stdout}{process.stderr}')
        self.assertIn('PASS literal transcript',process.stdout)
        expected_activity = 0x0f if PROFILES[profile]['INCLUDE_T805_FPU'] else 0x03
        self.assertIn(f'observation_activity={expected_activity:02x}', process.stdout)
        rows=[json.loads(line) for line in (directory/'public.jsonl').read_text().splitlines()]
        self.assertTrue(rows)
        self.assertEqual(bytes(row['byte'] for row in rows if row['out']),case.expected)
        self.assertEqual([row['cycle'] for row in rows],list(range(len(rows))))
        if case.policy=='event':
            self.assertTrue(any(row['event_waiting'] for row in rows))
            self.assertTrue(any(row['event_ack'] for row in rows))
            self.assertFalse(rows[-1]['event_ack'])
        if case.policy in ('reset','analyse'):
            self.assertTrue(any(row['reset'] for row in rows))

    def run_indices(self,indices):
        for profile,selected in MATRIX.items():
            for index in indices:
                if index in selected:
                    with self.subTest(profile=profile,case=CANDIDATE_CASES[index].name):
                        self.run_case(CANDIDATE_CASES[index],profile)

    def test_move_timer_rom_and_parallel_link(self):
        self.run_indices((0,1))

    def test_raw_link_reset_retention(self):
        self.run_indices((2,))

    def test_start_fp_cancellation_rom_and_parallel_link(self):
        self.run_indices((3,4))

    def test_event_fp_bank_restoration(self):
        self.run_indices((5,8))

    def test_analyse_raw_link_and_rom_snapshot(self):
        self.run_indices((6,7))
