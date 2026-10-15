"""Initial T805 FPU control semantics; arithmetic remains unimplemented.

Reference outcomes: ACWG pp.150,157 and IMS T805 section12.6/table12.26.
These are pure golden checks; matching RTL integration is tested separately.
"""
import unittest

from golden import Machine
from tp_isa import F, SECONDARY, T805_EXCLUDED_OPS, encode_direct, encode_opr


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
        for selector in (0, 0x22, 0xffffffff):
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

    def test_future_fp_arithmetic_remains_unsupported(self):
        with self.assertRaises(NotImplementedError):
            self.machine()._secondary(0x87)  # fpadd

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
