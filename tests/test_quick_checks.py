"""PR selection must preserve execution coverage and expose uncertain scope."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import quick_profile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('quick_checks', ROOT / 'scripts/run_quick_checks.py')
quick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quick)


class QuickSelection(unittest.TestCase):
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
                outcome = mock.Mock(testsRun=1, skipped=[])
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

    def test_shared_build_helper_selects_provenance_and_real_reuse_witnesses(self):
        for path in ('scripts/verilator_cache.py', 'tests/test_verilator_cache.py'):
            with self.subTest(path=path):
                selected = quick.plan_changes([path])['tests']
                self.assertTrue({'tests.test_verilator_cache', 'tests.test_instruction_timing',
                                 'tests.test_norm_core', 'tests.test_fp_overlap',
                                 'tests.test_mem_t425_refresh'}.issubset(selected))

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
                     'rtl/t425/memory/mem_core.v'):
            with self.subTest(path=path):
                plan = quick.plan_changes([path])
                self.assertTrue(plan['broad_trace'])
                self.assertIn('tests.test_fp_numeric_rtl', plan['tests'])
                self.assertIn('tests.test_fp_overlap', plan['tests'])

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
