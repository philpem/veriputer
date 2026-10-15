"""PR selection must preserve execution coverage and expose uncertain scope."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('quick_checks', ROOT / 'scripts/run_quick_checks.py')
quick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quick)


class QuickSelection(unittest.TestCase):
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
