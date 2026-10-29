"""PR selection must preserve execution coverage and expose uncertain scope."""
import importlib.util
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from scripts import quick_profile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('quick_checks', ROOT / 'scripts/run_quick_checks.py')
quick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quick)


class QuickSelection(unittest.TestCase):
    def test_external_setup_scripts_select_user_state_and_download_checks(self):
        for path in ('scripts/configure_hindsight.py', 'scripts/setup_occam.py'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertIn('tests.test_maintenance_setup', plan['tests'])
                self.assertFalse(plan['broad_trace'])

    def test_paired_channel_fixtures_select_their_protocol_suites(self):
        for fixture, suite in (('soc2_boot', 'tests.test_soc2_boot'),
                               ('soc2_exchange', 'tests.test_soc2')):
            for source in ('core0.asm', 'core1.asm', 'removed.asm'):
                path = f'tests/channels/{fixture}/{source}'
                with self.subTest(path=path):
                    plan = quick.plan_changes([path])
                    self.assertIn(suite, plan['tests'])
                    self.assertEqual(set(plan['programs']), set(quick.SMOKE))
                    self.assertFalse(plan['broad_trace'])

    def test_unknown_nested_fixture_is_never_a_standalone_program(self):
        # Even an existing assembly file needs an owning integration suite.
        path = 'tests/channels/unclassified/core0.asm'
        with mock.patch.object(Path, 'is_file', return_value=True):
            plan = quick.plan_changes([path])
        self.assertTrue(plan['broad_trace'])
        self.assertNotIn(path.removeprefix('tests/'), plan['programs'])
        self.assertTrue(all(len(Path(name).parts) == 2
                            for name in plan['programs']))

    def test_rom_boot_sources_select_full_startup_and_memory_checks(self):
        for path in ('tools/cpu_boot.py', 'scripts/run_rom.py', 'scripts/run_link.py', 'tb/cpu_boot.v',
                     'tb/sim_rom.v', 'tb/tb_sim_rom.sv', 'tb/tb_rom_boot.cpp', 'tb/tb_cpu_boot.cpp',
                     'tb/cpu_trace.h'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertTrue({'tests.test_cpu_boot_image', 'tests.test_rom_boot',
                                 'tests.test_link_boot_harness'}
                                <= set(plan['tests']))

    def test_control_boot_helpers_select_all_consumers(self):
        for path in ('tb/scheduler_boot.h', 'tb/scheduler_image.h'):
            with self.subTest(path=path):
                tests = set(quick.plan_changes([path])['tests'])
                self.assertTrue(set(quick.CONTROL_BOOT_TESTS[:6]) <= tests)
                self.assertIn('tests.test_scheduler_boot_image', tests)
                self.assertIn('tests.test_transport_fairness', tests)
                self.assertIn('tests.test_move2d_word', tests)
        self.assertTrue({'tests.test_control_records', 'tests.test_branch_timing'}
                        <= set(quick.plan_changes(['tests/control_boot_setup.py'])['tests']))
        canonical = set(quick.plan_changes(['tools/cpu_boot.py'])['tests'])
        self.assertTrue(set(quick.CONTROL_BOOT_TESTS) <= canonical)
        self.assertIn('tests.test_scheduler_boot_image', canonical)
        for path in ('tb/cpu_setup_rom.vh', 'tb/sim_rom.v'):
            with self.subTest(path=path):
                self.assertTrue({'tests.test_timer_resume', 'tests.test_scheduler_resume_timing',
                                 'tests.test_rom_entry_bytes', 'tests.test_bootfromrom'}
                                <= set(quick.plan_changes([path])['tests']))

    def test_fp_boot_helpers_select_enabled_core_consumers(self):
        shared = {'tests.test_fpu_stack_rtl', 'tests.test_fp_numeric_rtl',
                  'tests.test_fp_predicates', 'tests.test_fp_sequences_rtl',
                  'tests.test_fp_preemption_rtl', 'tests.test_t805_fpu_rtl',
                  'tests.test_fp_activation_rtl', 'tests.test_fpu_observation',
                  'tests.test_fp_boot_harness'}
        dedicated = {'tests.test_fp_overlap', 'tests.test_fp_lifecycle',
                     'tests.test_fp_interrupt', 'tests.test_fpu_memory'}
        for path in ('tb/tb_t425.cpp', 'tb/fp_observer.h', 'tb/cpu_trace.h', 'scripts/run_sim.py',
                     'scripts/run_link.py', 'tools/cpu_boot.py'):
            with self.subTest(path=path):
                self.assertTrue(shared | dedicated <= set(quick.plan_changes([path])['tests']))
        for path in ('tests/test_fpu_stack_rtl.py', 'tests/fp_boot_artifacts.py'):
            with self.subTest(path=path):
                self.assertTrue(shared <= set(quick.plan_changes([path])['tests']))
        for path in ('tb/fp_parallel_boot.vh', 'tests/fp_sv_boot.py'):
            with self.subTest(path=path):
                self.assertTrue(dedicated <= set(quick.plan_changes([path])['tests']))

    def test_protocol_fixture_dependencies_preserve_focused_checks(self):
        for path in ('tests/protocol_rom.py', 'tb/core_link_commands_dut.v',
                     'tb/tb_core_link_commands.cpp', 'tb/postnormsn_stall_dut.v',
                     'tb/tb_postnormsn_stall.cpp'):
            with self.subTest(path=path):
                self.assertTrue({'tests.test_core_link_commands', 'tests.test_postnormsn_edges'}
                                <= set(quick.plan_changes([path])['tests']))
        self.assertIn('tests.test_fpu_observation',
                      quick.plan_changes(['tb/tb_fp_observer.cpp'])['tests'])

    def test_network_boot_dependencies_select_migrated_consumers(self):
        for path in ('tests/network_boot_corpus.py', 'tests/soc2_utils.py',
                     'tb/four_link_pair.v', 'tb/tb_four_link_pair.cpp',
                     'tools/cpu_boot.py', 'tb/cpu_boot.v', 'tb/sim_rom.v',
                     'tb/cpu_trace.h', 'scripts/run_sim.py', 'scripts/run_link.py'):
            with self.subTest(network_source=path):
                self.assertTrue({'asm/four_link_concurrent.asm',
                                 'channels/hard_enbc_disc.asm',
                                 'channels/hard_loopback.asm', 'channels/hard_resetch.asm'}
                                <= set(quick.plan_changes([path])['programs']))
        for path in ('rtl/simulation/soc2.v', 'tb/tb_soc2.cpp',
                     'tools/golden_trace2.py', 'tools/golden_trace_soc2_boot.py',
                     'tools/soc2_boot.py', 'tests/soc2_utils.py', 'scripts/run_sim.py', 'scripts/run_link.py', 'tools/cpu_boot.py',
                     'tb/cpu_trace.h'):
            with self.subTest(path=path):
                self.assertTrue({'tests.test_soc2', 'tests.test_soc2_boot',
                                 'tests.test_hard_alt_wakeup', 'tests.test_cpu_boot_runner'}
                                <= set(quick.plan_changes([path])['tests']))
        for path in ('tb/tb_boot.cpp', 'tb/tb_boot_serial.cpp', 'tb/tb_boot_serial.v',
                     'tools/golden_boot_trace.py'):
            self.assertTrue({'tests.test_boot', 'tests.test_boot_serial'}
                            <= set(quick.plan_changes([path])['tests']))
        for path in ('tb/tb_ispy.cpp', 'tb/tb_ispy2.cpp', 'tb/tb_ispy_net.cpp',
                     'tb/ispy_reserved_observer.h', 'tb/ispy_observation.vlt',
                     'tests/fixtures/ispy-reserved-reset/check.cpp'):
            self.assertIn('tests.test_ispy_trace_observer', quick.plan_changes([path])['tests'])

    def test_retired_stub_selects_importable_runner_replacements(self):
        plan = quick.plan_changes(['tests/test_sim_stub.py'])
        self.assertNotIn('tests.test_sim_stub', plan['tests'])
        self.assertTrue(set(quick.RUNNER_TESTS) <= set(plan['tests']))
        self.assertTrue({'tests.test_arithmetic_cli', 'tests.test_fpu_observation'}
                        <= set(plan['tests']))
        self.assertTrue(any('retired demo' in reason for reason in plan['reasons']))

    def test_observation_dependencies_select_execution_and_acceptance_checks(self):
        for path in ('tb/observation_pair.v', 'tb/tb_observation_pair.cpp',
                     'tests/observation_programs.py', 'tools/cpu_boot.py',
                     'tb/cpu_boot.v', 'tb/sim_rom.v', 'rtl/t425/core/t425_core.v',
                     'rtl/t425/wrappers/t425_top.v', 'tests/test_fp_preemption_rtl.py',
                     'tests/test_fpu_stack_rtl.py'):
            with self.subTest(path=path):
                self.assertIn('tests.test_observation_equivalence',
                              quick.plan_changes([path])['tests'])
        for path in ('tb/ispy_ram_observer.h', 'tb/ispy_observation.vlt',
                     'tb/tb_ispy.cpp', 'tb/tb_ispy2.cpp', 'tb/tb_ispy_net.cpp',
                     'tests/fixtures/ispy-ram-observer/dut.v',
                     'tests/fixtures/ispy-ram-observer/check.cpp',
                     'tests/fixtures/ispy-ram-boot/check.cpp'):
            with self.subTest(path=path):
                self.assertIn('tests.test_ispy_ram_observer',
                              quick.plan_changes([path])['tests'])
        self.assertIn('tests.test_measure_observation',
                      quick.plan_changes(['scripts/measure_observation.py'])['tests'])

    def test_performance_workflow_preserves_arguments_without_makeflag_overrides(self):
        workflow = (ROOT / '.github/workflows/harness-performance.yml').read_text()
        step = re.search(
            r'(?m)^      - name: Smoke, lint and identical selected checks\n'
            r'        run: (.+)$', workflow)
        self.assertIsNotNone(step, 'Expected the named measurement step and its actual command')
        command = step[1]
        base = '757f81e68275fac168293d785682fb5a17008cc8'
        # Match a top-level Actions step even when this unit test runs beneath
        # make smoke/test and inherits their recursive-make bookkeeping.
        environment = {key: value for key, value in os.environ.items()
                       if key not in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL', 'MAKEOVERRIDES')}
        environment['COMPARISON_BASE'] = base
        with tempfile.TemporaryDirectory(prefix='quick-make-environment-') as temporary:
            directory = Path(temporary)
            (directory / 'observer.py').write_text(
                'import json, os, sys\n'
                'from pathlib import Path\n'
                'Path("observed.json").write_text(json.dumps({\n'
                '    "arguments": sys.argv[1:], "MAKEFLAGS": os.environ.get("MAKEFLAGS")}))\n')
            (directory / 'Makefile').write_text(
                '.PHONY: quick-check\nquick-check:\n\t@' + shlex.quote(sys.executable) +
                ' observer.py $(QUICK_ARGS)\n')
            subprocess.run(['/bin/bash', '-c', command], cwd=directory,
                           env=environment, check=True, capture_output=True, text=True)
            observed = json.loads((directory / 'observed.json').read_text())
            expected = ['--base', base, '--require-base', '--profile']
            self.assertEqual(observed['arguments'], expected)
            self.assertEqual(observed['MAKEFLAGS'], '')

            # Prove the old invocation has the same argv but contaminates the
            # fingerprint through GNU make's command-line override export.
            legacy = 'make quick-check QUICK_ARGS="--base $COMPARISON_BASE --require-base --profile"'
            subprocess.run(['/bin/bash', '-c', legacy], cwd=directory,
                           env=environment, check=True, capture_output=True, text=True)
            previous = json.loads((directory / 'observed.json').read_text())
            self.assertEqual(previous['arguments'], expected)
            self.assertIn('QUICK_ARGS=', previous['MAKEFLAGS'])
            self.assertNotEqual(previous['MAKEFLAGS'], observed['MAKEFLAGS'])

    def test_child_cache_bridge_preserves_typed_misses_and_check_true(self):
        from scripts.run_sim import CACHE_MISS_PREFIX
        command = [quick.sys.executable, str(ROOT / 'scripts/run_sim.py'), '--top', 'soc2']
        marker = CACHE_MISS_PREFIX + json.dumps({'key': 'a' * 64, 'root': str(ROOT)}) + '\n'
        cases = ((subprocess.CompletedProcess(command, 75, '', marker), {'capture_output': True, 'text': True}),
                 (subprocess.CompletedProcess(command, 75, b'', marker.encode()), {'capture_output': True}),
                 (subprocess.CompletedProcess(command, 75, marker, None),
                  {'stdout': subprocess.PIPE, 'stderr': subprocess.STDOUT, 'text': True}),
                 (subprocess.CalledProcessError(75, command, output='', stderr=marker),
                  {'capture_output': True, 'text': True, 'check': True}))
        for script in ('run_sim.py', 'run_rom.py', 'run_link.py'):
            command = [quick.sys.executable, str(ROOT / 'scripts' / script)]
            for outcome, options in cases:
                with self.subTest(script=script, options=options):
                    behavior = {'side_effect': outcome} if isinstance(outcome, Exception) else {'return_value': outcome}
                    with mock.patch.object(subprocess, 'run', **behavior) as original:
                        with quick.child_cache_misses(True):
                            with self.assertRaises(quick.verilator_cache.CacheMiss) as missing:
                                subprocess.run(command, cwd=ROOT, **options)
                        original.assert_called_once_with(command, cwd=ROOT, **options)
                    self.assertEqual(missing.exception.key, 'a' * 64)

    def test_child_cache_bridge_does_not_defer_semantic_or_unrecognised_results(self):
        from scripts.run_sim import CACHE_MISS_PREFIX
        command = [quick.sys.executable, str(ROOT / 'scripts/run_sim.py')]
        marker = CACHE_MISS_PREFIX + json.dumps({'key': 'a' * 64, 'root': str(ROOT)})
        invalid = (('stderr', marker, 1), ('stdout', marker, 75),
                   ('stderr', CACHE_MISS_PREFIX + '{}', 75),
                   ('stderr', marker + '\n' + marker, 75),
                   ('stderr', marker.replace('a' * 64, 'not-a-hash'), 75),
                   ('stderr', marker.replace(str(ROOT), '/tmp/different-root'), 75),
                   ('stderr', '', 75))
        for script in ('run_sim.py', 'run_rom.py', 'run_link.py'):
            command = [quick.sys.executable, str(ROOT / 'scripts' / script)]
            for channel, message, status in invalid:
                with self.subTest(channel=channel, message=message, status=status):
                    outcome = subprocess.CompletedProcess(command, status, '', '')
                    setattr(outcome, channel, message)
                    with mock.patch.object(subprocess, 'run', return_value=outcome):
                        with quick.child_cache_misses(True):
                            self.assertIs(subprocess.run(command, capture_output=True, text=True), outcome)
        outcome = subprocess.CompletedProcess(command, 75, '', marker)
        for other in ([quick.sys.executable, '/tmp/run_sim.py'],
                      [quick.sys.executable, '/tmp/run_rom.py'],
                      [quick.sys.executable, '/tmp/run_link.py'],
                      ['sh', str(ROOT / 'scripts/run_sim.py')],
                      ['sh', str(ROOT / 'scripts/run_rom.py')],
                      ['sh', str(ROOT / 'scripts/run_link.py')]):
            with mock.patch.object(subprocess, 'run', return_value=outcome):
                with quick.child_cache_misses(True):
                    self.assertIs(subprocess.run(other, capture_output=True, text=True), outcome)
        error = subprocess.CalledProcessError(1, command, stderr=marker)
        with mock.patch.object(subprocess, 'run', side_effect=error):
            with quick.child_cache_misses(True):
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    subprocess.run(command, check=True, capture_output=True, text=True)
        self.assertIs(raised.exception, error)

    def test_runner_deferral_records_are_distinct_from_failure_or_skip(self):
        def missing(test):
            raise quick.verilator_cache.CacheMiss('key', ROOT)
        def failed(test):
            test.fail('semantic mismatch')
        def skipped(test):
            test.skipTest('tool missing')
        for method, status, deferred in ((missing, 75, True), (failed, 1, False), (skipped, 1, False)):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                suite = unittest.TestSuite([type('Witness', (unittest.TestCase,), {'runTest': method})()])
                plan = dict(tests=['fixture'], programs=[], broad_trace=False, reasons=[])
                with mock.patch.object(quick.sys, 'argv', ['quick', '--defer-cold', '--output-dir', temporary]), \
                     mock.patch.object(quick.shutil, 'which', return_value='/tool'), \
                     mock.patch.object(quick, 'changed_paths', return_value=[]), \
                     mock.patch.object(quick, 'plan_changes', return_value=plan), \
                     mock.patch.object(quick, 'CASES', []), \
                     mock.patch.object(quick.subprocess, 'check_output', return_value='head\n'), \
                     mock.patch.object(quick.unittest.defaultTestLoader, 'loadTestsFromNames', return_value=suite), \
                     mock.patch('builtins.print'), redirect_stderr(io.StringIO()):
                    self.assertEqual(quick.main(), status)
                result = json.loads((directory / 'results.json').read_text())
                self.assertFalse(result['passed'])
                self.assertEqual(result['deferred'], deferred)
                self.assertEqual(bool(result['cache_misses']), deferred)
                self.assertTrue((directory / 'selection.json').exists())

    def test_saved_selection_cannot_overwrite_its_own_mismatch_before_checking(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            saved = directory / 'selection.json'
            saved.write_text(json.dumps(dict(head='different')))
            with mock.patch.object(quick.sys, 'argv', ['quick', '--selection', str(saved), '--output-dir', temporary]), \
                 mock.patch.object(quick.shutil, 'which', return_value='/tool'), \
                 mock.patch.object(quick, 'changed_paths', return_value=[]), \
                 mock.patch.object(quick.subprocess, 'check_output', return_value='head\n'), \
                 mock.patch.object(quick.unittest.defaultTestLoader, 'loadTestsFromNames') as loader, \
                 mock.patch('builtins.print'), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    quick.main()
                self.assertEqual(error.exception.code, 2)
                loader.assert_not_called()

    def test_deferred_result_distinguishes_cache_miss_failures_errors_and_skips(self):
        def missing(test):
            raise quick.verilator_cache.CacheMiss('key', ROOT)
        def subtest_missing(test):
            with test.subTest(value=1):
                missing(test)
        def failure(test):
            test.fail('semantic mismatch')
        def error(test):
            raise RuntimeError('simulation failed')
        def skipped(test):
            test.skipTest('missing tool')
        for methods, expected in (([missing], True), ([subtest_missing], True),
                                  ([failure, missing], False), ([error, missing], False),
                                  ([skipped, missing], False)):
            with self.subTest(methods=methods):
                suite = unittest.TestSuite(type('Witness', (unittest.TestCase,), {'runTest': method})()
                                           for method in methods)
                result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=quick.DeferredResult,
                                                 failfast=True).run(suite)
                self.assertEqual(result.deferred(), expected)
                self.assertFalse(result.wasSuccessful())
        result.unexpectedSuccesses.append(mock.Mock())
        self.assertFalse(result.deferred())

    def test_corpus_preflight_checks_both_variants_before_any_child_execution(self):
        from scripts import run_sim
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'tests').mkdir()
            (root / 'tests/plain.asm').write_text('; steps=1\n')
            (root / 'tests/t800.asm').write_text('; t800=1\n')
            with mock.patch.object(quick, 'ROOT', root), \
                 mock.patch.object(quick, 'CASES', ['plain.asm', 't800.asm']), \
                 mock.patch.object(quick.verilator_cache, 'is_cache_only', return_value=True), \
                 mock.patch.object(run_sim, 'build') as build:
                quick.QuickCorpus.setUpClass()
            self.assertEqual(build.call_args_list, [mock.call('t425_top', genvars=[]),
                                                   mock.call('t425_top', genvars=['-GINCLUDE_T800_OPS=1'])])

    def test_core_edge_helper_selects_migrated_consumers(self):
        selection = quick.plan_changes(['tests/core_edge_utils.py'])
        self.assertTrue(set(quick.CORE_EDGE_TESTS).issubset(selection['tests']))
        self.assertIn('tests.test_cpu_boot_image', selection['tests'])

    def test_core_edge_helper_keeps_scheduler_timer_and_register_consumers(self):
        selection = quick.plan_changes(['tests/core_edge_utils.py'])
        expected = {'tests.test_taltwt_ready', 'tests.test_timer_delete_deadline',
                    'tests.test_timer_rollover', 'tests.test_soft_channel_alt',
                    'tests.test_link_register_bytes'}
        self.assertTrue(expected.issubset(selection['tests']))
        for name in expected:
            self.assertIn(name, quick.plan_changes([name.replace('.', '/') + '.py'])['tests'])

    def test_shared_parallel_boot_and_trace_headers_keep_all_arithmetic_consumers(self):
        expected = {'tests.test_cpu_boot_image', 'tests.test_mul_core',
                    'tests.test_div_core_algorithms', 'tests.test_instruction_timing', 'tests.test_longshift_algorithms',
                    'tests.test_norm_core', 'tests.test_shift_core',
                    'tests.test_bitcnt_core', 'tests.test_crc_core',
                    'tests.test_control_records', 'tests.test_branch_timing'}
        for header in ('tb/parallel_boot.h', 'tb/cpu_trace.h'):
            with self.subTest(header=header):
                plan = quick.plan_changes([header])
                self.assertTrue(expected.issubset(plan['tests']))
                self.assertTrue(any('arithmetic consumers' in reason for reason in plan['reasons']))

    def test_corpus_preflight_tracks_both_boot_paths_and_t800_variants(self):
        from scripts import run_sim
        cases = ['asm/smoke_direct.asm', 'asm/sec_t800_alu.asm',
                 'sched/legacy.asm', 'channels/legacy_t800.asm']
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index, name in enumerate(cases):
                path = root / 'tests' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('; t800=1\n' if index in (1, 3) else '; steps=1\n')
            with mock.patch.object(quick, 'ROOT', root), \
                 mock.patch.object(quick, 'CASES', cases), \
                 mock.patch.object(quick.verilator_cache, 'is_cache_only', return_value=True), \
                 mock.patch.object(run_sim, 'build') as build:
                quick.QuickCorpus.setUpClass()
            self.assertEqual(build.call_args_list, [
                mock.call('cpu_link_boot', genvars=[]),
                mock.call('cpu_link_boot', genvars=['-GINCLUDE_T800_OPS=1']),
                mock.call('t425_top', genvars=[]),
                mock.call('t425_top', genvars=['-GINCLUDE_T800_OPS=1'])])

    def test_real_git_comparison_and_strict_runner_keep_selected_workload(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def git(*arguments):
                return subprocess.check_output(['git', *arguments], cwd=root,
                                               text=True, stderr=subprocess.PIPE).strip()
            git('init', '--quiet')
            source = root / 'tests/test_fixture.py'
            source.parent.mkdir()
            source.write_text('before\n')
            git('add', '.')
            git('-c', 'user.name=Unit Test', '-c', 'user.email=test@example.invalid',
                'commit', '--quiet', '-m', 'base')
            base = git('rev-parse', 'HEAD')
            source.write_text('after\n')
            git('add', '.')
            git('-c', 'user.name=Unit Test', '-c', 'user.email=test@example.invalid',
                'commit', '--quiet', '-m', 'change')
            with mock.patch.object(quick, 'ROOT', root):
                self.assertEqual(quick.require_base(base), base)
                self.assertEqual(quick.changed_paths(base), ['tests/test_fixture.py'])
                self.assertEqual(quick.changed_paths('HEAD'), [])
                # Use a fixture-only plan so no real assembler or HDL runs.
                plan = {'tests': ['tests.test_fixture'], 'programs': [],
                        'broad_trace': False, 'reasons': []}
                outcome = mock.Mock(testsRun=1, skipped=[], errors=[], failures=[], unexpectedSuccesses=[])
                outcome.wasSuccessful.return_value = True
                output = root / 'output'
                with mock.patch.object(quick.sys, 'argv', ['quick', '--require-base', '--base', base,
                                                          '--output-dir', str(output)]), \
                     mock.patch.object(quick.shutil, 'which', return_value='/tool'), \
                     mock.patch.object(quick, 'plan_changes', return_value=plan) as select, \
                     mock.patch.object(quick.unittest.defaultTestLoader, 'loadTestsFromNames',
                                       return_value=unittest.TestSuite()), \
                     mock.patch.object(quick.unittest.TextTestRunner, 'run', return_value=outcome), \
                     mock.patch('builtins.print'):
                    self.assertEqual(quick.main(), 0)
                select.assert_called_once_with(['tests/test_fixture.py'])
                selected = json.loads((output / 'selection.json').read_text())
                completed = json.loads((output / 'results.json').read_text())
                self.assertEqual(selected['base'], base)
                self.assertEqual(selected['head'], git('rev-parse', 'HEAD'))
                self.assertEqual(selected['selection_sha256'], completed['selection_sha256'])
                self.assertTrue(completed['passed'])

    def test_required_base_rejects_absent_zero_and_invalid_values(self):
        for value in (None, '', '0' * 40):
            with self.subTest(base=value), self.assertRaises(ValueError):
                quick.require_base(value)
        with mock.patch.object(quick.subprocess, 'check_output',
                               side_effect=subprocess.CalledProcessError(128, 'git')):
            with self.assertRaises(ValueError):
                quick.require_base('missing')

    def test_required_base_returns_resolved_commit(self):
        with mock.patch.object(quick.subprocess, 'check_output', return_value='resolved\n') as git:
            self.assertEqual(quick.require_base('branch'), 'resolved')
        self.assertIn('branch^{commit}', git.call_args.args[0])

    def test_selection_survives_loader_failure_before_test_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            argv = ['quick', '--base', 'base', '--output-dir', str(directory)]
            with mock.patch.object(quick.sys, 'argv', argv), \
                 mock.patch.object(quick.shutil, 'which', return_value='/tool'), \
                 mock.patch.object(quick, 'changed_paths', return_value=[]), \
                 mock.patch.object(quick.subprocess, 'check_output', return_value='head\n'), \
                 mock.patch.object(quick.unittest.defaultTestLoader, 'loadTestsFromNames',
                                   side_effect=RuntimeError('interrupted')):
                with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                    quick.main()
            saved = json.loads((directory / 'selection.json').read_text())
            self.assertEqual(saved['base'], 'base')
            self.assertEqual(saved['head'], 'head')
            self.assertEqual(set(saved['programs']), set(quick.SMOKE))
            self.assertEqual(len(saved['selection_sha256']), 64)
            self.assertFalse((directory / 'results.json').exists())

    def test_profile_preserves_subprocess_arguments_result_and_failure(self):
        generated = iter(['sim', '--argument'])
        self.assertEqual(quick_profile.category(generated), 'other')
        self.assertEqual(list(generated), ['sim', '--argument'])
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'profile.jsonl'
            command = ['verilator', '--binary', 'source with spaces.sv']
            outcome = subprocess.CompletedProcess(command, 0)
            with mock.patch.object(subprocess, 'run', side_effect=[outcome, RuntimeError('failure')]) as run:
                with quick_profile.record(path):
                    self.assertIs(subprocess.run(command, cwd=temporary, check=True), outcome)
                    with self.assertRaisesRegex(RuntimeError, 'failure'):
                        subprocess.run(['sim', '--argument'])
            self.assertEqual(run.call_args_list[0], mock.call(command, cwd=temporary, check=True))
            self.assertEqual(run.call_args_list[1], mock.call(['sim', '--argument']))
            events = [json.loads(line) for line in path.read_text().splitlines()][1:]
            self.assertEqual([event['category'] for event in events], ['build_request', 'simulator'])
            self.assertEqual([event['returncode'] for event in events], [0, None])

    def test_move_runtime_commands_are_simulators_with_identity_and_build_precedence(self):
        directory = Path('/tmp/MOVE fixture with spaces')
        # The fixture runs 28 cases in two timer modes, seven wake cases,
        # and four reset phases. Exercise the actual runtime path/argv forms.
        commands = [
            [str(directory / ('obj_' + mode) / 'probe_sim'), '--link-stream', 'program.bin.boot', '--max-instructions', '10',
             '--max-cycles', '200000', '--trace-out', 'trace.jsonl']
            for mode in ('real', 'virtual') for _ in range(28)
        ]
        commands += [[str(directory / 'wake_probe'), 'program.bin', '-1', '-1', '-1',
                      timer, link, '-1', '-1', midword]
                     for timer, link, midword in
                     [('-1', '0', '0')] * 3 + [('8', str(link), str(mid))
                                               for link in (0, 1) for mid in (0, 1)]]
        commands += [[str(directory / 'reset_probe'), 'reset.bin', str(phase)]
                     for phase in (113, 114, 115, 116)]
        self.assertEqual(len(commands), 67)
        self.assertEqual({quick_profile.category(command) for command in commands}, {'simulator'})
        for name in ('probe_sim', 'wake_probe', 'reset_probe'):
            self.assertEqual(quick_profile.category([str(directory / name), '--version']), 'tool_identity')
            self.assertEqual(quick_profile.category(['verilator', '--cc', '--build', '-o', name]),
                             'build_request')

    def test_profile_distinguishes_restored_executable_from_rebuild(self):
        cache = quick_profile.verilator_cache
        for rebuild in (False, True):
            with self.subTest(rebuild=rebuild), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                target = root / 'obj/test-cache/key/sim'
                target.parent.mkdir(parents=True)
                target.write_text('executable')
                def build(command, **kwargs):
                    cache.describe(command)
                    if rebuild:
                        subprocess.run(['verilator', '--binary', 'fixture.sv'])
                    return target
                with mock.patch.object(cache, 'describe', return_value=('key', {'dependency_scope': 'explicit'})), \
                     mock.patch.object(cache, 'build_model', side_effect=build), \
                     mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                    with quick_profile.record(root / 'profile.jsonl'):
                        self.assertEqual(cache.build_model(['verilator'], root=root), target)
                event = json.loads((root / 'profile.jsonl').read_text().splitlines()[-1])
                self.assertTrue(event['executable_present'])
                self.assertEqual(event['outcome'], 'build' if rebuild else 'hit')
                self.assertEqual(event['dependency_scope'], 'explicit')
                self.assertGreaterEqual(event['seconds'], 0)

    def test_profile_bundle_outcomes_identity_and_state_restoration(self):
        cache, bundle = quick_profile.verilator_cache, quick_profile.control_build_cache
        for outcome in ('hit', 'build', 'miss', 'failed'):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                target = root / 'custom-cache' / 'bundle-key'
                target.mkdir(parents=True)
                roles = ['audit', 'trace']
                hashes = {role: str(index) * 64 for index, role in enumerate(roles)}
                executables = {role: target / role for role in roles}
                if outcome == 'hit':
                    for path in executables.values():
                        path.write_text('existing')

                def describe(mode, **kwargs):
                    # A bundle's internal ordinary-model fingerprint must not
                    # steal its key or create a spurious normal-cache request.
                    cache.describe(['verilator'])
                    return 'bundle-key', {'roles': roles}

                def build(mode, **kwargs):
                    bundle.describe_mode(mode, root=kwargs['root'])
                    if outcome == 'miss':
                        raise cache.CacheMiss('bundle-key', kwargs['root'])
                    if outcome == 'failed':
                        raise RuntimeError('semantic failure')
                    if outcome == 'build':
                        subprocess.run(['verilator', '--cc', '--build'], cwd=root)
                    (target / 'manifest.json').write_text(json.dumps({'executables': hashes}))
                    return executables

                with mock.patch.object(cache, 'describe', return_value=('model-key', {'dependency_scope': 'repository'})) as model_describe, \
                     mock.patch.object(bundle, 'describe_mode', side_effect=describe) as bundle_describe, \
                     mock.patch.object(bundle, 'build_mode', side_effect=build) as bundle_build, \
                     mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                    original_model_build = cache.build_model
                    with quick_profile.record(root / 'profile.jsonl'):
                        if outcome in ('hit', 'build'):
                            self.assertIs(bundle.build_mode(1, root=root, cache_dir=root / 'custom-cache',
                                                            timeout=None), executables)
                        else:
                            error = cache.CacheMiss if outcome == 'miss' else RuntimeError
                            with self.assertRaises(error):
                                bundle.build_mode(1, root=root, cache_dir=root / 'custom-cache', timeout=None)
                    self.assertIs(bundle.build_mode, bundle_build)
                    self.assertIs(bundle.describe_mode, bundle_describe)
                    self.assertIs(cache.describe, model_describe)
                    self.assertIs(cache.build_model, original_model_build)
                    self.assertIs(subprocess.run, run)
                    bundle_build.assert_called_once_with(1, root=root, cache_dir=root / 'custom-cache', timeout=None)
                    model_describe.assert_called_once_with(['verilator'])
                    self.assertEqual(run.call_count, int(outcome == 'build'))
                events = [json.loads(line) for line in (root / 'profile.jsonl').read_text().splitlines()]
                self.assertFalse(any(event['kind'] == 'cache_request' for event in events))
                event = next(event for event in events if event['kind'] == 'control_bundle_request')
                self.assertEqual((event['key'], event['mode'], event['roles']), ('bundle-key', 1, roles))
                self.assertEqual(event['root'], str(root.resolve()))
                self.assertEqual(event['outcome'], outcome)
                self.assertEqual(event['succeeded'], outcome in ('hit', 'build'))
                self.assertEqual(event['executables_present'], outcome == 'hit')
                self.assertEqual(event['build_requests'], int(outcome == 'build'))
                self.assertGreaterEqual(event['seconds'], 0)
                if event['succeeded']:
                    self.assertEqual(event['executable_hashes'], hashes)

    def test_profile_move_bundle_outcomes_identity_and_state_restoration(self):
        from scripts import move_build_cache as bundle
        cache = quick_profile.verilator_cache
        for outcome in ('hit', 'build', 'miss', 'failed'):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                target = root / 'custom-cache' / 'bundle-key'
                target.mkdir(parents=True)
                roles = ['real', 'virtual', 'wake', 'reset']
                hashes = {role: str(index) * 64 for index, role in enumerate(roles)}
                executables = {role: target / role for role in roles}
                if outcome == 'hit':
                    for path in executables.values():
                        path.write_text('existing')

                def describe(**kwargs):
                    # A bundle's internal ordinary-model fingerprint must not
                    # steal its key or create a spurious normal-cache request.
                    cache.describe(['verilator'])
                    return 'bundle-key', {'roles': roles}

                def build(**kwargs):
                    bundle.describe_bundle(root=kwargs['root'])
                    if outcome == 'miss':
                        raise cache.CacheMiss('bundle-key', kwargs['root'])
                    if outcome == 'failed':
                        raise RuntimeError('semantic failure')
                    if outcome == 'build':
                        for role in roles:
                            subprocess.run(['verilator', '--cc', '--build', role], cwd=root)
                    (target / 'manifest.json').write_text(json.dumps({'executables': hashes}))
                    return executables

                with mock.patch.object(cache, 'describe', return_value=('model-key', {'dependency_scope': 'repository'})) as model_describe, \
                     mock.patch.object(bundle, 'describe_bundle', side_effect=describe) as bundle_describe, \
                     mock.patch.object(bundle, 'build_bundle', side_effect=build) as bundle_build, \
                     mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                    original_model_build = cache.build_model
                    with quick_profile.record(root / 'profile.jsonl'):
                        if outcome in ('hit', 'build'):
                            self.assertIs(bundle.build_bundle(root=root, cache_dir=root / 'custom-cache',
                                                            timeout=None), executables)
                        else:
                            error = cache.CacheMiss if outcome == 'miss' else RuntimeError
                            with self.assertRaises(error):
                                bundle.build_bundle(root=root, cache_dir=root / 'custom-cache', timeout=None)
                    self.assertIs(bundle.build_bundle, bundle_build)
                    self.assertIs(bundle.describe_bundle, bundle_describe)
                    self.assertIs(cache.describe, model_describe)
                    self.assertIs(cache.build_model, original_model_build)
                    self.assertIs(subprocess.run, run)
                    bundle_build.assert_called_once_with(root=root, cache_dir=root / 'custom-cache', timeout=None)
                    model_describe.assert_called_once_with(['verilator'])
                    self.assertEqual(run.call_count, 4 * int(outcome == 'build'))
                events = [json.loads(line) for line in (root / 'profile.jsonl').read_text().splitlines()]
                self.assertFalse(any(event['kind'] == 'cache_request' for event in events))
                event = next(event for event in events if event['kind'] == 'move_bundle_request')
                self.assertEqual((event['key'], event['roles']), ('bundle-key', roles))
                self.assertEqual(event['root'], str(root.resolve()))
                self.assertEqual(event['outcome'], outcome)
                self.assertEqual(event['succeeded'], outcome in ('hit', 'build'))
                self.assertEqual(event['executables_present'], outcome == 'hit')
                self.assertEqual(event['build_requests'], 4 * int(outcome == 'build'))
                self.assertGreaterEqual(event['seconds'], 0)
                if event['succeeded']:
                    self.assertEqual(event['executable_hashes'], hashes)

    def test_profile_failed_bundle_does_not_capture_next_normal_key(self):
        cache, bundle = quick_profile.verilator_cache, quick_profile.control_build_cache
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / 'obj/test-cache/model-key/sim'
            executable.parent.mkdir(parents=True)
            executable.write_text('existing')

            def build(command, **kwargs):
                cache.describe(command)
                return executable

            with mock.patch.object(cache, 'describe', return_value=('model-key', {'dependency_scope': 'repository'})), \
                 mock.patch.object(cache, 'build_model', side_effect=build), \
                 mock.patch.object(bundle, 'build_mode', side_effect=ValueError('invalid request')):
                with quick_profile.record(root / 'profile.jsonl'):
                    with self.assertRaisesRegex(ValueError, 'invalid request'):
                        bundle.build_mode(99, root=root)
                    self.assertEqual(cache.build_model(['verilator'], root=root), executable)
            events = [json.loads(line) for line in (root / 'profile.jsonl').read_text().splitlines()][1:]
            self.assertEqual([event['kind'] for event in events], ['control_bundle_request', 'cache_request'])
            self.assertNotIn('key', events[0])
            self.assertEqual(events[0]['outcome'], 'failed')
            self.assertEqual(events[1]['key'], 'model-key')
            self.assertEqual(events[1]['outcome'], 'hit')

    def test_profile_failed_move_bundle_does_not_capture_next_normal_key(self):
        from scripts import move_build_cache as bundle
        cache = quick_profile.verilator_cache
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / 'obj/test-cache/model-key/sim'
            executable.parent.mkdir(parents=True)
            executable.write_text('existing')

            def build(command, **kwargs):
                cache.describe(command)
                return executable

            with mock.patch.object(cache, 'describe', return_value=('model-key', {'dependency_scope': 'repository'})), \
                 mock.patch.object(cache, 'build_model', side_effect=build), \
                 mock.patch.object(bundle, 'build_bundle', side_effect=ValueError('invalid request')):
                with quick_profile.record(root / 'profile.jsonl'):
                    with self.assertRaisesRegex(ValueError, 'invalid request'):
                        bundle.build_bundle(root=root)
                    self.assertEqual(cache.build_model(['verilator'], root=root), executable)
            events = [json.loads(line) for line in (root / 'profile.jsonl').read_text().splitlines()][1:]
            self.assertEqual([event['kind'] for event in events], ['move_bundle_request', 'cache_request'])
            self.assertNotIn('key', events[0])
            self.assertEqual(events[0]['outcome'], 'failed')
            self.assertEqual(events[1]['key'], 'model-key')
            self.assertEqual(events[1]['outcome'], 'hit')

    def test_routing_fixture_inputs_select_only_routing_class(self):
        for path in ('tests/fixtures/ispy-routing/tb.cpp',
                     'tests/fixtures/ispy-routing/header.h',
                     'tests/fixtures/ispy-routing/top.v'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertEqual(plan['tests'], ['tests.test_ispy_topologies.TestIspyLinkRouting'])
                self.assertFalse(plan['broad_trace'])

    def test_extracted_native_fixtures_select_their_runtime_checks(self):
        for path, selected in (
                ('tests/fixtures/fp-convert/convert.cpp', 'tests.test_fp_convert'),
                ('tests/fixtures/ispy-pacing/check.cpp',
                 'tests.test_ispy_pacing.TestIspyPacing.test_age_reset_backpressure_and_zero_delay')):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertEqual(plan['tests'], [selected])
                self.assertFalse(plan['broad_trace'])

    def test_tool_provisioning_changes_select_setup_and_real_chip_checks(self):
        for path in ('.github/actions/setup-hdl-tools/action.yml',
                     'scripts/setup_hdl_tools.py', 'tests/test_setup_hdl_tools.py',
                     '.github/workflows/toolchain-cache.yml'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertEqual(set(plan['tests']), {
                    'tests.test_quick_checks', 'tests.test_quick_ci',
                    'tests.test_memory_geometry', 'tests.test_setup_hdl_tools'})
                self.assertFalse(plan['broad_trace'])

    def test_shared_build_helper_selects_provenance_and_real_reuse_witnesses(self):
        for path in ('scripts/verilator_cache.py', 'tests/test_verilator_cache.py'):
            with self.subTest(path=path):
                selected = quick.plan_changes([path])['tests']
                self.assertTrue({'tests.test_verilator_cache', 'tests.test_instruction_timing',
                                 'tests.test_norm_core', 'tests.test_fp_overlap',
                                 'tests.test_mem_t425_refresh', 'tests.test_generated_source_cache',
                                 'tests.test_engine_wake_pc', 'tests.test_current_word_coherence',
                                 'tests.test_fp_activation_rtl', 'tests.test_control_build_cache',
                                 'tests.test_control_bundle_integration', 'tests.test_control_records',
                                 'tests.test_branch_timing', 'tests.test_debug_break_rtl'}.issubset(selected))

    def test_shared_batch_protocol_changes_select_all_native_consumers(self):
        expected = {'tests.test_mul_core', 'tests.test_div_core_algorithms',
                    'tests.test_longshift_algorithms', 'tests.test_norm_core',
                    'tests.test_bitcnt_core'}
        for path in ('scripts/batch_args.py', 'tb/batch_args.h'):
            with self.subTest(path=path):
                self.assertEqual(set(quick.plan_changes([path])['tests']), expected)

    def test_control_bundle_changes_select_unit_and_real_family_coverage(self):
        for path in ('scripts/control_build_cache.py', 'tests/test_control_build_cache.py'):
            with self.subTest(path=path):
                selected = quick.plan_changes([path])['tests']
                self.assertTrue({'tests.test_control_build_cache', 'tests.test_control_bundle_integration',
                                 'tests.test_control_records', 'tests.test_branch_timing',
                                 'tests.test_debug_break_rtl'}.issubset(selected))

    def test_move_bundle_changes_select_unit_and_complete_move_coverage(self):
        for path in ('scripts/move_build_cache.py', 'tests/test_move_build_cache.py'):
            with self.subTest(path=path):
                selected = quick.plan_changes([path])['tests']
                self.assertTrue({'tests.test_move_build_cache', 'tests.test_move_words'}.issubset(selected))

    def test_documentation_change_keeps_real_chip_smoke(self):
        plan = quick.plan_changes(['docs/architecture.md'])
        self.assertEqual(set(plan['programs']), set(quick.SMOKE))
        self.assertFalse(plan['broad_trace'])
        self.assertEqual(plan['tests'], [])
        environment = quick.plan_changes(['.github/workflows/ci.yml'])
        self.assertIn('tests.test_memory_geometry', environment['tests'])
        self.assertIn('tests.test_memory_geometry', quick.plan_changes(
            ['.github/workflows/harness-performance.yml'])['tests'])
        self.assertIn('tests.test_quick_checks', quick.plan_changes(['scripts/quick_profile.py'])['tests'])

    def test_multiplier_change_checks_unit_and_core_long_result(self):
        plan = quick.plan_changes(['rtl/t425/arithmetic/t425_mul.v', 'tb/tb_t425_mul.cpp'])
        self.assertIn('tests.test_mul_block', plan['tests'])
        self.assertIn('asm/sec_long.asm', plan['programs'])
        self.assertNotIn('asm/sec_t800_alu.asm', plan['programs'])
        self.assertFalse(plan['broad_trace'])

    def test_optional_instruction_selects_enabled_core_case(self):
        plan = quick.plan_changes(['rtl/t425/arithmetic/t425_crc.v'])
        self.assertIn('tests.test_crc_block', plan['tests'])
        self.assertIn('asm/sec_t800_alu.asm', plan['programs'])

    def test_each_fp_source_selects_enabled_execution_without_integer_fallback(self):
        for path, selected in quick.FPU_SOURCES.items():
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertTrue(set(selected).issubset(plan['tests']))
                self.assertIn('tests.test_fp_numeric_rtl', plan['tests'])
                self.assertIn('tests.test_fp_overlap', plan['tests'])
                self.assertFalse(plan['broad_trace'])
                self.assertEqual(set(plan['programs']), set(quick.SMOKE))

    def test_fp_stack_changes_check_auxiliary_priority_restore(self):
        plan = quick.plan_changes(['rtl/t805/fpu/t805_fp_stack.v'])
        self.assertIn('tests.test_fpu_stack_rtl', plan['tests'])
        self.assertIn('tests.test_fp_preemption_rtl', plan['tests'])

    def test_shared_core_changes_keep_enabled_fpu_coverage(self):
        for path in ('rtl/t425/core/t425_core.v', 'rtl/t425/wrappers/t425_top.v',
                     'rtl/t425/memory/mem_core.v',
                     'rtl/t425/memory/mem_tdp_byte.v'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertTrue(plan['broad_trace'])
                self.assertIn('tests.test_fp_numeric_rtl', plan['tests'])
                self.assertIn('tests.test_fp_overlap', plan['tests'])

    def test_ram_sources_select_public_protocol_regression(self):
        for path in ('rtl/t425/memory/mem_core.v', 'rtl/t425/memory/mem_tdp_byte.v'):
            with self.subTest(path=path):
                self.assertIn('tests.test_mem_core_protocol', quick.plan_changes([path])['tests'])

    def test_shared_core_change_cannot_silently_pass_only_smoke(self):
        plan = quick.plan_changes(['rtl/t425/core/t425_core.v'])
        self.assertTrue(plan['broad_trace'])
        self.assertIn('sched/sched_runp.asm', plan['programs'])
        self.assertIn('timer/timer_tin_preempt.asm', plan['programs'])

    def test_absent_base_uses_visible_broad_fallback(self):
        plan = quick.plan_changes(None)
        self.assertTrue(plan['broad_trace'])
        self.assertTrue(plan['reasons'])
        self.assertIsNone(quick.changed_paths('0' * 40))

    def test_rename_and_deleted_paths_remain_in_scope(self):
        data = b'R100\0rtl/t425/arithmetic/t425_mul.v\0rtl/t425/multiplier.v\0D\0rtl/t425/arithmetic/t425_crc.v\0'
        paths = quick.parse_changes(data)
        plan = quick.plan_changes(paths)
        self.assertTrue(plan['broad_trace'])
        self.assertIn('tests.test_mul_block', plan['tests'])
        self.assertIn('tests.test_crc_block', plan['tests'])

    def test_network_changes_do_not_launch_release_topology_matrix(self):
        plan = quick.plan_changes(['tests/test_ispy_topologies.py'])
        self.assertNotIn('tests.test_ispy_topologies', plan['tests'])
        self.assertTrue(plan['broad_trace'])
        self.assertTrue(plan['reasons'])

    def test_occam_test_edits_select_shared_boot_witness_without_optional_toolchain(self):
        plan = quick.plan_changes(['tests/test_occam_btl.py'])
        self.assertIn('tests.test_boot_serial', plan['tests'])
        self.assertNotIn('tests.test_occam_btl', plan['tests'])
        self.assertFalse(plan['broad_trace'])
        self.assertEqual(set(plan['programs']), set(quick.SMOKE))

    def test_repeated_block_changes_do_not_repeat_selected_suites(self):
        plan = quick.plan_changes(['rtl/t425/arithmetic/t425_crc.v'] * 2 + ['rtl/t425/arithmetic/t425_bitcnt.v'])
        self.assertEqual(plan['programs'].count('asm/sec_t800_alu.asm'), 1)
        self.assertEqual(plan['tests'].count('tests.test_crc_block'), 1)


    def test_optional_memory_selects_pin_fixtures_without_broadening_corpus(self):
        for path in quick.MEMORY_OPTIONAL_FILES | quick.MEMORY_SHORT_FIXTURES:
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertIn('tests.test_t425_config_scan', plan['tests'])
                self.assertIn('tests.test_mem_t425_programmable', plan['tests'])
                self.assertIn('tests.test_mem_t425_dma', plan['tests'])
                self.assertIn('tests.test_t425_memory_dma', plan['tests'])
                self.assertIn('tests.test_t425_memory_boot_boundary', plan['tests'])
                self.assertFalse(plan['broad_trace'])
                self.assertEqual(set(plan['programs']), set(quick.SMOKE))

    def test_memory_fixture_edits_keep_full_module_assertions(self):
        for path, module in quick.MEMORY_FULL_FIXTURES.items():
            with self.subTest(path=path):
                self.assertIn(module, quick.plan_changes([path])['tests'])

    def test_shared_core_keeps_trace_fallback_plus_startup_regressions(self):
        for path in ('rtl/t425/core/t425_core.v', 'rtl/t425/wrappers/t425_top.v'):
            plan = quick.plan_changes([path])
            self.assertTrue(plan['broad_trace'])
            self.assertIn('sched/sched_runp.asm', plan['programs'])
            self.assertIn('tests.test_memory_startup_hold', plan['tests'])
            self.assertIn('tests.test_analyse_startup_slice', plan['tests'])


if __name__ == '__main__':
    unittest.main()
