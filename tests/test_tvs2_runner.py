"""Synthetic external fixtures exercise TVS2 qualification without RTL builds."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_tvs2 as runner


class TVS2RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.suite = self.root / 'suite'
        tbo = self.suite / 'two/tbo'
        refs = self.suite / 'two/ref/T425C'
        tbo.mkdir(parents=True)
        refs.mkdir(parents=True)
        (refs.parent / 't425c.cmd').write_text('*_32.tbo 128 testpranal0 :RUN_HE boot_32.tbo')
        for name in ('boot', 'add', 'testpranal0', *sorted(runner.HALT_ERROR)):
            (tbo / (name + '_32.tbo')).write_bytes(b'program')
            if name != 'boot':
                for fill in ('0',) if name in runner.HALT_ERROR else ('0', 'F'):
                    (refs / (name + '_' + fill + '.out')).write_bytes(bytes(512))
        (tbo / 'ignored_16.tbo').write_bytes(b'16-bit')
        self.output = self.root / 'output'

    def test_inventory_protocol_variants_and_boot(self):
        cases = runner.inventory(self.suite)
        self.assertEqual(len(cases), 8)
        self.assertFalse(any(c['program_name'] == 'boot' for c in cases))
        for case in cases:
            self.assertEqual(case['analyse_boot'], case['program_name'] == 'testpranal0')
            self.assertEqual(bool(case['recovery_program']), case['program_name'] in runner.HALT_ERROR)
        self.assertEqual({c['fill'] for c in cases if c['recovery_program']}, {'0'})

    def test_missing_extra_and_wrong_size_are_rejected(self):
        refs = self.suite / 'two/ref/T425C'
        (refs / 'add_0.out').unlink()
        with self.assertRaisesRegex(ValueError, 'missing=.*add_0'):
            runner.inventory(self.suite)
        (refs / 'add_0.out').write_bytes(bytes(512))
        (refs / 'boot_0.out').write_bytes(bytes(512))
        with self.assertRaisesRegex(ValueError, 'extra=.*boot_0'):
            runner.inventory(self.suite)
        (refs / 'boot_0.out').unlink()
        (refs / 'add_0.out').write_bytes(bytes(511))
        with self.assertRaisesRegex(ValueError, 'exactly 512'):
            runner.inventory(self.suite)

    def run_result(self, payload, returncode=0, name='add_0'):
        case = next(c for c in runner.inventory(self.suite) if c['name'] == name)
        def simulate(cmd, **kwargs):
            Path(cmd[cmd.index('--output') + 1]).write_bytes(payload)
            return subprocess.CompletedProcess(cmd, returncode, json.dumps({'cycles': 25, 'status': 'ok', 'program_bytes': 7, 'output_bytes': 512,
                'recovery_bytes': 7 if case['recovery_program'] else 0, 'unexpected_output_bytes': 0}) + '\n', '')
        with patch.object(runner.subprocess, 'run', side_effect=simulate):
            result = runner.run_case(case, Path('/fake/sim'), self.output, 10, 100, 1000, 20)
        self.assertEqual(json.loads((self.output / name / 'result.json').read_text()), result)
        return result

    def test_exact_output_and_unmasked_last_byte(self):
        self.assertEqual(self.run_result(bytes(512))['status'], 'pass')
        result = self.run_result(bytes(511) + b'\x01')
        self.assertEqual(result['status'], 'fail')
        self.assertEqual(result['first_mismatch']['byte_offset'], 511)
        self.assertEqual(result['first_mismatch']['word_index'], 127)
        self.assertEqual(result['first_mismatch']['actual_word_le'], 0x01000000)

    def test_short_extra_and_process_error_never_pass(self):
        for data, code in ((bytes(511), 0), (bytes(513), 0), (bytes(512), 1)):
            self.assertEqual(self.run_result(data, code)['status'], 'fail')

    def test_special_command_arguments_and_stale_output_cleanup(self):
        result = self.run_result(bytes(512), name='testpranal0_F')
        cmd = result['command']
        self.assertEqual(cmd[cmd.index('--fill') + 1], '0xffffffff')
        self.assertEqual(cmd[cmd.index('--analyse-boot') + 1], '1')
        result = self.run_result(bytes(512), name='sethalterr0_0')
        self.assertIn('--recovery-program', result['command'])
        case = runner.inventory(self.suite)[0]
        stale = self.output / case['name']
        stale.mkdir(exist_ok=True)
        (stale / 'actual.bin').write_bytes(bytes(512))
        with patch.object(runner.subprocess, 'run', side_effect=OSError('missing simulator')):
            result = runner.run_case(case, Path('/fake'), self.output, 10, 100, 1000, 20)
        self.assertEqual(result['status'], 'error')
        self.assertFalse((stale / 'actual.bin').exists())

    def test_timeout_and_manifest_integrity(self):
        case = runner.inventory(self.suite)[0]
        with patch.object(runner.subprocess, 'run', side_effect=subprocess.TimeoutExpired('sim', 1)):
            result = runner.run_case(case, Path('/fake'), self.output, 1, 100, 1000, 20)
        self.assertEqual(result['status'], 'timeout')
        exe = self.root / 'sim'
        exe.write_bytes(b'executable')
        stamp = {'sources': {'fake.v': 'hash'}, 'parameters': runner.model_parameters(),
                 'executable_sha256': runner.digest(exe)}
        (self.root / 'build-manifest.json').write_text(json.dumps(stamp))
        with patch.object(runner, 'model_sources', return_value={'fake.v': 'hash'}):
            self.assertEqual(runner.verify_executable(exe), stamp)
            exe.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'stale'):
                runner.verify_executable(exe)

    def test_missing_or_wrong_simulation_metadata_fails(self):
        case = runner.inventory(self.suite)[0]
        for metadata in (None, [], 42, 'ok', {}, {'status': 'ok', 'program_bytes': 6, 'output_bytes': 512},
                         {'status': 'error', 'program_bytes': 7, 'output_bytes': 512},
                         {'status': 'ok', 'program_bytes': 7, 'output_bytes': 512,
                          'unexpected_output_bytes': 1, 'recovery_bytes': 0},
                         {'status': 'ok', 'program_bytes': 7, 'output_bytes': 512,
                          'unexpected_output_bytes': 0, 'recovery_bytes': 1}):
            def simulate(cmd, **kwargs):
                Path(cmd[cmd.index('--output') + 1]).write_bytes(bytes(512))
                return subprocess.CompletedProcess(cmd, 0, json.dumps(metadata), '')
            with patch.object(runner.subprocess, 'run', side_effect=simulate):
                result = runner.run_case(case, Path('/fake'), self.output, 1, 100, 1000, 20)
            self.assertEqual(result['status'], 'fail')
            self.assertFalse(result['metadata_valid'])

    def test_cli_rejects_nonfinite_timeouts_before_inventory(self):
        for value in ('nan', 'inf', '-inf'):
            with patch.object(runner, 'inventory') as inventory, patch.object(runner.sys, 'stderr'):
                with self.assertRaises(SystemExit) as exit:
                    runner.main(['--tvs-dir', str(self.suite), '--timeout=' + value])
                self.assertEqual(exit.exception.code, 2)
                inventory.assert_not_called()

    def test_filtered_selection_keeps_ordered_preparation_prefix(self):
        cases = runner.inventory(self.suite)
        selected = [cases[3]['name'], cases[5]['name']]
        prefix = runner.ordered_prefix(cases, selected)
        self.assertEqual(prefix, cases[:6])
        self.assertEqual([c['name'] for c in prefix if c['name'] not in selected],
                         [cases[i]['name'] for i in (0, 1, 2, 4)])

    def test_session_plan_and_selected_comparison(self):
        cases = runner.inventory(self.suite)[:3]
        selected = [cases[-1]['name']]
        def simulate(command, **kwargs):
            lines = Path(command[command.index('--session-plan')+1]).read_text().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertEqual(kwargs['timeout'], 30)
            for i, line in enumerate(lines):
                name, program, actual, fill, analyse, recovery, metadata, wanted = line.split('\t')
                self.assertNotIn('reference', line)
                Path(actual).write_bytes(bytes(512))
                Path(metadata).write_text(json.dumps({'case': name, 'status': 'ok', 'selected': int(wanted),
                    'program_bytes': Path(program).stat().st_size, 'output_bytes': 512,
                    'recovery_bytes': Path(recovery).stat().st_size if recovery != '-' else 0,
                    'unexpected_output_bytes': 0}))
            return subprocess.CompletedProcess(command, 0, json.dumps({'status': 'ok', 'session_cases': 3, 'planned_cases': 3}), '')
        with patch.object(runner.subprocess, 'run', side_effect=simulate):
            rows, session = runner.run_session(cases, selected, Path('/fake'), self.output, 10, 100, 1000, 20, 500)
        self.assertEqual([row['case'] for row in rows], selected)
        self.assertEqual(rows[0]['status'], 'pass')
        self.assertEqual(len(session['preparation']), 2)
        self.assertTrue(session['preparation_valid'])
        self.assertEqual(session['ordered_cases'], [c['name'] for c in cases])

    def test_missing_session_metadata_and_stale_dumps_cannot_pass(self):
        cases = runner.inventory(self.suite)[:2]
        for case in cases:
            directory = self.output / case['name']
            directory.mkdir(parents=True)
            (directory / 'actual.bin').write_bytes(bytes(512))
            (directory / 'simulation.json').write_text('{}')
        process = subprocess.CompletedProcess([], 0, json.dumps({'status': 'ok', 'session_cases': 2, 'planned_cases': 2}), '')
        with patch.object(runner.subprocess, 'run', return_value=process):
            rows, session = runner.run_session(cases, [cases[-1]['name']], Path('/fake'), self.output, 10, 100, 1000, 20, 500)
        self.assertEqual(rows[0]['status'], 'not_executed')
        self.assertFalse(session['preparation_valid'])
        self.assertEqual(rows[0]['output_bytes_actual'], 0)

    def test_generated_report_and_plan_aliases_rejected_before_writes(self):
        import os
        cases = runner.inventory(self.suite)[:1]
        protected = cases[0]['reference']
        original = protected.read_bytes()
        for name in ('results.json', 'session-plan.tsv', 'session.log', 'results.md'):
            with self.subTest(name=name):
                self.output.mkdir(exist_ok=True)
                alias = self.output / name
                os.link(protected, alias)
                with patch.object(runner.subprocess, 'run') as run:
                    with self.assertRaisesRegex(ValueError, 'aliases protected'):
                        runner.run_session(cases, [cases[0]['name']], Path('/fake'), self.output,
                                           10, 100, 1000, 20, 500)
                    run.assert_not_called()
                self.assertEqual(protected.read_bytes(), original)
                alias.unlink()
        case_directory = self.output / cases[0]['name']
        case_directory.symlink_to(protected.parent, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'outside protected corpus'):
            runner.run_session(cases, [cases[0]['name']], Path('/fake'), self.output,
                               10, 100, 1000, 20, 500, suite=self.suite.resolve())
        self.assertEqual(protected.read_bytes(), original)

    def test_build_rejects_source_changes_during_compilation(self):
        directory = self.root / 'model-build'
        with patch.object(runner, 'model_sources', side_effect=[{'core.v': 'before'}, {'core.v': 'after'}]), \
             patch.object(runner.subprocess, 'run'), patch.object(runner, 'all_sources', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'sources changed during build'):
                runner.build(directory)
        self.assertFalse((directory / 'build-manifest.json').exists())

    def test_cli_protects_inventory_inputs_in_symlinked_corpus_directories(self):
        for relative in ('two/tbo', 'two/ref/T425C'):
            original = self.suite / relative
            relocated = self.root / original.name
            original.rename(relocated)
            original.symlink_to(relocated, target_is_directory=True)
        self.output.mkdir()
        for relative, destination in (('two/ref/T425C/add_0.out', 'results.json'),
                                      ('two/tbo/boot_32.tbo', 'session-plan.tsv')):
            with self.subTest(input=relative):
                protected = self.suite / relative
                before = protected.read_bytes()
                alias = self.output / destination
                os.link(protected, alias)
                with patch.object(runner, 'verify_executable') as verify, \
                     patch.object(runner.subprocess, 'run') as run, patch('builtins.print'):
                    self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--cases', 'add',
                        '--output-dir', str(self.output), '--executable', str(self.root / 'sim')]), 2)
                    verify.assert_not_called()
                    run.assert_not_called()
                self.assertEqual(protected.read_bytes(), before)
                alias.unlink()

    def test_session_always_protects_explicit_inputs_and_executable_artifacts(self):
        cases = runner.inventory(self.suite)[:1]
        self.output.mkdir()
        executable = self.root / 'sim'
        manifest = self.root / 'build-manifest.json'
        executable.write_bytes(b'executable')
        manifest.write_bytes(b'manifest')
        for protected in (cases[0]['program'], cases[0]['reference'], executable, manifest):
            for alias_type in ('symlink', 'hardlink'):
                with self.subTest(input=protected.name, alias=alias_type):
                    before = protected.read_bytes()
                    alias = self.output / 'session-plan.tsv'
                    if alias_type == 'symlink':
                        alias.symlink_to(protected)
                    else:
                        os.link(protected, alias)
                    with patch.object(runner, 'verify_executable') as verify, patch('builtins.print'):
                        self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--cases', 'add',
                            '--output-dir', str(self.output), '--executable', str(executable)]), 2)
                        verify.assert_not_called()
                    with patch.object(runner.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, 'protected corpus'):
                            runner.run_session(cases, [cases[0]['name']], executable, self.output,
                                               10, 100, 1000, 20, 500, protected_files=[])
                        run.assert_not_called()
                    self.assertEqual(protected.read_bytes(), before)
                    self.assertFalse((self.output / cases[0]['name']).exists())
                    alias.unlink()

    def test_cli_and_diagnostic_reject_executable_output_alias_before_writes(self):
        self.output.mkdir()
        executable = self.output / 'session-plan.tsv'
        executable.write_bytes(b'executable')
        with patch.object(runner, 'verify_executable') as verify, patch('builtins.print'):
            self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--cases', 'add',
                '--output-dir', str(self.output), '--executable', str(executable)]), 2)
            verify.assert_not_called()
        self.assertEqual(executable.read_bytes(), b'executable')
        case = runner.inventory(self.suite)[0]
        directory = self.output / case['name']
        directory.mkdir()
        diagnostic_exe = directory / 'actual.bin'
        diagnostic_exe.write_bytes(b'diagnostic executable')
        with self.assertRaisesRegex(ValueError, 'protected corpus'):
            runner.run_case(case, diagnostic_exe, self.output, 10, 100, 1000, 20)
        self.assertEqual(diagnostic_exe.read_bytes(), b'diagnostic executable')

    def test_symlinked_executable_protects_resolved_companion_manifest(self):
        cache = self.root / 'cache'
        cache.mkdir()
        executable = cache / 'sim'
        executable.write_bytes(b'executable')
        manifest = cache / 'build-manifest.json'
        manifest.write_bytes(b'companion manifest')
        linked_executable = self.root / 'linked-sim'
        linked_executable.symlink_to(executable)
        self.output.mkdir()
        os.link(manifest, self.output / 'session-plan.tsv')
        with patch.object(runner, 'verify_executable') as verify, patch('builtins.print'):
            self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--cases', 'add',
                '--output-dir', str(self.output), '--executable', str(linked_executable)]), 2)
            verify.assert_not_called()
        self.assertEqual(manifest.read_bytes(), b'companion manifest')

    def test_nonobject_cache_manifest_is_rebuilt(self):
        directory = self.root / 'model-build'
        directory.mkdir()
        executable = directory / 'tvs2_sim'
        executable.write_bytes(b'old executable')
        manifest = directory / 'build-manifest.json'
        manifest.write_text('[]')
        with self.assertRaisesRegex(ValueError, 'stale'):
            runner.verify_executable(executable)
        def compile_model(*args, **kwargs):
            executable.write_bytes(b'rebuilt executable')
        with patch.object(runner, 'model_sources', return_value={'core.v': 'hash'}), \
             patch.object(runner, 'all_sources', return_value=[]), \
             patch.object(runner.subprocess, 'run', side_effect=compile_model) as compile_run, \
             patch.object(runner.subprocess, 'check_output', return_value='Verilator fixture'):
            self.assertEqual(runner.build(directory), executable)
            compile_run.assert_called_once()
            self.assertEqual(runner.verify_executable(executable)['executable_sha256'], runner.digest(executable))

    def test_cli_list_and_unknown_cases_without_build(self):
        with patch.object(runner, 'build') as build, patch('builtins.print'):
            self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--list', '--cases', 'add']), 0)
            self.assertEqual(runner.main(['--tvs-dir', str(self.suite), '--list', '--cases', 'unknown']), 2)
            build.assert_not_called()


if __name__ == '__main__':
    unittest.main()
