"""Independent profile, topology and build-provenance acceptance contracts."""
import importlib.util
import json
import copy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
PROPOSAL = REPO/'scripts'

def load(name):
    spec=importlib.util.spec_from_file_location(name, PROPOSAL/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT=REPO
    return module

sim=load('run_sim')
release=load('run_release_qualification')
tvs=load('run_tvs1')

class ReleaseContracts(unittest.TestCase):
    def test_public_simulator_build_caps_compilation_at_two_jobs(self):
        with mock.patch.object(sim.verilator_cache,'build_model',return_value=REPO/'obj/fixture/sim') as run, mock.patch.object(sim,'publish_executable'), mock.patch('builtins.print'):
            sim.build('t425_top')
        command=run.call_args.args[0]
        self.assertEqual(command[command.index('-j')+1],'2')

    def test_rerun_rejects_previous_qualification_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'results';(output/'stock').mkdir(parents=True)
            with mock.patch.object(release.sys,'argv',['qualification','--tvs-dir',tmp,'--output-dir',str(output)]), mock.patch.object(release.sys,'stderr'):
                with self.assertRaises(SystemExit) as failure:
                    release.main()
            self.assertEqual(failure.exception.code,2)

    def silicon_report_fixture(self):
        expected={f'case{i}':dict(input_packets=3179307 if i==0 else 1,
                  program_sha256='boot',input_sha256='inputs',reference_sha256='silicon')
                  for i in range(54)}
        sources={'rtl/t425/core.v':'rtl','tb/tb_tvs1.cpp':'bench',
                 'scripts/run_tvs1.py':'runner','scripts/tvs1_schemas.py':'schemas',
                 'tools/device_ids.py':'device ids'}
        params=tvs.model_parameters(1,**release.PROFILES['fast'])
        report=dict(revision='frozen',clk_mhz=20,manifest_sha256='manifest',
                    source_sha256=sources.copy(),
                    build_manifest=dict(parameters=params,sources={k:v for k,v in sources.items()
                                                                  if k not in ('scripts/run_tvs1.py',
                                                                               'scripts/tvs1_schemas.py')}),
                    results=[dict(case=name,status='pass',coverage='full',input_packets_tested=case['input_packets'],
                                  input_packets_total=case['input_packets'],**{k:v for k,v in case.items() if k!='input_packets'})
                             for name,case in expected.items()])
        return report,expected,params,sources

    def test_acceptance_rejects_case_duplicates_even_when_packet_total_matches(self):
        report,expected,params,sources=self.silicon_report_fixture()
        self.assertTrue(release.validate_tvs_report(report,expected,params,'frozen',sources,'manifest'))
        report['results'][2]=copy.deepcopy(report['results'][1])
        self.assertFalse(release.validate_tvs_report(report,expected,params,'frozen',sources,'manifest'))

    def test_acceptance_rejects_configuration_or_evidence_drift(self):
        report,expected,params,sources=self.silicon_report_fixture()
        modifications=[lambda value:value['build_manifest']['parameters'].update(CRC_ALGORITHM=0),
                       lambda value:value.update(manifest_sha256='different'),
                       lambda value:value['source_sha256'].update({'rtl/t425/core.v':'changed'}),
                       lambda value:value['results'][0].update(reference_sha256='different'),
                       lambda value:value['source_sha256'].pop('scripts/run_tvs1.py'),
                       lambda value:value['source_sha256'].pop('scripts/tvs1_schemas.py'),
                       lambda value:value['source_sha256'].pop('tools/device_ids.py'),
                       lambda value:value['build_manifest']['sources'].pop('tools/device_ids.py')]
        for change in modifications:
            altered=copy.deepcopy(report);change(altered)
            self.assertFalse(release.validate_tvs_report(altered,expected,params,'frozen',sources,'manifest'))

    def test_tvs_build_passes_every_frozen_parameter_explicitly(self):
        for profile in release.PROFILES:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as tmp:
                directory=Path(tmp)
                def compile_model(command, **kwargs):
                    (directory/'tvs1_sim').write_bytes(b'original executable fixture')
                with mock.patch.object(tvs.subprocess,'run',side_effect=compile_model) as compile_call, \
                     mock.patch.object(tvs.subprocess,'check_output',return_value='fixture Verilator'), \
                     mock.patch.object(tvs,'model_sources',return_value={'fixture':'source'}):
                    tvs.build(directory,1,**release.PROFILES[profile])
                command=compile_call.call_args.args[0]
                for name,value in tvs.model_parameters(1,**release.PROFILES[profile]).items():
                    self.assertIn(f'-G{name}={value}',command)

    def test_frozen_profiles_select_expected_hardware(self):
        self.assertEqual(tvs.model_parameters(1,**release.PROFILES['stock'])['CRC_ALGORITHM'],0)
        fast=tvs.model_parameters(1,**release.PROFILES['fast'])
        self.assertEqual({key:fast[key] for key in ('MUL_ALGORITHM','DIV_ALGORITHM','CRC_ALGORITHM','MOVE2D_ALGORITHM')},
                         dict(MUL_ALGORITHM=2,DIV_ALGORITHM=2,CRC_ALGORITHM=1,MOVE2D_ALGORITHM=1))
        self.assertEqual(fast['INT_RAM_WORDS'],1024)
        self.assertEqual(fast['SELF_TICK'],0)

    def test_crc_reuse_rejects_different_algorithm(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'sim';exe.write_bytes(b'fixture')
            stamp=dict(sources={'fixture':'digest'}, executable_sha256=tvs.digest(exe),
                       parameters=tvs.model_parameters(crc_algorithm='serial'))
            (exe.parent/'build-manifest.json').write_text(json.dumps(stamp))
            with mock.patch.object(tvs,'model_sources',return_value={'fixture':'digest'}):
                self.assertEqual(tvs.verify_executable(exe)['parameters']['CRC_ALGORITHM'],0)
                with self.assertRaisesRegex(ValueError,'parameters'):
                    tvs.verify_executable(exe,crc_algorithm='parallel')
        self.assertNotEqual(tvs.build_directory(),tvs.build_directory(crc_algorithm='parallel'))

    def test_final_map_ignores_probe_snapshots_and_retains_exact_links(self):
        text='# 0 T425a- 0 20 1 [HOST ... ... ...]\n 0 T425a- 0 20 1 [HOST 1:1 ... ...]\n 1 T425a- 1 20 1 [... 0:1 ... ...]\n'
        rows=release.parse_final_map(text)
        self.assertEqual({k:v['links'] for k,v in rows.items()},release.EXPECTED['line'])
        self.assertEqual(set(release.EXPECTED),{'single','line','ring','ring3','all'})

if __name__=='__main__':unittest.main()
