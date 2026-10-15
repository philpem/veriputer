"""Original exact arithmetic vectors, independent of external TVS downloads."""
import unittest

from fp_ieee import _format
from fp_ops import binary, int_to_fp, remainder, truncate, unary
from fpu import FpValue


MODES = ('nearest', 'zero', 'positive', 'negative')


class FpOpsTests(unittest.TestCase):
    def number(self, integer, precision):
        value, error = int_to_fp(integer, precision)
        self.assertFalse(error)
        return value

    def test_exact_arithmetic_and_remainder_ties(self):
        for precision in (32, 64):
            for mode in MODES:
                a, b = self.number(17, precision), self.number(5, precision)
                for op, answer in [('add', 22), ('sub', 12), ('mul', 85)]:
                    self.assertEqual(binary(op, a, b, mode),
                                     (self.number(answer, precision), False))
                self.assertEqual(binary('div', self.number(85, precision), b, mode),
                                 (a, False))
                for dividend, expected, quotient in [(7, -1, 2), (5, 1, 1),
                                                     (6, -2, 2), (10, 2, 2),
                                                     (-6, 2, -2)]:
                    value, q = remainder(self.number(dividend, precision),
                                         self.number(4, precision))
                    self.assertEqual((value, q), (self.number(expected, precision), quotient))

    def test_integer_rounding_halfway_and_precision_boundary(self):
        for precision in (32, 64):
            width, _, bias = _format(precision)
            half = FpValue((bias-1) << width, precision)
            for mode, expected in zip(MODES, (0, 0, 1, 0)):
                rounded, error = unary('int', half, mode)
                self.assertEqual(rounded, self.number(expected, precision))
                self.assertFalse(error)
            # 2**p+1 lies exactly halfway between adjacent encodings.
            integer = (1 << (width+1)) + 1
            for mode in MODES:
                rounded, error = int_to_fp(integer, precision, mode)
                self.assertFalse(error)
                self.assertEqual(truncate(rounded), integer + (1 if mode == 'positive' else -1))

    def test_signed_zero_cancellation(self):
        for precision in (32, 64):
            one = self.number(1, precision)
            positive, negative = FpValue(0, precision), FpValue(1 << (precision-1), precision)
            for mode in MODES:
                expected = negative if mode == 'negative' else positive
                self.assertEqual(binary('sub', one, one, mode), (expected, False))
                self.assertEqual(binary('mul', negative, one, mode), (negative, False))
                self.assertEqual(unary('sqrt', negative, mode), (negative, False))

    def test_sqrt_exact_and_directed_irrational(self):
        for precision in (32, 64):
            for mode in MODES:
                self.assertEqual(unary('sqrt', self.number(81, precision), mode),
                                 (self.number(9, precision), False))
            two = self.number(2, precision)
            low, _ = unary('sqrt', two, 'zero')
            high, _ = unary('sqrt', two, 'positive')
            near, _ = unary('sqrt', two, 'nearest')
            self.assertEqual(high.bits, low.bits+1)
            self.assertIn(near, (low, high))
            # Squaring the directed bounds must bracket 2 exactly.
            from fp_ops import _ratio
            ln, ld = _ratio(low)
            hn, hd = _ratio(high)
            self.assertLess(ln*ln, 2*ld*ld)
            self.assertGreater(hn*hn, 2*hd*hd)

    def test_range_and_nonfinite_conventions(self):
        for precision in (32, 64):
            width, expwidth, _ = _format(precision)
            inf = FpValue(((1 << expwidth)-1) << width, precision)
            nan = FpValue(inf.bits | 37, precision)
            for value in (inf, nan):
                self.assertEqual(truncate(value), 0)
                for op in ('int', 'rtoi32', 'chki32', 'chki64'):
                    self.assertEqual(unary(op, value), (value, True))
            for target in (32, 64):
                low = self.number(-(1 << (target-1)), precision)
                high = self.number(1 << (target-1), precision)
                self.assertFalse(unary('chki'+str(target), low)[1])
                self.assertTrue(unary('chki'+str(target), high)[1])

    def test_integer_range_checks_adjacent_boundaries_and_fractional_extension(self):
        # For integral operands these are exactly the specified signed
        # ranges. DB values just below 2**31 are fractional, and exercise
        # the separately qualified half-open compatibility extension.
        encodings = {
            (32, 32): (0x4f000000, 0xcf000000),
            (64, 32): (0x41e0000000000000, 0xc1e0000000000000),
            (32, 64): (0x5f000000, 0xdf000000),
            (64, 64): (0x43e0000000000000, 0xc3e0000000000000),
        }
        for (precision, integer_width), (positive_limit, negative_limit) in encodings.items():
            for mode in MODES:
                for bits, error in ((positive_limit-1, False), (positive_limit, True),
                                    (negative_limit, False), (negative_limit+1, True)):
                    value = FpValue(bits, precision)
                    self.assertEqual(unary('chki'+str(integer_width), value, mode),
                                     (value, error))
        # MaxINT32 + 1/4 is below 2**31 and is accepted independently of
        # rounding mode; -2**31 - 1/2 is rejected (not truncation to zero).
        for mode in MODES:
            for bits, error in ((0x41dfffffffd00000, False),
                                (0xc1e0000000100000, True)):
                value = FpValue(bits, 64)
                self.assertEqual(unary('chki32', value, mode), (value, error))

    def test_nan_payload_and_sign_rules(self):
        for precision in (32, 64):
            width, expwidth, _ = _format(precision)
            base = ((1 << expwidth)-1) << width
            sign = 1 << (precision-1)
            left, right = FpValue(base | sign | 41, precision), FpValue(base | 41, precision)
            self.assertEqual(binary('add', left, right), (left, True))
            self.assertEqual(binary('sub', left, right), (left, True))
            self.assertEqual(binary('sub', left, left), (left, True))
            self.assertEqual(binary('mul', left, right), (left, True))
            larger = FpValue(base | 43, precision)
            self.assertEqual(binary('sub', left, larger),
                             (FpValue(larger.bits | sign, precision), True))

    def test_distinct_invalid_results_and_truncation(self):
        for precision in (32, 64):
            width, expwidth, bias = _format(precision)
            base = ((1 << expwidth)-1) << width
            inf = FpValue(base, precision)
            negative_inf = FpValue(base | 1 << (precision-1), precision)
            zero = self.number(0, precision)
            for op, left, right, payload_shift in (
                    ('add', inf, negative_inf, 4), ('mul', zero, inf, 3),
                    ('div', zero, zero, 1), ('div', inf, inf, 2),
                    ('rem', inf, zero, 9), ('rem', zero, zero, 10)):
                for mode in MODES:
                    self.assertEqual(binary(op, left, right, mode),
                                     (FpValue(base | 1 << (width-payload_shift), precision), True))
            self.assertEqual(unary('sqrt', self.number(-1, precision)),
                             (FpValue(base | 1 << (width-5), precision), True))
            # Silicon store convention: -13/8 floors to -2.
            fraction = FpValue((1 << (precision-1)) | (bias << width) |
                               (5 << (width-3)), precision)
            self.assertEqual(truncate(fraction), -2)
        narrowed, error = unary('r64tor32', FpValue(0xfff0000000000001, 64))
        self.assertEqual((narrowed, error), (FpValue(0x7f820000, 32), True))

    def test_noround_keeps_extra_significand_until_next_arithmetic(self):
        # 1 + 2**-24 + 2**-30 is just above an SN rounding midpoint.
        original = FpValue((1023 << 52) | (1 << 28) | (1 << 22), 64)
        retained, error = unary('noround', original)
        self.assertFalse(error)
        self.assertEqual(retained.bits, 0x3f800000)
        self.assertEqual(retained.snapshot(), {'bits': 0x3f800000, 'precision': 32})
        self.assertEqual(retained.extended_bits, original.bits)
        for mode in MODES:
            rounded, error = binary('add', retained, FpValue(0, 32), mode)
            expected = 0x3f800001 if mode in ('nearest', 'positive') else 0x3f800000
            self.assertEqual(rounded.bits, expected)
            self.assertFalse(error)
            self.assertIsNone(rounded.extended_bits)
        # The source's exponent is rebased while the 53-bit significand stays.
        large = FpValue((1055 << 52) | 37, 64)
        rebased, _ = unary('noround', large)
        self.assertEqual(rebased.extended_bits, large.bits)

    def test_scaling_overflow_underflow_and_conversion(self):
        for precision in (32, 64):
            width, expwidth, _ = _format(precision)
            largest = FpValue((((1 << expwidth)-1) << width)-1, precision)
            for mode in MODES:
                self.assertTrue(unary('mulby2', largest, mode)[1])
                # Underflow/inexact are deliberately absent from FP_Error.
                self.assertFalse(unary('divby2', FpValue(1, precision), mode)[1])
            for integer in (-123, 0, 77):
                self.assertEqual(unary('expinc32', self.number(integer, precision)),
                                 (self.number(integer << 32, precision), False))
        single = self.number(-123, 32)
        double, error = unary('r32tor64', single)
        self.assertFalse(error)
        self.assertEqual(unary('r64tor32', double), (single, False))
        no_round, error = unary('noround', double)
        self.assertFalse(error)
        self.assertEqual(no_round.bits, single.bits)
        self.assertEqual(no_round.extended_bits, double.bits)


if __name__ == '__main__':
    unittest.main()
