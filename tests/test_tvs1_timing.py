"""TVS build and replay provenance must distinguish both instruction timing modes."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tvs_timing', ROOT / 'scripts/run_tvs1.py')
tvs1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tvs1)


class TvsTimingProvenance(unittest.TestCase):
    def stamp(self, root, mode):
        executable = root / 'fake-sim'
        executable.write_bytes(b'independent original simulator fixture')
        parameters = tvs1.model_parameters(accurate_instruction_timing=mode)
        stamp = {'sources': {'fixture': 'original'},
                 'parameters': parameters,
                 'executable_sha256': tvs1.digest(executable)}
        (root / 'build-manifest.json').write_text(json.dumps(stamp))
        return executable

    def test_replay_rejects_the_other_mode_in_both_directions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(tvs1, 'model_sources',
                                   return_value={'fixture': 'original'}):
                for built_mode in (0, 1):
                    executable = self.stamp(root, built_mode)
                    with self.subTest(built=built_mode):
                        stamp = tvs1.verify_executable(executable, built_mode)
                        self.assertEqual(stamp['parameters']['ACCURATE_INSTRUCTION_TIMING'],
                                         built_mode)
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(executable, 1 - built_mode)
                executable = self.stamp(root, 0)
                self.assertEqual(tvs1.verify_executable(executable)['parameters'],
                                 {'DEVICE_ID': 0, 'ENABLE_OBSERVATION': 1, 'INCLUDE_T800_OPS': 1, 'INCLUDE_T805_FPU': 0, 'INCLUDE_TEST_OPS': 1, 'INT_RAM_WORDS': 1024, 'SYNC_TICK': 0, 'CRC_ALGORITHM': 0, 'SELF_TICK': 0, 'MUL_ALGORITHM': 0, 'DIV_ALGORITHM': 0, 'SHIFT_ALGORITHM': 0, 'NORM_ALGORITHM': 0, 'BITCNT_ALGORITHM': 0, 'MOVE2D_ALGORITHM': 0,
                                  'ACCURATE_INSTRUCTION_TIMING': 0})

    def test_four_bit_replay_distinguishes_all_dividers_and_timing_modes(self):
        algorithms = ('serial', 'two-bit', 'four-bit')
        caches = set()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(tvs1, 'model_sources',
                                   return_value={'fixture': 'original'}):
                for mode in (0, 1):
                    for selector, algorithm in enumerate(algorithms):
                        cache = tvs1.build_directory(mode, div_algorithm=algorithm)
                        self.assertNotIn(cache, caches)
                        caches.add(cache)
                        executable = self.stamp(root, mode)
                        path = root / 'build-manifest.json'
                        stamp = json.loads(path.read_text())
                        stamp['parameters']['DIV_ALGORITHM'] = selector
                        path.write_text(json.dumps(stamp))
                        self.assertEqual(tvs1.verify_executable(
                            executable, mode, div_algorithm=algorithm)['parameters'],
                            stamp['parameters'])
                        for other in algorithms:
                            if other != algorithm:
                                with self.assertRaisesRegex(ValueError, 'parameters'):
                                    tvs1.verify_executable(executable, mode, div_algorithm=other)
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(executable, 1 - mode, div_algorithm=algorithm)

    def test_missing_mode_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = self.stamp(root, 0)
            stamp_path = root / 'build-manifest.json'
            stamp = json.loads(stamp_path.read_text())
            del stamp['parameters']['ACCURATE_INSTRUCTION_TIMING']
            stamp_path.write_text(json.dumps(stamp))
            with mock.patch.object(tvs1, 'model_sources',
                                   return_value={'fixture': 'original'}):
                with self.assertRaisesRegex(ValueError, 'parameters'):
                    tvs1.verify_executable(executable)

    def test_build_uses_the_requested_parameter_and_separate_default_caches(self):
        self.assertEqual(tvs1.build_directory(), ROOT / 'obj' / 'tvs1')
        self.assertEqual(tvs1.build_directory(1), ROOT / 'obj' / 'tvs1_accurate')
        with tempfile.TemporaryDirectory() as tmp:
            for mode in (0, 1):
                directory = Path(tmp) / str(mode)

                def fake_compile(command, **kwargs):
                    (directory / 'tvs1_sim').write_bytes(b'original build fixture')

                with mock.patch.object(tvs1, 'model_sources', return_value={}), \
                     mock.patch.object(tvs1.subprocess, 'run', side_effect=fake_compile) as compile_call, \
                     mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture-version'):
                    executable = tvs1.build(directory) if mode == 0 else tvs1.build(directory, 1)
                command = compile_call.call_args.args[0]
                self.assertIn(f'-GACCURATE_INSTRUCTION_TIMING={mode}', command)
                self.assertIn('-GENABLE_OBSERVATION=1', command)
                stamp = json.loads((directory / 'build-manifest.json').read_text())
                self.assertEqual(stamp['parameters'],
                                 {'DEVICE_ID': 0, 'ENABLE_OBSERVATION': 1, 'INCLUDE_T800_OPS': 1, 'INCLUDE_T805_FPU': 0, 'INCLUDE_TEST_OPS': 1, 'INT_RAM_WORDS': 1024, 'SYNC_TICK': 0, 'CRC_ALGORITHM': 0, 'SELF_TICK': 0, 'MUL_ALGORITHM': 0, 'DIV_ALGORITHM': 0, 'SHIFT_ALGORITHM': 0, 'NORM_ALGORITHM': 0, 'BITCNT_ALGORITHM': 0, 'MOVE2D_ALGORITHM': 0,
                                  'ACCURATE_INSTRUCTION_TIMING': mode})
                self.assertEqual(stamp['executable_sha256'], tvs1.digest(executable))

    def test_cli_routes_selected_mode_to_replay_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in (0, 1):
                executable = root / 'fake-sim'
                executable.write_bytes(b'original CLI fixture')
                argv = ['--tvs-dir', str(root / 'external'),
                        '--output-dir', str(root / 'output'),
                        '--executable', str(executable),
                        '--accurate-instruction-timing', str(mode)]
                with mock.patch.object(tvs1, 'inventory', return_value=[]), \
                     mock.patch.object(tvs1, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs1.model_parameters(*configuration, **options)}) as verify, \
                     mock.patch.object(tvs1, 'digest', return_value='original'), \
                     mock.patch.object(tvs1, 'write_matrix'), \
                     mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                    self.assertEqual(tvs1.main(argv), 0)
                verify.assert_called_once_with(executable.resolve(), mode, 'serial', 'serial', 'serial', 'serial', 'serial', 't425', 'serial', 0)

    def test_matrix_records_mode_in_json_and_readable_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in (0, 1):
                report = {'revision': 'independent-fixture', 'clk_mhz': 20,
                          'accurate_instruction_timing': mode, 'results': []}
                tvs1.write_matrix(report, root)
                self.assertEqual(json.loads((root / 'results.json').read_text())
                                 ['accurate_instruction_timing'], mode)
                self.assertIn(f'ACCURATE_INSTRUCTION_TIMING={mode}',
                              (root / 'results.md').read_text())

    def test_shift_selector_cache_build_and_cross_replay_rejection(self):
        caches = set()
        for mode in (0, 1):
            for algorithm in ('serial', 'barrel'):
                cache = tvs1.build_directory(mode, 'booth', 'two-bit', algorithm)
                self.assertNotIn(cache, caches)
                caches.add(cache)
                self.assertEqual('_barrel' in cache.name, algorithm == 'barrel')
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    def compile_fixture(command, **kwargs):
                        (root / 'tvs1_sim').write_bytes(b'shift-selector-fixture')
                    with mock.patch.object(tvs1, 'model_sources', return_value={}), \
                         mock.patch.object(tvs1.subprocess, 'run', side_effect=compile_fixture) as build_call, \
                         mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                        exe = tvs1.build(root, mode, 'booth', 'two-bit', algorithm)
                        parameter = int(algorithm == 'barrel')
                        self.assertIn(f'-GSHIFT_ALGORITHM={parameter}', build_call.call_args.args[0])
                        self.assertEqual(tvs1.verify_executable(exe, mode, 'booth', 'two-bit', algorithm)
                                         ['parameters']['SHIFT_ALGORITHM'], parameter)
                        other = 'barrel' if algorithm == 'serial' else 'serial'
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(exe, mode, 'booth', 'two-bit', other)
        with self.assertRaisesRegex(ValueError, 'shift algorithm'):
            tvs1.model_parameters(shift_algorithm='invalid')

    def test_cli_and_matrix_record_barrel_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / 'fake-sim'
            executable.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'output'),
                    '--executable', str(executable), '--shift-algorithm', 'barrel']
            with mock.patch.object(tvs1, 'inventory', return_value=[]), \
                 mock.patch.object(tvs1, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs1.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs1, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs1.main(argv), 0)
            verify.assert_called_once_with(executable.resolve(), 0, 'serial', 'serial', 'barrel', 'serial', 'serial', 't425', 'serial', 0)
            report = {'revision': 'fixture', 'clk_mhz': 20, 'accurate_instruction_timing': 0,
                      'shift_algorithm': 'barrel', 'results': []}
            tvs1.write_matrix(report, root)
            self.assertEqual(json.loads((root / 'results.json').read_text())['shift_algorithm'], 'barrel')
            self.assertIn('SHIFT_ALGORITHM=1', (root / 'results.md').read_text())

    def test_norm_selector_cache_build_and_cross_replay_rejection(self):
        caches = set()
        for mode in (0, 1):
            for algorithm in ('serial', 'parallel'):
                cache = tvs1.build_directory(mode, 'booth', 'two-bit', 'serial', algorithm)
                self.assertNotIn(cache, caches)
                caches.add(cache)
                self.assertEqual('_norm_parallel' in cache.name, algorithm == 'parallel')
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    def compile_fixture(command, **kwargs):
                        (root / 'tvs1_sim').write_bytes(b'shift-selector-fixture')
                    with mock.patch.object(tvs1, 'model_sources', return_value={}), \
                         mock.patch.object(tvs1.subprocess, 'run', side_effect=compile_fixture) as build_call, \
                         mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                        exe = tvs1.build(root, mode, 'booth', 'two-bit', 'serial', algorithm)
                        parameter = int(algorithm == 'parallel')
                        self.assertIn(f'-GNORM_ALGORITHM={parameter}', build_call.call_args.args[0])
                        self.assertEqual(tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', algorithm)
                                         ['parameters']['NORM_ALGORITHM'], parameter)
                        other = 'parallel' if algorithm == 'serial' else 'serial'
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', other)
        with self.assertRaisesRegex(ValueError, 'normalization algorithm'):
            tvs1.model_parameters(norm_algorithm='invalid')

    def test_cli_and_matrix_record_parallel_norm_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / 'fake-sim'
            executable.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'output'),
                    '--executable', str(executable), '--norm-algorithm', 'parallel']
            with mock.patch.object(tvs1, 'inventory', return_value=[]), \
                 mock.patch.object(tvs1, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs1.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs1, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs1.main(argv), 0)
            verify.assert_called_once_with(executable.resolve(), 0, 'serial', 'serial', 'serial', 'parallel', 'serial', 't425', 'serial', 0)
            report = {'revision': 'fixture', 'clk_mhz': 20, 'accurate_instruction_timing': 0,
                      'norm_algorithm': 'parallel', 'results': []}
            tvs1.write_matrix(report, root)
            self.assertEqual(json.loads((root / 'results.json').read_text())['norm_algorithm'], 'parallel')
            self.assertIn('NORM_ALGORITHM=1', (root / 'results.md').read_text())

    def test_missing_normalizer_selector_rejects_legacy_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = self.stamp(root, 0)
            stamp_path = root / 'build-manifest.json'
            stamp = json.loads(stamp_path.read_text())
            del stamp['parameters']['NORM_ALGORITHM']
            stamp_path.write_text(json.dumps(stamp))
            with mock.patch.object(tvs1, 'model_sources', return_value={'fixture': 'original'}):
                with self.assertRaisesRegex(ValueError, 'parameters'):
                    tvs1.verify_executable(executable)

    def test_bitcnt_selector_cache_build_and_cross_replay_rejection(self):
        caches = set()
        for mode in (0, 1):
            for algorithm in ('serial', 'parallel'):
                cache = tvs1.build_directory(mode, 'booth', 'two-bit', 'serial', 'serial', algorithm)
                self.assertNotIn(cache, caches)
                caches.add(cache)
                self.assertEqual('_bitcnt_parallel' in cache.name, algorithm == 'parallel')
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    def compile_fixture(command, **kwargs):
                        (root / 'tvs1_sim').write_bytes(b'shift-selector-fixture')
                    with mock.patch.object(tvs1, 'model_sources', return_value={}), \
                         mock.patch.object(tvs1.subprocess, 'run', side_effect=compile_fixture) as build_call, \
                         mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                        exe = tvs1.build(root, mode, 'booth', 'two-bit', 'serial', 'serial', algorithm)
                        parameter = int(algorithm == 'parallel')
                        self.assertIn(f'-GBITCNT_ALGORITHM={parameter}', build_call.call_args.args[0])
                        self.assertEqual(tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', 'serial', algorithm)
                                         ['parameters']['BITCNT_ALGORITHM'], parameter)
                        other = 'parallel' if algorithm == 'serial' else 'serial'
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', 'serial', other)
        with self.assertRaisesRegex(ValueError, 'bit count algorithm'):
            tvs1.model_parameters(bitcnt_algorithm='invalid')

    def test_cli_and_matrix_record_parallel_bitcnt_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / 'fake-sim'
            executable.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'output'),
                    '--executable', str(executable), '--bitcnt-algorithm', 'parallel']
            with mock.patch.object(tvs1, 'inventory', return_value=[]), \
                 mock.patch.object(tvs1, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs1.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs1, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs1.main(argv), 0)
            verify.assert_called_once_with(executable.resolve(), 0, 'serial', 'serial', 'serial', 'serial', 'parallel', 't425', 'serial', 0)
            report = {'revision': 'fixture', 'clk_mhz': 20, 'accurate_instruction_timing': 0,
                      'bitcnt_algorithm': 'parallel', 'results': []}
            tvs1.write_matrix(report, root)
            self.assertEqual(json.loads((root / 'results.json').read_text())['bitcnt_algorithm'], 'parallel')
            self.assertIn('BITCNT_ALGORITHM=1', (root / 'results.md').read_text())

    def test_missing_bitcounter_selector_rejects_legacy_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = self.stamp(root, 0)
            stamp_path = root / 'build-manifest.json'
            stamp = json.loads(stamp_path.read_text())
            del stamp['parameters']['BITCNT_ALGORITHM']
            stamp_path.write_text(json.dumps(stamp))
            with mock.patch.object(tvs1, 'model_sources', return_value={'fixture': 'original'}):
                with self.assertRaisesRegex(ValueError, 'parameters'):
                    tvs1.verify_executable(executable)

    def test_move2d_selector_cache_build_and_cross_replay_rejection(self):
        caches = set()
        for mode in (0, 1):
            for algorithm in ('t425', 'fast'):
                cache = tvs1.build_directory(mode, 'booth', 'two-bit', 'serial', 'serial', 'serial', algorithm)
                self.assertNotIn(cache, caches)
                caches.add(cache)
                self.assertEqual('_move2d_fast' in cache.name, algorithm == 'fast')
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    def compile_fixture(command, **kwargs):
                        (root / 'tvs1_sim').write_bytes(b'shift-selector-fixture')
                    with mock.patch.object(tvs1, 'model_sources', return_value={}), \
                         mock.patch.object(tvs1.subprocess, 'run', side_effect=compile_fixture) as build_call, \
                         mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                        exe = tvs1.build(root, mode, 'booth', 'two-bit', 'serial', 'serial', 'serial', algorithm)
                        parameter = int(algorithm == 'fast')
                        self.assertIn(f'-GMOVE2D_ALGORITHM={parameter}', build_call.call_args.args[0])
                        self.assertEqual(tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', 'serial', 'serial', algorithm)
                                         ['parameters']['MOVE2D_ALGORITHM'], parameter)
                        other = 'fast' if algorithm == 't425' else 't425'
                        with self.assertRaisesRegex(ValueError, 'parameters'):
                            tvs1.verify_executable(exe, mode, 'booth', 'two-bit', 'serial', 'serial', 'serial', other)
        with self.assertRaisesRegex(ValueError, 'MOVE2D algorithm'):
            tvs1.model_parameters(move2d_algorithm='invalid')

    def test_cli_and_matrix_record_fast_move2d_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / 'fake-sim'
            executable.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'output'),
                    '--executable', str(executable), '--move2d-algorithm', 'fast']
            with mock.patch.object(tvs1, 'inventory', return_value=[]), \
                 mock.patch.object(tvs1, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs1.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs1, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs1.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs1.main(argv), 0)
            verify.assert_called_once_with(executable.resolve(), 0, 'serial', 'serial', 'serial', 'serial', 'serial', 'fast', 'serial', 0)
            report = {'revision': 'fixture', 'clk_mhz': 20, 'accurate_instruction_timing': 0,
                      'move2d_algorithm': 'fast', 'results': []}
            tvs1.write_matrix(report, root)
            self.assertEqual(json.loads((root / 'results.json').read_text())['move2d_algorithm'], 'fast')
            self.assertIn('MOVE2D_ALGORITHM=1', (root / 'results.md').read_text())

    def test_missing_move2d_selector_rejects_legacy_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = self.stamp(root, 0)
            stamp_path = root / 'build-manifest.json'
            stamp = json.loads(stamp_path.read_text())
            del stamp['parameters']['MOVE2D_ALGORITHM']
            stamp_path.write_text(json.dumps(stamp))
            with mock.patch.object(tvs1, 'model_sources', return_value={'fixture': 'original'}):
                with self.assertRaisesRegex(ValueError, 'parameters'):
                    tvs1.verify_executable(executable)


if __name__ == '__main__':
    unittest.main()
