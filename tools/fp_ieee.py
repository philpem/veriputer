"""Exact binary32/binary64 encoding primitives for the clean-room FP model.

The abstraction follows INMOS, *Transputer instruction set: A compiler
writer's guide*, Appendix G (IEEE unpack, round and pack operations). All
arithmetic here uses integers; no host floating-point result is an oracle.
Exception flags describe IEEE rounding, not the T805's architectural Error
flag policy. Tininess is detected after rounding.
"""


def _format(precision):
    """Return fraction width, exponent width and bias."""
    if precision == 32:
        return 23, 8, 127
    if precision == 64:
        return 52, 11, 1023
    raise ValueError('FP precision must be 32 or 64')


def _fields(bits, precision):
    fraction_width, exponent_width, bias = _format(precision)
    if not isinstance(bits, int) or not 0 <= bits < 1 << precision:
        raise ValueError('FP encoding does not fit its precision')
    return (bits >> (precision - 1),
            (bits >> fraction_width) & ((1 << exponent_width) - 1),
            bits & ((1 << fraction_width) - 1),
            fraction_width, exponent_width, bias)


def kind(bits, precision):
    """Classify a raw encoding as zero, finite, infinity or nan."""
    _, exponent, fraction, _, exponent_width, _ = _fields(bits, precision)
    if exponent == (1 << exponent_width) - 1:
        return 'nan' if fraction else 'infinity'
    if exponent == 0 and fraction == 0:
        return 'zero'
    return 'finite'


def decode(bits, precision):
    """Return (sign, unsigned significand, exponent2) for a finite value.

    The exact value is (-1)**sign * significand * 2**exponent2.
    Signed zero retains its sign, with a zero significand. Nonfinite
    encodings raise ValueError rather than inventing a numeric magnitude.
    """
    sign, exponent, fraction, width, exponent_width, bias = _fields(
        bits, precision)
    if exponent == (1 << exponent_width) - 1:
        raise ValueError('Cannot decode a nonfinite FP encoding')
    if exponent == 0:
        return sign, fraction, 1 - bias - width
    return sign, (1 << width) | fraction, exponent - bias - width


def round_ratio(sign, numerator, denominator, exponent2, precision,
                mode='nearest'):
    """Round (-1)**sign * numerator/denominator * 2**exponent2.

    Return (bits, overflow, underflow, inexact). Modes are nearest
    (ties to even), zero, positive, and negative. Exact subnormals do not
    raise underflow. Zero retains the supplied sign in every mode.
    """
    width, exponent_width, bias = _format(precision)
    if sign not in (0, 1):
        raise ValueError('FP sign must be 0 or 1')
    if (not isinstance(numerator, int) or numerator < 0 or
            not isinstance(denominator, int) or denominator <= 0 or
            not isinstance(exponent2, int)):
        raise ValueError('Expected nonnegative integer ratio and integer exponent')
    if mode not in ('nearest', 'zero', 'positive', 'negative'):
        raise ValueError('Unknown FP rounding mode')
    sign_bits = int(sign) << (precision - 1)
    if numerator == 0:
        return sign_bits, False, False, False

    # Find the leading binary exponent of the exact ratio. Bit lengths
    # supply an estimate at most one too high; compare integers to fix it.
    ratio_exponent = numerator.bit_length() - denominator.bit_length()
    if ratio_exponent >= 0:
        below = numerator < denominator << ratio_exponent
    else:
        below = numerator << -ratio_exponent < denominator
    leading_exponent = ratio_exponent - int(below) + exponent2
    minimum_exponent = 1 - bias
    maximum_exponent = bias
    quantum = max(leading_exponent, minimum_exponent) - width
    shift = exponent2 - quantum
    scaled_numerator = numerator << max(shift, 0)
    scaled_denominator = denominator << max(-shift, 0)
    significand, remainder = divmod(scaled_numerator, scaled_denominator)
    inexact = remainder != 0
    increment = False
    if mode == 'nearest':
        twice_remainder = remainder * 2
        increment = (twice_remainder > scaled_denominator or
                     (twice_remainder == scaled_denominator and
                      significand & 1))
    elif inexact:
        increment = ((mode == 'positive' and sign == 0) or
                     (mode == 'negative' and sign == 1))
    significand += int(increment)
    if significand >= 1 << (width + 1):
        significand >>= 1
        quantum += 1

    rounded_exponent = quantum + width
    if rounded_exponent > maximum_exponent:
        infinity = (mode == 'nearest' or
                    (mode == 'positive' and sign == 0) or
                    (mode == 'negative' and sign == 1))
        exponent_mask = ((1 << exponent_width) - 1) << width
        magnitude = exponent_mask if infinity else exponent_mask - 1
        return sign_bits | magnitude, True, False, True

    if significand < 1 << width:
        return sign_bits | significand, False, inexact, inexact
    exponent_field = rounded_exponent + bias
    bits = sign_bits | (exponent_field << width) | (significand - (1 << width))
    return bits, False, False, inexact
