"""Arithmetic selector propagation and executable provenance without RTL builds."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sim = load('arithmetic_sim', 'scripts/run_sim.py')
tvs = load('arithmetic_tvs', 'scripts/run_tvs1.py')


class ArithmeticCli(unittest.TestCase):
    def test_sim_propagates_selector_for_each_processor_harness(self):
        for top in ('t425_top', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            paths = []
            for algorithm, value in (('serial', 0), ('booth', 1)):
                with self.subTest(top=top, algorithm=algorithm), \
                     mock.patch.object(sim.subprocess, 'run') as compile_call, \
                     contextlib.redirect_stdout(io.StringIO()):
                    paths.append(sim.build(top, mul_algorithm=algorithm))
                    self.assertIn(f'-GMUL_ALGORITHM={value}',
                                  compile_call.call_args.args[0])
            self.assertNotIn('_booth', paths[0])
            self.assertIn('_booth', paths[1])
            self.assertNotEqual(paths[0], paths[1])

    def test_sim_cli_selects_booth(self):
        argv = ['run_sim.py', '--top', 'ispy_net', '--build-only',
                '--mul-algorithm', 'booth']
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['mul_algorithm'], 'booth')

    def test_invalid_selectors_fail_before_compilation(self):
        with mock.patch.object(sim.subprocess, 'run') as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', mul_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('tb_stub', mul_algorithm='booth')
            compile_call.assert_not_called()
        for module, argv in ((sim, ['run_sim.py', '--mul-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--mul-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), \
                 contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(ValueError):
            tvs.model_parameters(mul_algorithm='unknown')

    def test_tvs_build_cache_and_provenance_distinguish_algorithms(self):
        self.assertEqual(tvs.build_directory(), ROOT / 'obj_dir_tvs1')
        self.assertEqual(tvs.build_directory(1, 'booth'),
                         ROOT / 'obj_dir_tvs1_booth_accurate')
        with tempfile.TemporaryDirectory() as tmp:
            for algorithm, value in (('serial', 0), ('booth', 1)):
                directory = Path(tmp) / algorithm

                def compile_fixture(command, **kwargs):
                    (directory / 'tvs1_sim').write_bytes(b'independent simulator fixture')

                with mock.patch.object(tvs, 'model_sources', return_value={}), \
                     mock.patch.object(tvs.subprocess, 'run', side_effect=compile_fixture) as compile_call, \
                     mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                    exe = tvs.build(directory, mul_algorithm=algorithm)
                    self.assertIn(f'-GMUL_ALGORITHM={value}', compile_call.call_args.args[0])
                    stamp = tvs.verify_executable(exe, mul_algorithm=algorithm)
                    self.assertEqual(stamp['parameters']['MUL_ALGORITHM'], value)
                    with self.assertRaisesRegex(ValueError, 'parameters'):
                        tvs.verify_executable(exe, mul_algorithm=('booth' if value == 0 else 'serial'))

    def test_tvs_cli_records_and_verifies_selected_algorithm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--executable', str(exe), '--mul-algorithm', 'booth']
            with mock.patch.object(tvs, 'inventory', return_value=[{'name': 'fixture'}]), \
                 mock.patch.object(tvs, 'run_case', return_value={
                     'case': 'fixture', 'coverage': 'full', 'status': 'pass',
                     'input_packets_tested': 1, 'input_packets_total': 1, 'seconds': 0}), \
                 mock.patch.object(tvs, 'verify_executable', return_value={}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            verify.assert_called_once_with(exe.resolve(), 0, 'booth')
            report = json.loads((root / 'out/results.json').read_text())
            self.assertEqual(report['mul_algorithm'], 'booth')
            self.assertIn('MUL_ALGORITHM=1', (root / 'out/results.md').read_text())
