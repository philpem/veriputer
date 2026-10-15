"""Integer/Fraction checks of IEEE packing, independent of host FP."""
from fractions import Fraction
import random
import unittest

from fp_ieee import decode, kind, round_ratio


def power_two(exponent):
    return Fraction(1 << exponent) if exponent >= 0 else Fraction(1, 1 << -exponent)


def magnitude(bits, precision):
    # Keep the test's interpretation independent of decode().
    width, bias = (23, 127) if precision == 32 else (52, 1023)
    exponent, fraction = divmod(bits, 1 << width)
    if exponent:
        return ((1 << width) + fraction) * power_two(exponent - bias - width)
    return fraction * power_two(1 - bias - width)


def reference_round(sign, numerator, denominator, exponent2, precision, mode):
    """Search the ordered finite encodings, then select adjacent endpoints."""
    width, bias = (23, 127) if precision == 32 else (52, 1023)
    infinity = ((1 << (precision - width - 1)) - 1) << width
    maximum = infinity - 1
    exact = Fraction(numerator, denominator) * power_two(exponent2)
    low, high = 0, maximum
    while low < high:
        middle = (low + high + 1) // 2
        if magnitude(middle, precision) <= exact:
            low = middle
        else:
            high = middle - 1
    lower = magnitude(low, precision)
    away = (mode == 'positive' and not sign) or (mode == 'negative' and sign)
    if exact == lower:
        result = low
    elif mode != 'nearest':
        result = low + int(away)
    else:
        upper = (magnitude(low + 1, precision) if low != maximum
                 else power_two(bias + 1))
        midpoint = (lower + upper) / 2
        result = low + int(exact > midpoint or (exact == midpoint and low & 1))
    inexact = result == infinity or magnitude(result, precision) != exact
    if mode == 'nearest':
        overflow = exact >= (magnitude(maximum, precision) + power_two(bias + 1)) / 2
    elif away:
        overflow = exact > magnitude(maximum, precision)
    else:
        overflow = exact >= power_two(bias + 1)
    underflow = inexact and result < 1 << width
    return (result | (sign << (precision - 1)), overflow, underflow, inexact)


class IeeeEncodingTests(unittest.TestCase):
    def test_classification_and_decode(self):
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            infinity = ((1 << (precision - width - 1)) - 1) << width
            for sign in (0, 1):
                sign_bits = sign << (precision - 1)
                for bits, expected in ((0, 'zero'), (1, 'finite'),
                                       (1 << width, 'finite'),
                                       (infinity - 1, 'finite'),
                                       (infinity, 'infinity'),
                                       (infinity + 1, 'nan')):
                    self.assertEqual(kind(sign_bits | bits, precision), expected)
                    if expected in ('zero', 'finite'):
                        decoded_sign, sig, exp = decode(sign_bits | bits, precision)
                        self.assertEqual(decoded_sign, sign)
                        self.assertEqual(sig * power_two(exp), magnitude(bits, precision))
                    else:
                        with self.assertRaises(ValueError):
                            decode(sign_bits | bits, precision)

    def test_known_boundaries(self):
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            tiny_exponent = 1 - bias - width
            self.assertEqual(round_ratio(1, 0, 1, 0, precision),
                             (1 << (precision - 1), False, False, False))
            self.assertEqual(round_ratio(0, 1, 1, tiny_exponent, precision),
                             (1, False, False, False))
            self.assertEqual(round_ratio(0, 1, 1, tiny_exponent - 1, precision),
                             (0, False, True, True))
            self.assertEqual(round_ratio(0, 3, 1, tiny_exponent - 1, precision),
                             (2, False, True, True))
            # A tiny value rounds upward into the minimum normal: no
            # underflow when tininess is detected after rounding.
            self.assertEqual(round_ratio(0, (1 << (width + 1)) - 1, 1,
                                         tiny_exponent - 1, precision),
                             (1 << width, False, False, True))

    def test_against_fraction_search(self):
        random_source = random.Random(805)
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            samples = [(1, 3, 0), (0, 1, 0)]
            # Halfway cases around zero, the subnormal/normal boundary,
            # one, and maximum finite; include values either side of ties.
            for exponent in (1 - bias - width, -width, bias - width):
                for numerator in (1, 3, (1 << (width + 1)) - 1,
                                  (1 << (width + 2)) - 1):
                    for delta in (-1, 0, 1):
                        samples.append((4 * numerator + delta, 8, exponent))
            samples.extend((random_source.getrandbits(80) + 1,
                            random_source.getrandbits(80) + 1,
                            random_source.randint(-bias - width - 12, bias + 12))
                           for _ in range(80))
            for numerator, denominator, exponent in samples:
                for sign in (0, 1):
                    for mode in ('nearest', 'zero', 'positive', 'negative'):
                        with self.subTest(precision=precision, sign=sign, mode=mode,
                                          n=numerator, d=denominator, exp=exponent):
                            self.assertEqual(
                                round_ratio(sign, numerator, denominator, exponent,
                                            precision, mode),
                                reference_round(sign, numerator, denominator, exponent,
                                                precision, mode))

    def test_invalid_inputs(self):
        for bits, precision in ((-1, 32), (1 << 32, 32), (0, 16)):
            with self.assertRaises(ValueError):
                kind(bits, precision)
        for arguments in ((2, 1, 1, 0, 32, 'nearest'),
                          (0, -1, 1, 0, 32, 'nearest'),
                          (0, 1, 0, 0, 32, 'nearest'),
                          (0, 1, 1, 0, 32, 'unknown')):
            with self.assertRaises(ValueError):
                round_ratio(*arguments)


if __name__ == '__main__':
    unittest.main()
