"""T805 FPU controls and raw data movement; arithmetic remains unimplemented.

Reference outcomes: ACWG pp.150,157 and IMS T805 section12.6/table12.26.
These are pure golden checks; matching RTL integration is tested separately.
"""
import unittest

from fpu import FpValue
from golden import Machine
from tp_isa import (F, SECONDARY, T805_EXCLUDED_OPS, T805_FPU_OPS,
                    encode_direct, encode_opr)


class TestT805FpuGolden(unittest.TestCase):
    def machine(self, **kwargs):
        return Machine(include_t800_ops=True, include_t805_fpu=True, **kwargs)

    def execute(self, machine, name):
        machine._secondary(SECONDARY[name])

    def test_gate_requires_integer_extensions(self):
        with self.assertRaisesRegex(ValueError, 'requires INCLUDE_T800_OPS'):
            Machine(include_t805_fpu=True)

    def test_device_identity_does_not_select_instructions(self):
        for device_id in (0, 9, 10, 0xffffffff):
            with self.subTest(device_id=device_id):
                default = Machine(device_id=device_id)
                self.execute(default, 'lddevid')
                self.assertEqual(default.A, device_id)
                with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
                    self.execute(default, 'fpchkerror')
                enabled = self.machine(device_id=device_id)
                self.execute(enabled, 'lddevid')
                self.assertEqual(enabled.A, device_id)
                self.execute(enabled, 'fpchkerror')

    def test_fpu_gate_excludes_software_float_only(self):
        for name in T805_EXCLUDED_OPS:
            with self.subTest(name=name):
                machine = self.machine()
                machine.A, machine.B, machine.C = 1, 2, 3
                with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
                    self.execute(machine, name)
                self.assertEqual((machine.A, machine.B, machine.C), (1, 2, 3))
                self.execute(Machine(), name)

    def test_default_fptesterr_always_true(self):
        for fp_error in (False, True):
            machine = Machine()
            machine.fp_error = fp_error
            machine.A, machine.B, machine.C = 11, 22, 33
            machine.error = True
            self.execute(machine, 'fptesterr')
            self.assertEqual((machine.A, machine.B, machine.C), (1, 11, 22))
            self.assertEqual(machine.fp_error, fp_error)
            self.assertTrue(machine.error)

    def test_fptesterr_pushes_inverse_and_clears_only_fp_error(self):
        for fp_error in (False, True):
            for cpu_error in (False, True):
                machine = self.machine()
                machine.A, machine.B, machine.C = 11, 22, 33
                machine.fp_error, machine.error = fp_error, cpu_error
                self.execute(machine, 'fptesterr')
                self.assertEqual((machine.A, machine.B, machine.C),
                                 (int(not fp_error), 11, 22))
                self.assertFalse(machine.fp_error)
                self.assertEqual(machine.error, cpu_error)
                self.execute(machine, 'fptesterr')
                self.assertEqual(machine.A, 1)

    def test_fpchkerror_is_sticky_and_preserves_stack_and_fp_error(self):
        for fp_error in (False, True):
            for cpu_error in (False, True):
                machine = self.machine()
                machine.A, machine.B, machine.C = 11, 22, 33
                machine.fp_error, machine.error = fp_error, cpu_error
                self.execute(machine, 'fpchkerror')
                self.assertEqual(machine.error, cpu_error or fp_error)
                self.assertEqual(machine.fp_error, fp_error)
                self.assertEqual((machine.A, machine.B, machine.C), (11, 22, 33))

    def test_fpentry_controls_consume_selector_and_preserve_cpu_error(self):
        machine = self.machine()
        self.assertFalse(machine.fp_error)
        for selector, expected in ((0x23, True), (0x9c, False)):
            for cpu_error in (False, True):
                machine.A, machine.B, machine.C = selector, 22, 33
                machine.error = cpu_error
                self.execute(machine, 'fpentry')
                self.assertEqual(machine.fp_error, expected)
                self.assertEqual(machine.error, cpu_error)
                # C is architecturally undefined; assert defined A/B only.
                self.assertEqual((machine.A, machine.B), (22, 33))

    def test_unsupported_fpentry_selector_has_no_effect(self):
        machine = self.machine()
        for selector in (0, 0xff, 0xffffffff):
            machine.A, machine.B, machine.C = selector, 22, 33
            with self.assertRaisesRegex(NotImplementedError, 'fpentry selector'):
                self.execute(machine, 'fpentry')
            self.assertEqual((machine.A, machine.B, machine.C), (selector, 22, 33))
            self.assertFalse(machine.fp_error)
        with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
            self.execute(Machine(), 'fpentry')

    def test_reset_analyse_and_start_preserve_fp_error(self):
        # ACWG 9.2: reset does not initialise the FPU. Test retention only,
        # without presenting the model's initial False as a hardware promise.
        for fp_error in (False, True):
            for analyse in (False, True):
                machine = self.machine()
                machine.fp_error = fp_error
                machine.reset(analyse=analyse)
                self.assertEqual(machine.fp_error, fp_error)
                self.execute(machine, 'start')
                self.assertEqual(machine.fp_error, fp_error)

    def test_arithmetic_is_supported_only_with_fpu_gate(self):
        machine = self.machine()
        machine.fpu.fa = FpValue(0x3f800000, 32)
        machine.fpu.fb = FpValue(0x40000000, 32)
        machine._secondary(0x87)
        self.assertEqual(machine.fpu.fa, FpValue(0x40400000, 32))
        for disabled in (Machine(), Machine(include_t800_ops=True)):
            before = disabled.fpu.snapshot()
            with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
                disabled._secondary(0x87)
            self.assertEqual(disabled.fpu.snapshot(), before)

    def test_rounding_controls_preserve_flags_and_fp_stack(self):
        machine = self.machine()
        machine.fpu.fa = FpValue(0x7ff0000000000001, 64)
        machine.fp_error = machine.error = True
        before = machine.fpu.snapshot()['stack']
        for selector, mode in ((0x22, 'nearest'), (6, 'zero'),
                               (4, 'positive'), (5, 'negative')):
            machine.A, machine.B, machine.C = selector, 12, 13
            self.execute(machine, 'fpentry')
            self.assertEqual(machine.fpu.rounding, mode)
            self.assertEqual((machine.A, machine.B), (12, 13))
            self.assertEqual(machine.fpu.snapshot()['stack'], before)
            self.assertTrue(machine.fp_error)
            self.assertTrue(machine.error)
        machine.A = 123
        machine._direct(F['ldc'], 1)
        self.assertEqual(machine.fpu.rounding, 'negative')

    def test_error_controls_restore_nearest_and_preserve_fp_stack(self):
        for name, selector in (('fptesterr', None), ('fpchkerror', None),
                               ('fpentry', 0x23), ('fpentry', 0x9c)):
            machine = self.machine()
            machine.fpu.fa = FpValue(0x80000000, 32)
            machine.fpu.rounding = 'negative'
            before = machine.fpu.snapshot()['stack']
            if selector is not None:
                machine.A = selector
            self.execute(machine, name)
            self.assertEqual(machine.fpu.rounding, 'nearest')
            self.assertEqual(machine.fpu.snapshot()['stack'], before)

    def test_movement_preserves_raw_operand_classes_and_error_flags(self):
        # Encodings include signed zeros, subnormals, infinities, signalling
        # and quiet NaNs with payloads. No numerical operation is performed.
        samples = {32: (0, 0x80000000, 1, 0x7f800000, 0x7f800001,
                        0x7fc01234, 0xffffffff),
                   64: (0, 0x8000000000000000, 1, 0x7ff0000000000000,
                        0x7ff0000000000001, 0x7ff8123456789abc,
                        0xffffffffffffffff)}
        for precision, operands in samples.items():
            suffix = 'sn' if precision == 32 else 'db'
            for bits in operands:
                for fp_error in (False, True):
                    with self.subTest(precision=precision, bits=bits,
                                      fp_error=fp_error):
                        machine = self.machine()
                        machine.fp_error = fp_error
                        machine.error = True
                        machine.mem.w32(0x100, bits)
                        machine.mem.w32(0x104, bits >> 32)
                        machine.A, machine.B, machine.C = 0x100, 12, 13
                        machine.fpu.rounding = 'zero'
                        self.execute(machine, 'fpldnl' + suffix)
                        self.assertEqual(machine.fpu.fa, FpValue(bits, precision))
                        self.assertEqual((machine.A, machine.B), (12, 13))
                        self.assertEqual(machine.fpu.rounding, 'nearest')
                        machine.A, machine.B, machine.C = 0x200, 22, 23
                        machine.fpu.rounding = 'negative'
                        self.execute(machine, 'fpstnl' + suffix)
                        stored = machine.mem.r32(0x200)
                        if precision == 64:
                            stored |= machine.mem.r32(0x204) << 32
                        self.assertEqual(stored, bits)
                        self.assertEqual((machine.A, machine.B), (22, 23))
                        self.assertEqual(machine.fpu.rounding, 'nearest')
                        self.assertEqual(machine.fp_error, fp_error)
                        self.assertTrue(machine.error)

    def test_zero_dup_rev_preserve_integer_stack_and_tagged_values(self):
        machine = self.machine()
        machine.A, machine.B, machine.C = 11, 22, 33
        machine.fpu.fa = FpValue(0x8000000000000000, 64)
        machine.fpu.fb = FpValue(0x7f800001, 32)
        machine.fp_error = True
        self.execute(machine, 'fpdup')
        self.assertEqual((machine.fpu.fa.precision, machine.fpu.fb.precision,
                          machine.fpu.fc.precision), (64, 64, 32))
        for name, precision in (('fpldzerosn', 32), ('fpldzerodb', 64)):
            machine.fpu.rounding = 'positive'
            previous = machine.fpu.fa
            self.execute(machine, name)
            self.assertEqual(machine.fpu.fa, FpValue(0, precision))
            self.assertEqual(machine.fpu.fb, previous)
            self.execute(machine, 'fprev')
            self.assertEqual(machine.fpu.fa, previous)
            self.assertEqual(machine.fpu.fb, FpValue(0, precision))
            self.assertEqual(machine.fpu.rounding, 'nearest')
        self.assertEqual((machine.A, machine.B, machine.C), (11, 22, 33))
        self.assertTrue(machine.fp_error)

    def test_indexed_loads_consume_two_integers_and_wrap_address(self):
        for precision in (32, 64):
            machine = self.machine()
            address = 0x100
            # A is the base, B is the index. A negative index wraps mod2^32.
            machine.A = address + precision // 8
            machine.B, machine.C = 0xffffffff, 23
            bits = 0x7ff8000012345678 if precision == 64 else 0x7fc01234
            machine.mem.w32(address, bits)
            machine.mem.w32(address + 4, bits >> 32)
            self.execute(machine, 'fpldnldbi' if precision == 64 else 'fpldnlsni')
            self.assertEqual(machine.A, 23)
            self.assertEqual(machine.fpu.fa, FpValue(bits, precision))

    def test_indexed_double_uses_double_stride_discriminating_fixture(self):
        # Original fixture discriminates ACWG p.52's wsubdb equivalence
        # from the conflicting word-scaled Index expression on p.152.
        machine = self.machine()
        for address, word in ((0x100, 0), (0x104, 0x3ff00000),
                              (0x108, 0), (0x10c, 0xbff00000)):
            machine.mem.w32(address, word)
        machine.A, machine.B, machine.C = 0x100, 1, 23
        self.execute(machine, 'fpldnldbi')
        self.assertEqual(machine.fpu.fa, FpValue(0xbff0000000000000, 64))
        self.assertNotEqual(machine.fpu.fa.bits, 0x000000003ff00000)
        self.assertEqual(machine.A, 23)

    def test_data_movement_gate_disabled_leaves_both_stacks_unchanged(self):
        for name in T805_FPU_OPS - {'fptesterr'}:
            for t800 in (False, True):
                machine = Machine(include_t800_ops=t800)
                machine.A, machine.B, machine.C = 0x100, 22, 33
                before = machine.fpu.snapshot()
                with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
                    self.execute(machine, name)
                self.assertEqual(machine.fpu.snapshot(), before)
                self.assertEqual((machine.A, machine.B, machine.C),
                                 (0x100, 22, 33))

    def test_double_load_store_crosses_word_and_address_boundary(self):
        machine = self.machine()
        machine.mem.w32(0xfffffffc, 0x89abcdef)
        machine.mem.w32(0, 0x7ff01234)
        machine.A = 0xfffffffc
        self.execute(machine, 'fpldnldb')
        self.assertEqual(machine.fpu.fa, FpValue(0x7ff0123489abcdef, 64))
        machine.A = 0xfffffffc
        self.execute(machine, 'fpstnldb')
        self.assertEqual(machine._writes[-2:],
                         [(0xfffffffc, 0x89abcdef, 0x89abcdef),
                          (0, 0x7ff01234, 0x7ff01234)])

    def test_unaligned_fp_addresses_reject_before_state_or_memory_changes(self):
        for name in ('fpldnlsn', 'fpldnldb', 'fpldnlsni', 'fpldnldbi',
                     'fpstnlsn', 'fpstnldb'):
            with self.subTest(name=name):
                machine = self.machine()
                machine.A, machine.B, machine.C = 0x101, 1, 23
                machine.fpu.fa = FpValue(1, 64 if 'db' in name else 32)
                machine.fpu.rounding = 'negative'
                before = machine.fpu.snapshot()
                with self.assertRaisesRegex(NotImplementedError, 'unaligned FP'):
                    self.execute(machine, name)
                self.assertEqual(machine.fpu.snapshot(), before)
                self.assertEqual((machine.A, machine.B, machine.C), (0x101, 1, 23))
                self.assertEqual(machine._writes, [])
        # Double precision needs four-byte, rather than eight-byte alignment.
        machine = self.machine()
        machine.A = 0x104
        self.execute(machine, 'fpldnldb')
        machine.A = 0x104
        self.execute(machine, 'fpstnldb')

    def test_store_precision_mismatch_is_explicit_without_mutation(self):
        machine = self.machine()
        machine.A, machine.B, machine.C = 0x100, 22, 33
        before = machine.fpu.snapshot()
        with self.assertRaisesRegex(NotImplementedError, 'precision mismatch'):
            self.execute(machine, 'fpstnldb')
        self.assertEqual(machine.fpu.snapshot(), before)
        self.assertEqual((machine.A, machine.B, machine.C), (0x100, 22, 33))
        self.assertEqual(machine._writes, [])

    def test_full_fp_state_survives_reset_analyse_start(self):
        machine = self.machine()
        machine.fpu.fa = FpValue(0xfff8000000000001, 64)
        machine.fpu.fb = FpValue(0x80000000, 32)
        machine.fpu.fc = FpValue(1, 64)
        machine.fpu.rounding, machine.fp_error = 'negative', True
        before = machine.fpu.snapshot()
        for analyse in (False, True):
            machine.reset(analyse=analyse)
            self.assertEqual(machine.fpu.snapshot(), before)
            self.execute(machine, 'start')
            self.assertEqual(machine.fpu.snapshot(), before)

    def test_separate_versioned_fp_observation_preserves_cpu_trace(self):
        machine = self.machine(iptr=0x100)
        image = (encode_direct(F['ldc'], 6) +
                 encode_opr(SECONDARY['fpentry']) +
                 encode_opr(SECONDARY['fpldzerodb']) +
                 encode_direct(F['ldc'], 3))
        machine.mem.load(0x100, image)
        machine.run(4)
        self.assertEqual(len(machine.trace), 4)
        self.assertEqual([entry['commit'] for entry in machine.fp_trace], [1, 2])
        self.assertEqual([entry['rounding'] for entry in machine.fp_trace],
                         ['zero', 'nearest'])
        self.assertEqual(machine.fp_trace[1]['stack'][0],
                         {'bits': 0, 'precision': 64})
        self.assertEqual(machine.fp_trace[0]['version'], 1)
        self.assertEqual(machine.fp_trace[0]['wdesc'], machine.WdescReg)
        self.assertEqual(set(machine.trace[0]),
                         {'pc', 'fn', 'op', 'mnem', 'A', 'B', 'C', 'Wptr',
                          'Iptr', 'writes'})
        default = Machine(iptr=0x100)
        default.mem.load(0x100, encode_opr(SECONDARY['fptesterr']))
        default.run(1)
        self.assertEqual(default.fp_trace, [])

    def test_control_program_commits_once_per_instruction(self):
        machine = self.machine(iptr=0x100)
        image = (encode_direct(F['ldc'], 0x23) +
                 encode_opr(SECONDARY['fpentry']) +
                 encode_opr(SECONDARY['fpchkerror']) +
                 encode_opr(SECONDARY['fptesterr']) +
                 encode_opr(SECONDARY['testerr']))
        machine.mem.load(0x100, image)
        machine.run(5)
        self.assertEqual(len(machine.trace), 5)
        self.assertEqual([record['op'] for record in machine.trace],
                         [0x23, 0xab, 0x83, 0x9c, 0x29])
        self.assertEqual(machine.A, 0)
        self.assertFalse(machine.error)
        self.assertFalse(machine.fp_error)


if __name__ == '__main__':
    unittest.main()
