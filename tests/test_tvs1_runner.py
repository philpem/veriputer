"""External suite discovery and comparison contracts, using original fixtures."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tvs1', ROOT/'scripts/run_tvs1.py')
tvs1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tvs1)


class Tvs1Runner(unittest.TestCase):
    def fixture(self, root, name, inputs, expected):
        for folder in ('one/ref/T425A','one/tbo','one/inp'):
            (root/folder).mkdir(parents=True,exist_ok=True)
        (root/f'one/tbo/{name}.tbo').write_bytes(bytes([2,0,0]))
        (root/f'one/ref/T425A/{name}.out').write_bytes(bytes(expected))
        inp = '""'
        if inputs is not None:
            (root/'one/inp/values.bin').write_bytes(bytes(inputs))
            inp = r'..\inp\values.bin'
        (root/'one/ref/t425a.cmd').write_text(
            'tboldr.exe ..\\tbo\\'+name+'.tbo '+inp+' .\\T425A\\'+name+'.out '+hex(expected)+'\n')

    def test_manifest_uses_external_paths_and_expanded_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'adc',24,256)
            case=tvs1.inventory(root)[0]
            self.assertEqual(case['input_packets'],2)
            self.assertEqual(case['output_bytes_per_input'],128)
            self.assertEqual(case['program'],root/'one/tbo/adc.tbo')

    def test_postnorm_has_four_input_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'postnormsn',32,32)
            case=tvs1.inventory(root)[0]
            self.assertEqual(case['input_packet_bytes'],16)
            self.assertEqual(case['input_packets'],2)

    def test_special_alt_has_no_packet_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'alt',None,40)
            case=tvs1.inventory(root)[0]
            self.assertIsNone(case['input'])
            self.assertEqual(case['output_bytes'],40)

    def test_reference_truncation_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'add',24,32)
            (root/'one/ref/T425A/add.out').write_bytes(bytes(16))
            with self.assertRaisesRegex(ValueError,'reference size'):
                tvs1.inventory(root)

    def test_samples_preserve_first_last_and_original_indices(self):
        self.assertEqual(tvs1.sample_indices(10,3),[0,4,9])
        self.assertEqual(tvs1.sample_indices(3,0),[0,1,2])
        self.assertEqual(tvs1.sample_indices(0,0),[])

    def test_comparison_rejects_extra_and_missing_bytes(self):
        self.assertIsNone(tvs1.first_difference(b'abc',b'abc'))
        self.assertEqual(tvs1.first_difference(b'abx',b'abc'),2)
        self.assertEqual(tvs1.first_difference(b'ab',b'abc'),2)
        self.assertEqual(tvs1.first_difference(b'abcd',b'abc'),3)

    def test_matrix_keeps_sample_pass_distinct_from_full_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            report={'revision':'fixture','clk_mhz':20,'accurate_instruction_timing':0,'results':[
                {'case':'add','coverage':'sample','input_packets_tested':2,
                 'input_packets_total':10,'output_records_tested':2,'status':'sample_pass'}]}
            tvs1.write_matrix(report,Path(tmp))
            text=(Path(tmp)/'results.md').read_text()
            self.assertIn('sample_pass',text)
            self.assertIn('2/10',text)
            self.assertIn('byte-exact and unmasked',text)

    def test_missing_suite_fails_without_skipping(self):
        result = subprocess.run([sys.executable,str(ROOT/'scripts/run_tvs1.py'),
                                 '--tvs-dir','/nonexistent/tvs-fixture','--list'],
                                capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('TVS1 failed',result.stderr)

    def test_make_requires_explicit_external_directory(self):
        result = subprocess.run(['make','tvs1','TVS_DIR='],cwd=ROOT,
                                capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Set TVS_DIR',result.stderr)


    def test_diagnostic_timeout_preserves_primary_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'add',12,16)
            case=tvs1.inventory(root)[0]
            calls=0
            def execute(cmd, **kwargs):
                nonlocal calls
                calls+=1
                if calls==2:
                    raise subprocess.TimeoutExpired(cmd,1)
                actual=Path(cmd[cmd.index('--output')+1])
                actual.write_bytes(bytes([1])+bytes(15))
                return subprocess.CompletedProcess(cmd,0,
                    '{"input_bytes":12,"program_bytes":3}', '')
            with mock.patch.object(tvs1.subprocess,'run',side_effect=execute):
                result=tvs1.run_case(case,root/'fake-sim',root/'outputs',0,1,20)
            self.assertEqual(result['status'],'fail')
            self.assertIn('diagnostic_error',result)
            self.assertEqual(result['mismatched_output_records'],1)

    def test_missing_output_is_reported_as_missing_not_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,'add',12,16)
            case=tvs1.inventory(root)[0]
            failed=subprocess.CompletedProcess([],5,'{"input_bytes":12,"program_bytes":3}', '')
            with mock.patch.object(tvs1.subprocess,'run',return_value=failed):
                result=tvs1.run_case(case,root/'fake-sim',root/'outputs',0,1,20)
            self.assertEqual(result['status'],'fail')
            self.assertEqual(result['output_records_tested'],0)
            self.assertEqual(result['missing_output_bytes'],16)
            self.assertEqual(result['mismatched_output_records'],0)

    def test_case_reuse_clears_failed_sample_artifacts_before_full_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, 'add', 24, 32)
            case = tvs1.inventory(root)[0]
            outputs = root / 'outputs'
            directory = outputs / 'add'
            directory.mkdir(parents=True)
            note = directory / 'review-notes.txt'
            note.write_text('keep this unrelated file')
            primary_calls = 0

            def execute(cmd, **kwargs):
                nonlocal primary_calls
                actual = Path(cmd[cmd.index('--output') + 1])
                expected_bytes = int(cmd[cmd.index('--expected-bytes') + 1])
                if '--trace-out' in cmd:
                    Path(cmd[cmd.index('--trace-out') + 1]).write_text('{}\n')
                    actual.write_bytes(bytes([1]) + bytes(expected_bytes - 1))
                    return subprocess.CompletedProcess(cmd, 0, 'replay log', '')
                primary_calls += 1
                actual.write_bytes((bytes([1]) + bytes(expected_bytes - 1))
                                   if primary_calls == 1 else bytes(expected_bytes))
                input_bytes = 12 if primary_calls == 1 else 24
                return subprocess.CompletedProcess(cmd, 0,
                    '{"input_bytes":%d,"program_bytes":3}' % input_bytes, '')

            with mock.patch.object(tvs1.subprocess, 'run', side_effect=execute):
                failed = tvs1.run_case(case, root/'fake-sim', outputs, 1, 1, 20)
                self.assertEqual(failed['status'], 'fail')
                self.assertTrue((directory/'sample-input.bin').exists())
                for filename in ('diagnostic.bin', 'diagnostic.jsonl',
                                 'diagnostic.log', 'diagnostic-input.bin'):
                    self.assertTrue((directory/filename).exists(), filename)
                passed = tvs1.run_case(case, root/'fake-sim', outputs, 0, 1, 20)
            self.assertEqual(passed['status'], 'pass')
            self.assertEqual(passed['coverage'], 'full')
            for filename in ('sample-input.bin', 'diagnostic.bin',
                             'diagnostic.jsonl', 'diagnostic.log',
                             'diagnostic-input.bin'):
                self.assertFalse((directory/filename).exists(), filename)
            self.assertEqual((directory/'actual.bin').read_bytes(), bytes(32))
            self.assertNotIn('diagnostic_trace', (directory/'result.json').read_text())
            self.assertNotIn('replay log', (directory/'run.log').read_text())
            self.assertEqual(note.read_text(), 'keep this unrelated file')
            self.assertEqual(case['input'].read_bytes(), bytes(24))
            self.assertEqual(case['reference'].read_bytes(), bytes(32))

    def test_reused_executable_requires_matching_build_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            import json
            root=Path(tmp);exe=root/'fake-sim';exe.write_bytes(b'original fixture')
            stamp={'sources':{'fixture':'1'},'executable_sha256':tvs1.digest(exe),
                   'parameters':{'INCLUDE_T800_OPS':0,'SELF_TICK':0,
                                 'ACCURATE_INSTRUCTION_TIMING':0}}
            (root/'build-manifest.json').write_text(json.dumps(stamp))
            with mock.patch.object(tvs1,'model_sources',return_value={'fixture':'1'}):
                with self.assertRaisesRegex(ValueError,'parameters'):
                    tvs1.verify_executable(exe)


class Tvs1Transport(unittest.TestCase):
    """Original boot programs check transport acceptance without external TVS."""
    @classmethod
    def setUpClass(cls):
        import shutil
        if not shutil.which('verilator'):
            raise unittest.SkipTest('verilator required')
        cls.executable=tvs1.build(ROOT/'obj_dir_tvs1')

    def simulate(self, source, expected):
        sys.path.insert(0,str(ROOT/'tools'))
        from tpasm import assemble
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);blob,_=assemble('ldc 0x80000e00\ngajw\n'+source)
            program=root/'original.tbo';program.write_bytes(bytes([len(blob)])+blob)
            output=root/'actual.bin'
            result=subprocess.run([str(self.executable),'--program',str(program),
                                   '--output',str(output),'--expected-bytes',str(expected),
                                   '--max-cycles','1000000','--idle-cycles','100000'],
                                  capture_output=True,text=True,timeout=30)
            import json
            return result.returncode,json.loads(result.stdout),output.read_bytes()

    def test_expected_output_requires_bounded_quiet_period(self):
        rc,stats,output=self.simulate('ldc 0x80000000\nldc 0x11223344\noutword\nstopp\n',4)
        self.assertEqual(rc,0)
        self.assertEqual(output,bytes.fromhex('44332211'))
        self.assertEqual(stats['drain_cycles'],10000)

    def test_extra_output_fails_instead_of_truncating(self):
        rc,stats,output=self.simulate('ldc 0x80000000\nldc 0x11223344\noutword\n'
                                      'ldc 0x80000000\nldc 0x55667788\noutword\nstopp\n',4)
        self.assertNotEqual(rc,0)
        self.assertEqual(stats['status'],'extra_output')
        self.assertGreater(len(output),4)
