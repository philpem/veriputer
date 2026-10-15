"""Raw FP predicates: ACWG sections 7.6/7.7 and Appendix G, page 158.

Ordinary comparisons include NaN payloads; IEEE unordered comparisons need
fpordered explicitly. Expected results below are independent of host floats.
"""
import unittest
from itertools import product

from fpu import FpValue, compare
from golden import Machine
from tp_isa import SECONDARY
from tests.core_edge_utils import BaseCoreRtl, run_sim
from tests import test_fpu_stack_rtl as stack_fixtures
from tests.test_fpu_stack_rtl import BASE, DATA, INITIALISE, seed


# left is FB and right is FA. Equality and greater-than are explicit outcomes.
CASES = {
    32: [(0, 0x80000000, 1, 0, False),
         (0x80000000, 0, 1, 0, False),
         (1, 0, 0, 1, False),
         (0xbf800000, 0xc0000000, 0, 1, False),
         (0x7f800000, 0x7f7fffff, 0, 1, True),
         (0xff800000, 0xff800000, 1, 0, True),
         (0x7f800001, 0x7f800001, 1, 0, True),
         (0x7fc00002, 0x7fc00001, 0, 1, True),
         (0xff800001, 0xffc00001, 0, 1, True),
         (0xffc00001, 0, 0, 0, True)],
    64: [(0, 0x8000000000000000, 1, 0, False),
         (0x8000000000000000, 0, 1, 0, False),
         (1, 0, 0, 1, False),
         (0xbff0000000000000, 0xc000000000000000, 0, 1, False),
         (0x7ff0000000000000, 0x7fefffffffffffff, 0, 1, True),
         (0xfff0000000000000, 0xfff0000000000000, 1, 0, True),
         (0x7ff0000000000001, 0x7ff0000000000001, 1, 0, True),
         (0x7ff8000000000002, 0x7ff8000000000001, 0, 1, True),
         (0xfff0000000000001, 0xfff8000000000001, 0, 1, True),
         (0xfff8000000000001, 0, 0, 0, True)]}

CLASSES = {
    32: [(0, 0, 0), (0x80000000, 0, 0), (1, 0, 0),
         (0x7f800000, 0, 1), (0xff800000, 0, 1),
         (0x7f800001, 1, 1), (0xffc12345, 1, 1)],
    64: [(0, 0, 0), (0x8000000000000000, 0, 0), (1, 0, 0),
         (0x7ff0000000000000, 0, 1), (0xfff0000000000000, 0, 1),
         (0x7ff0000000000001, 1, 1), (0xfff8123456789abc, 1, 1)]}


class TestFpPredicatesGolden(unittest.TestCase):
    def machine(self):
        machine = Machine(include_t800_ops=True, include_t805_fpu=True)
        machine.fpu.fa = FpValue(0, 32)
        machine.fpu.fb = FpValue(0, 32)
        machine.fpu.fc = FpValue(0x123456789abcdef0, 64)
        machine.fp_error = False
        machine.fpu.rounding = 'nearest'
        return machine

    def test_ordinary_comparison_results_stack_and_sticky_error(self):
        for precision, cases in CASES.items():
            for left, right, equal, greater, error in cases:
                for name, expected in [('fpeq', equal), ('fpgt', greater)]:
                    for previous in (False, True):
                        with self.subTest(precision=precision, name=name,
                                          left=hex(left), right=hex(right), previous=previous):
                            machine = self.machine()
                            machine.fpu.fa = FpValue(right, precision)
                            machine.fpu.fb = FpValue(left, precision)
                            tail = machine.fpu.fc
                            machine.A, machine.B, machine.C = 11, 22, 33
                            machine.fp_error = previous
                            machine.error = True
                            machine.fpu.rounding = 'negative'
                            machine._secondary(SECONDARY[name])
                            self.assertEqual((machine.A, machine.B, machine.C),
                                             (expected, 11, 22))
                            self.assertEqual(machine.fpu.fa, tail)
                            self.assertEqual(machine.fp_error, previous or error)
                            self.assertTrue(machine.error)
                            self.assertEqual(machine.fpu.rounding, 'nearest')

    def test_classification_mixed_tags_preserves_payloads_and_errors(self):
        for precision, cases in CLASSES.items():
            for bits, nan, nonfinite in cases:
                for other_nan in (False, True):
                    for previous in (False, True):
                        machine = self.machine()
                        machine.fpu.fa = FpValue(bits, precision)
                        other = 64 if precision == 32 else 32
                        machine.fpu.fb = FpValue(
                            (0x7ff0000000000001 if other == 64 else 0x7f800001)
                            if other_nan else 0, other)
                        before = machine.fpu.snapshot()['stack']
                        for name, expected in [('fpnan', nan),
                                               ('fpnotfinite', nonfinite),
                                               ('fpordered', int(not (nan or other_nan)))]:
                            with self.subTest(precision=precision, bits=hex(bits), name=name,
                                              other_nan=other_nan, previous=previous):
                                machine.A, machine.B, machine.C = 11, 22, 33
                                machine.fp_error = previous
                                machine.error = True
                                machine.fpu.rounding = 'positive'
                                machine._secondary(SECONDARY[name])
                                self.assertEqual((machine.A, machine.B, machine.C),
                                                 (expected, 11, 22))
                                self.assertEqual(machine.fpu.snapshot()['stack'], before)
                                self.assertEqual(machine.fp_error, previous)
                                self.assertTrue(machine.error)
                                self.assertEqual(machine.fpu.rounding, 'nearest')

    def test_gate_and_comparison_precision_reject_before_mutation(self):
        for name in ('fpeq', 'fpgt', 'fpordered', 'fpnan', 'fpnotfinite'):
            machine = Machine()
            machine.A, machine.B, machine.C = 11, 22, 33
            before = machine.fpu.snapshot()
            with self.assertRaisesRegex(NotImplementedError, 'INCLUDE_T805_FPU'):
                machine._secondary(SECONDARY[name])
            self.assertEqual(machine.fpu.snapshot(), before)
            self.assertEqual((machine.A, machine.B, machine.C), (11, 22, 33))
        for name in ('fpeq', 'fpgt'):
            machine = self.machine()
            machine.fpu.fa = FpValue(0, 64)
            machine.A, machine.B, machine.C = 11, 22, 33
            machine.fpu.rounding = 'negative'
            before = machine.fpu.snapshot()
            with self.assertRaisesRegex(NotImplementedError, 'precision mismatch'):
                machine._secondary(SECONDARY[name])
            self.assertEqual(machine.fpu.snapshot(), before)
            self.assertEqual((machine.A, machine.B, machine.C), (11, 22, 33))
            with self.assertRaisesRegex(NotImplementedError, 'precision mismatch'):
                compare(FpValue(0, 32), FpValue(0, 64))


def load_value(bits, precision, address):
    words = [bits & 0xffffffff]
    if precision == 64:
        words.append(bits >> 32)
    suffix = 'sn' if precision == 32 else 'db'
    return seed(address, *words) + f'ldc {address}\nfpldnl{suffix}\n'


class TestFpPredicatesRtl(BaseCoreRtl):
    # Reuse the full CPU/write-channel and raw FP frame comparison helper,
    # without inheriting and rerunning the movement test methods.
    run_fp = stack_fixtures.TestFpuStackRtl.run_fp

    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def test_ordinary_comparisons_at_cpu_commit(self):
        for precision, cases in CASES.items():
            for left, right, equal, greater, error in cases:
                for name, expected in [('fpeq', equal), ('fpgt', greater)]:
                    with self.subTest(precision=precision, name=name,
                                      left=hex(left), right=hex(right)):
                        body = load_value(0x123456789abcdef0, 64, DATA)
                        body += load_value(left, precision, DATA+8)
                        body += load_value(right, precision, DATA+16)
                        body += ('ldc 5\nfpentry\nldc 33\nldc 22\nldc 11\n'
                                 f'predicate: {name}\n')
                        cpu, fp, labels = self.run_fp(body, initial=INITIALISE)
                        result = next(r for r in cpu if r['pc'] == BASE+labels['predicate'])
                        self.assertEqual((result['A'], result['B'], result['C']),
                                         (expected, 11, 22))
                        self.assertEqual(fp[-1]['stack'][0],
                                         {'bits': 0x123456789abcdef0, 'precision': 64})
                        self.assertEqual(fp[-1]['error'], error)
                        self.assertEqual(fp[-1]['rounding'], 'nearest')

    def test_classification_preserves_mixed_stack_and_sticky_error(self):
        for precision, cases in CLASSES.items():
            for bits, nan, nonfinite in cases:
                for previous, other_nan in product((False, True), repeat=2):
                    with self.subTest(precision=precision, bits=hex(bits),
                                      previous=previous, other_nan=other_nan):
                        other = 64 if precision == 32 else 32
                        # FB has the opposite precision, with a zero or sNaN.
                        # ORDERED must inspect both operands; unary predicates
                        # must inspect FA only.
                        other_bits = ((0x7ff0000000000001 if other == 64 else 0x7f800001)
                                      if other_nan else 0)
                        body = load_value(other_bits, other, DATA)
                        body += load_value(bits, precision, DATA+8)
                        if previous:
                            body += 'ldc 0x23\nfpentry\n'
                        for name in ('fpnan', 'fpnotfinite', 'fpordered'):
                            body += ('ldc 4\nfpentry\nldc 33\nldc 22\nldc 11\n'
                                     f'{name}_result: {name}\n')
                        cpu, fp, labels = self.run_fp(body)
                        predicates = [r for r in fp if r['op'] in (0x91, 0x92, 0x93)]
                        self.assertEqual(len(predicates), 3)
                        for name, expected, frame in zip(
                                ('fpnan', 'fpnotfinite', 'fpordered'),
                                (nan, nonfinite, int(not (nan or other_nan))), predicates):
                            result = next(r for r in cpu
                                          if r['pc'] == BASE+labels[name+'_result'])
                            self.assertEqual((result['A'], result['B'], result['C']),
                                             (expected, 11, 22))
                            self.assertEqual(frame['stack'], predicates[0]['stack'])
                            self.assertEqual(frame['stack'][:2],
                                             [{'bits': bits, 'precision': precision},
                                              {'bits': other_bits, 'precision': other}])
                            self.assertEqual(frame['error'], previous)
                            self.assertEqual(frame['rounding'], 'nearest')
