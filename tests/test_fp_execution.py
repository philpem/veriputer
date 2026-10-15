"""Architectural scalar FP execution and documented sequence contracts."""
import unittest

from fp_ops import int_to_fp
from fpu import FpValue
from golden import Machine
from tp_isa import SECONDARY, T805_FPENTRY_SELECTORS


class FpExecutionTests(unittest.TestCase):
    def machine(self):
        machine = Machine(include_t800_ops=True, include_t805_fpu=True)
        machine.fpu.fa = int_to_fp(3, 32)[0]
        machine.fpu.fb = int_to_fp(7, 32)[0]
        machine.fpu.fc = FpValue(0xfeedfacecafebeef, 64)
        machine.A, machine.B, machine.C = 0x80001000, 22, 33
        return machine

    def run_op(self, machine, name):
        machine._secondary(SECONDARY[name])

    def selector(self, machine, name):
        machine.A = T805_FPENTRY_SELECTORS[name]
        self.run_op(machine, 'fpentry')

    def test_binary_stack_and_sticky_error(self):
        for name, integer in [('fpadd', 10), ('fpsub', 4), ('fpmul', 21)]:
            machine = self.machine()
            tail = machine.fpu.fc
            before = machine.A, machine.B, machine.C
            machine.fpu.rounding = 'negative'
            machine.fp_error = True
            self.run_op(machine, name)
            self.assertEqual(machine.fpu.fa, int_to_fp(integer, 32)[0])
            self.assertEqual((machine.fpu.fb, machine.fpu.fc), (tail, tail))
            self.assertEqual((machine.A, machine.B, machine.C), before)
            self.assertEqual(machine.fpu.rounding, 'nearest')
            self.assertTrue(machine.fp_error)
            self.assertFalse(machine.error)

    def test_integer_loads_and_stores_pop_the_correct_stacks(self):
        for name, precision, expected in [('fpi32tor32', 32, -1),
                                          ('fpi32tor64', 64, -1),
                                          ('fpb32tor64', 64, 0xffffffff)]:
            machine = self.machine()
            old_fa, old_fb = machine.fpu.fa, machine.fpu.fb
            machine.wword(machine.A, 0xffffffff)
            self.run_op(machine, name)
            self.assertEqual(machine.fpu.fa, int_to_fp(expected, precision)[0])
            self.assertEqual((machine.fpu.fb, machine.fpu.fc), (old_fa, old_fb))
            self.assertEqual((machine.A, machine.B), (22, 33))
            machine.A = 0x80001004
            self.run_op(machine, 'fpstnli32')
            self.assertEqual(machine.rword(0x80001004), expected & 0xffffffff)
            self.assertEqual(machine.fpu.fa, old_fa)

    def test_integer_store_floors_negative_fraction_without_error(self):
        for precision in (32, 64):
            for mode in ('nearest', 'zero', 'positive', 'negative'):
                for previous in (False, True):
                    machine = self.machine()
                    machine.fpu.fa = FpValue((1 << (precision-1)) | 1, precision)
                    machine.fpu.error = previous
                    machine.fpu.rounding = mode
                    address = machine.A
                    self.run_op(machine, 'fpstnli32')
                    self.assertEqual(machine.rword(address), 0xffffffff)
                    self.assertEqual(machine.fpu.error, previous)
                    self.assertEqual(machine.fpu.rounding, 'nearest')

    def test_combined_loads_preserve_fb(self):
        for precision, suffix in [(32, 'sn'), (64, 'db')]:
            for operation, integer in [('add', 8), ('mul', 15)]:
                machine = self.machine()
                machine.fpu.fa = int_to_fp(3, precision)[0]
                before = machine.fpu.fb, machine.fpu.fc
                bits = int_to_fp(5, precision)[0].bits
                machine.wword(machine.A, bits & 0xffffffff)
                if precision == 64:
                    machine.wword(machine.A+4, bits >> 32)
                self.run_op(machine, 'fpldnl'+operation+suffix)
                self.assertEqual(machine.fpu.fa, int_to_fp(integer, precision)[0])
                self.assertEqual((machine.fpu.fb, machine.fpu.fc), (before[0], before[0]))
                self.assertEqual((machine.A, machine.B), (22, 33))

    def test_numeric_selectors_and_rounding_scope(self):
        machine = self.machine()
        before = machine.fpu.fb, machine.fpu.fc
        self.selector(machine, 'fpumulby2')
        self.assertEqual(machine.fpu.fa, int_to_fp(6, 32)[0])
        self.assertEqual((machine.fpu.fb, machine.fpu.fc), before)
        self.assertEqual((machine.A, machine.B), (22, 33))
        self.selector(machine, 'fpur32tor64')
        self.assertEqual(machine.fpu.fa, int_to_fp(6, 64)[0])
        self.selector(machine, 'fpur64tor32')
        self.assertEqual(machine.fpu.fa, int_to_fp(6, 32)[0])
        machine.A = 0xffff
        with self.assertRaises(NotImplementedError):
            self.run_op(machine, 'fpentry')

    def test_sqrt_sequence_and_malformed_sequences(self):
        for precision, steps in [(32, 2), (64, 5)]:
            machine = self.machine()
            machine.fpu.fa = int_to_fp(81, precision)[0]
            self.selector(machine, 'fpusqrtfirst')
            self.assertEqual(machine.fpu.sqrt_state['operand'], int_to_fp(81, precision)[0])
            machine.fpu.rounding = 'positive'
            for _ in range(steps):
                self.selector(machine, 'fpusqrtstep')
                self.assertEqual(machine.fpu.rounding, 'nearest')
            self.selector(machine, 'fpusqrtlast')
            self.assertEqual(machine.fpu.fa, int_to_fp(9, precision)[0])
            self.assertIsNone(machine.fpu.sqrt_state)
            with self.assertRaises(NotImplementedError):
                self.selector(machine, 'fpusqrtstep')
            self.selector(machine, 'fpusqrtfirst')
            with self.assertRaises(NotImplementedError):
                self.selector(machine, 'fpusqrtlast')

    def test_remainder_completes_at_first(self):
        machine = self.machine()
        machine.fpu.fa = int_to_fp(4, 32)[0]
        machine.fpu.fb = int_to_fp(7, 32)[0]
        self.run_op(machine, 'fpremfirst')
        self.assertEqual(machine.fpu.fa, int_to_fp(-1, 32)[0])
        self.assertEqual(machine.fpu.fb, int_to_fp(2, 32)[0])
        self.assertEqual((machine.A, machine.B), (1, 0x80001000))
        with self.assertRaises(NotImplementedError):
            self.run_op(machine, 'fpremstep')

    def test_large_remainder_keeps_inputs_until_step(self):
        machine = self.machine()
        machine.fpu.fa = int_to_fp(3, 64)[0]
        machine.fpu.fb = int_to_fp(1 << 70, 64)[0]
        before = machine.fpu.fa, machine.fpu.fb, machine.fpu.fc
        self.run_op(machine, 'fpremfirst')
        self.assertEqual(machine.A, 0)
        self.assertIsNotNone(machine.fpu.remainder_state)
        self.assertEqual((machine.fpu.fa, machine.fpu.fb, machine.fpu.fc), before)
        self.run_op(machine, 'fpremstep')
        self.assertEqual(machine.A, 1)
        self.assertEqual(machine.fpu.fa, int_to_fp(1, 64)[0])
        self.assertIsNone(machine.fpu.remainder_state)

    def test_domains_and_gates(self):
        machine = self.machine()
        machine.fpu.fb = int_to_fp(2, 64)[0]
        with self.assertRaises(NotImplementedError):
            self.run_op(machine, 'fpadd')
        machine.A |= 1
        with self.assertRaises(NotImplementedError):
            self.run_op(machine, 'fpi32tor32')
        for name in ('fpadd', 'fpint', 'fpi32tor32', 'fpstnli32', 'fpentry'):
            with self.assertRaises(NotImplementedError):
                self.run_op(Machine(), name)
        with self.assertRaises(ValueError):
            Machine(include_t805_fpu=True)


if __name__ == '__main__':
    unittest.main()
