"""Feature selection must agree across RTL, golden runners and replay caches."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from scripts import run_sim, run_tvs1, run_tvs2

ROOT = Path(__file__).resolve().parents[1]


class TestT805Plumbing(unittest.TestCase):
    def test_simulator_cache_and_parameters_distinguish_fpu_gate(self):
        for top in ('t425_top', 'soc2', 'ispy2', 'ispy_net', 'boot_serial'):
            with self.subTest(top=top), mock.patch.object(run_sim.verilator_cache, 'build_model', return_value=ROOT / 'obj/fixture/sim') as compile_run, \
                 mock.patch.object(run_sim, 'publish_executable'), \
                 contextlib.redirect_stdout(io.StringIO()):
                disabled = run_sim.build(top, genvars=['-GINCLUDE_T800_OPS=1'])
                self.assertIn('-GINCLUDE_T805_FPU=0', compile_run.call_args.args[0])
                enabled = run_sim.build(top, genvars=['-GINCLUDE_T800_OPS=1'],
                                        include_t805_fpu=True)
                command = compile_run.call_args.args[0]
                self.assertIn('-GINCLUDE_T800_OPS=1', command)
                self.assertIn('-GINCLUDE_T805_FPU=1', command)
                self.assertNotEqual(enabled, disabled)
                self.assertIn('_t805_fpu', enabled)
        with self.assertRaisesRegex(ValueError, 'requires INCLUDE_T800_OPS'):
            run_sim.build('t425_top', include_t805_fpu=True)

    def test_raw_genvars_cannot_override_canonical_fpu_selection(self):
        with mock.patch.object(run_sim.verilator_cache, 'build_model', return_value=ROOT / 'obj/fixture/sim') as compile_run, \
                 mock.patch.object(run_sim, 'publish_executable'):
            for enabled in (False, True):
                for raw in (0, 1):
                    with self.subTest(enabled=enabled, raw=raw), self.assertRaisesRegex(
                            ValueError, 'use include_t805_fpu'):
                        run_sim.build('t425_top', include_t805_fpu=enabled,
                                      genvars=['-GINCLUDE_T800_OPS=1',
                                               f'-GINCLUDE_T805_FPU={raw}'])
            with self.assertRaisesRegex(ValueError, 'requires INCLUDE_T800_OPS'):
                run_sim.build('t425_top', include_t805_fpu=True,
                              genvars=['-GINCLUDE_T800_OPS=1', '-GINCLUDE_T800_OPS=0'])
            compile_run.assert_not_called()

    def test_network_cli_forwards_both_gates(self):
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--top', 'ispy_net',
                                             '--t800', '--t805-fpu', '--build-only']), \
             mock.patch.object(run_sim, 'build', return_value='/tmp/fake-sim') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            run_sim.main()
        self.assertTrue(build.call_args.kwargs['include_t805_fpu'])
        self.assertIn('-GINCLUDE_T800_OPS=1', build.call_args.kwargs['genvars'])

    def test_all_cli_runners_reject_fpu_without_integer_gate(self):
        runners = {
            'scripts/run_sim.py': [],
            'tools/golden_trace.py': ['--bin', 'unused', '--steps', '1', '--out', 'unused'],
            'tools/golden_boot_trace.py': ['--bin', 'unused', '--steps', '1', '--out', 'unused'],
            'tools/golden_trace2.py': ['--bin0', 'unused', '--bin1', 'unused',
                                       '--out0', 'unused', '--out1', 'unused'],
            'tools/golden_trace_soc2_boot.py': ['--bin0', 'unused', '--bin1', 'unused',
                                               '--out0', 'unused', '--out1', 'unused'],
        }
        for runner, required in runners.items():
            with self.subTest(runner=runner):
                result = subprocess.run([sys.executable, str(ROOT / runner),
                                         '--t805-fpu', *required], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn('--t805-fpu requires --t800', result.stderr)
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--t805-fpu']), \
             contextlib.redirect_stderr(io.StringIO()) as diagnostic:
            with self.assertRaises(SystemExit):
                run_sim.main()
        self.assertIn('--t805-fpu requires --t800', diagnostic.getvalue())

    def test_tvs_replay_rejects_other_or_missing_fpu_gate(self):
        self.assertNotEqual(run_tvs1.build_directory(),
                            run_tvs1.build_directory(include_t805_fpu=True))
        for runner in (run_tvs1, run_tvs2):
            with self.subTest(runner=runner.__name__), tempfile.TemporaryDirectory() as tmp:
                executable = Path(tmp) / 'original-simulator'
                executable.write_bytes(b'independent simulator fixture')
                manifest = executable.parent / 'build-manifest.json'
                with mock.patch.object(runner, 'model_sources', return_value={'fixture': 'hash'}):
                    for enabled in (False, True):
                        parameters = runner.model_parameters(include_t805_fpu=enabled)
                        self.assertEqual(parameters['INCLUDE_T800_OPS'], 1)
                        self.assertEqual(parameters['INCLUDE_T805_FPU'], int(enabled))
                        stamp = {'sources': {'fixture': 'hash'}, 'parameters': parameters,
                                 'executable_sha256': runner.digest(executable)}
                        manifest.write_text(json.dumps(stamp))
                        runner.verify_executable(executable, include_t805_fpu=enabled)
                        with self.assertRaises(ValueError):
                            runner.verify_executable(executable, include_t805_fpu=not enabled)
                        del parameters['INCLUDE_T805_FPU']
                        manifest.write_text(json.dumps(stamp))
                        with self.assertRaises(ValueError):
                            runner.verify_executable(executable, include_t805_fpu=enabled)


if __name__ == '__main__':
    unittest.main()
