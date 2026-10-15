"""Exact scalar T805 arithmetic, separated from architectural stack effects.

ACWG chapter 7 and Appendix G define the numeric operations. The specific
invalid NaNs, propagated NaN signs, floor integer-store/nonfinite zero, and raw
noround extension are T805G TVS observed conventions, not general IEEE rules.
Returned errors are new causes; the instruction layer preserves sticky state.
"""
from math import isqrt

from fp_ieee import _fields, _format, decode, kind, round_ratio
from fpu import FpValue


def _sign(value):
    return value.bits >> (value.precision - 1)


def _make(sign, precision, infinity=False, payload=0):
    width, exponent, _ = _format(precision)
    return FpValue((sign << (precision-1)) |
                   ((((1 << exponent)-1) << width) if infinity or payload else 0) |
                   payload, precision)


def _invalid(precision, code):
    # T805G: add=1/16, mul=1/8, inf/inf=1/4, 0/0=1/2,
    # sqrt=1/32, narrowing=1/64; remainder infinite dividend=1/512,
    # zero divisor=1/1024 of the fraction scale.
    width, _, _ = _format(precision)
    return _make(0, precision, payload=1 << (width-code)), True


def _decode(value):
    """Decode the full internal significand retained by fpunoround."""
    if value.extended_bits is not None:
        return decode(value.extended_bits, 64)
    return decode(value.bits, value.precision)


def _ratio(value):
    sign, sig, exponent = _decode(value)
    return ((-sig if sign else sig) << max(exponent, 0),
            1 << max(-exponent, 0))


def _round(numerator, denominator, precision, mode, zero_sign=0):
    bits, overflow, _, _ = round_ratio(int(numerator < 0) if numerator else zero_sign,
                                      abs(numerator), denominator, 0, precision, mode)
    return FpValue(bits, precision), overflow


def _integer(numerator, denominator, mode):
    sign = int(numerator < 0)
    q, r = divmod(abs(numerator), denominator)
    if mode == 'nearest':
        q += int(2*r > denominator or (2*r == denominator and q & 1))
    elif mode == 'positive':
        q += int(bool(r) and not sign)
    elif mode == 'negative':
        q += int(bool(r) and sign)
    elif mode != 'zero':
        raise ValueError('Unknown FP rounding mode')
    return -q if sign else q


def truncate(value):
    """Return the observed store integer: floor finite values, nonfinite zero.

    ACWG p62 and the p159 erratum describe TRUNC, but T805G fpstnli32
    packets 0..127 in both precisions and all five supplied rounding
    variants agree with floor, including negative subnormals mapping to
    -1. This silicon compatibility convention differs from truncation
    toward zero. Nonfinite operands store zero without raising FP_Error.
    The instruction layer stores the low 32 bits and preserves FP_Error.
    """
    if value.not_finite:
        return 0
    numerator, denominator = _ratio(value)
    return numerator // denominator


def int_to_fp(integer, precision, mode='nearest'):
    return _round(integer, 1, precision, mode)


def binary(op, left, right, mode='nearest'):
    """Compute left op right in their common tagged precision."""
    if left.precision != right.precision:
        raise NotImplementedError('FP arithmetic precision mismatch')
    if op not in ('add', 'sub', 'mul', 'div', 'rem'):
        raise ValueError('Unknown FP binary operation')
    precision = left.precision
    kl, kr = kind(left.bits, precision), kind(right.bits, precision)
    sl, sr = _sign(left), _sign(right)
    if kl == 'nan' or kr == 'nan':
        width, _, _ = _format(precision)
        mask = (1 << width)-1
        # Equal payloads select the left operand (architectural FB).
        choose_left = kl == 'nan' and (kr != 'nan' or
                      left.bits & mask >= right.bits & mask)
        chosen = left if choose_left else right
        sign = _sign(chosen)
        if op in ('mul', 'div'):
            sign = sl ^ sr
        elif op == 'sub' and not choose_left:
            sign ^= 1
        return FpValue((chosen.bits & ((1 << (precision-1))-1)) |
                       (sign << (precision-1)), precision), True
    if op in ('add', 'sub'):
        sr ^= int(op == 'sub')
        if kl == 'infinity' or kr == 'infinity':
            if kl == kr == 'infinity' and sl != sr:
                return _invalid(precision, 4)
            return _make(sl if kl == 'infinity' else sr, precision, True), True
        ln, ld = _ratio(left)
        rn, rd = _ratio(right)
        if op == 'sub':
            rn = -rn
        # Exact cancellation is negative only toward minus infinity;
        # same-sign zero operands retain their common sign.
        zero_sign = sl if kl == kr == 'zero' and sl == sr else int(mode == 'negative')
        return _round(ln*rd + rn*ld, ld*rd, precision, mode, zero_sign)
    if op == 'mul':
        if (kl == 'zero' and kr == 'infinity' or
                kr == 'zero' and kl == 'infinity'):
            return _invalid(precision, 3)
        if kl == 'infinity' or kr == 'infinity':
            return _make(sl ^ sr, precision, True), True
        ln, ld = _ratio(left)
        rn, rd = _ratio(right)
        return _round(ln*rn, ld*rd, precision, mode, sl ^ sr)
    if op == 'div':
        if kl == kr == 'zero':
            return _invalid(precision, 1)
        if kl == kr == 'infinity':
            return _invalid(precision, 2)
        if kl == 'infinity' or kr == 'zero':
            return _make(sl ^ sr, precision, True), True
        if kr == 'infinity':
            return _make(sl ^ sr, precision), True
        ln, ld = _ratio(left)
        rn, rd = _ratio(right)
        return _round(ln*rd*(-1 if rn < 0 else 1), ld*abs(rn),
                      precision, mode, sl ^ sr)
    if kl == 'infinity':
        return _invalid(precision, 9)
    if kr == 'zero':
        return _invalid(precision, 10)
    if kr == 'infinity':
        return left, True
    result, _ = remainder(left, right)
    return result, False


def remainder(left, right):
    """Return exact finite IEEE remainder and its nearest-even quotient."""
    ln, ld = _ratio(left)
    rn, rd = _ratio(right)
    quotient = _integer(ln*rd*(-1 if rn < 0 else 1), ld*abs(rn), 'nearest')
    value, _ = _round(ln*rd-quotient*rn*ld, ld*rd, left.precision,
                      'nearest', _sign(left))
    return value, quotient


def remainder_needs_step(left, right):
    """One extra step outside the guaranteed quotient range (model policy).

    ACWG intentionally leaves iteration counts unspecified. Preserve finite
    inputs during the first operation and complete on one step for exponent
    differences beyond 20/30. Nonfinite and zero-divisor cases complete first.
    """
    if left.not_finite or right.not_finite:
        return False
    _, lm, le = _decode(left)
    _, rm, re = _decode(right)
    if not lm or not rm:
        return False
    return ((lm.bit_length()-1+le) - (rm.bit_length()-1+re) >
            (20 if left.precision == 32 else 30))


def remainder_quotient(left, right):
    """Return FB under the defined quotient guarantee and an explicit policy.

    ACWG G p155 guarantees the quotient only for exponent differences <=20
    (single) or <=30 (double). Outside that domain we use rounded division
    then floating integer rounding, matching the TVS diagnostic's quotient
    reconstruction. T805G double remainder returns the positive undefined
    quotient NaN 0x7ff0020000000000 for NaN remainders. These are observed
    compatibility choices, not extensions of the architectural guarantee.
    """
    result, _ = binary('rem', left, right)
    if left.precision == 64 and result.is_nan:
        return _invalid(64, 11)[0]
    if left.not_finite or right.not_finite or kind(right.bits, right.precision) == 'zero':
        return unary('int', binary('div', left, right)[0])[0]
    _, integer = remainder(left, right)
    ls, lm, le = _decode(left)
    rs, rm, re = _decode(right)
    difference = (lm.bit_length()-1+le) - (rm.bit_length()-1+re)
    limit = 20 if left.precision == 32 else 30
    if lm and difference > limit:
        return unary('int', binary('div', left, right)[0])[0]
    result, _ = int_to_fp(integer, left.precision)
    if integer == 0:
        result = _make(ls ^ rs, left.precision)
    return result


def _sqrt(value, mode):
    sign, sig, exponent = _decode(value)
    if not sig:
        return value, False
    if sign:
        return _invalid(value.precision, 5)
    width, _, _ = _format(value.precision)
    quantum = ((sig.bit_length()-1 + exponent)//2) - width
    shift = exponent - 2*quantum
    n, d = sig << max(shift, 0), 1 << max(-shift, 0)
    root = isqrt(n//d)
    exact = root*root*d == n
    if mode == 'nearest':
        comparison = 4*n - d*(2*root+1)**2
        root += int(comparison > 0 or comparison == 0 and root & 1)
    elif mode == 'positive':
        root += int(not exact)
    elif mode not in ('zero', 'negative'):
        raise ValueError('Unknown FP rounding mode')
    bits, overflow, _, _ = round_ratio(0, root, 1, quantum, value.precision)
    return FpValue(bits, value.precision), overflow


def unary(op, value, mode='nearest'):
    """Evaluate one scalar operation; precision changes are explicit."""
    precision = value.precision
    classification = kind(value.bits, precision)
    nonfinite = value.not_finite
    if op == 'abs':
        extended = (value.extended_bits & ((1 << 63)-1)
                    if value.extended_bits is not None else None)
        return FpValue(value.bits & ((1 << (precision-1))-1), precision,
                       extended), nonfinite
    if op == 'noround':
        if precision != 64:
            raise NotImplementedError('noround requires binary64')
        sign, exponent, fraction, _, _, _ = _fields(value.bits, 64)
        # Beyond ACWG's normals/zero domain this is an observed raw policy:
        # exponent rebias wraps to 8 bits; there is no FP_Error cause.
        bits = sign << 31
        if classification != 'zero':
            rebased = (exponent-1023+127) & 255 if exponent else 0
            bits |= rebased << 23 | fraction >> 29
        extended = None
        rebased = (exponent-1023+127) & 255 if exponent else 0
        if (classification == 'finite' and exponent and
                0 < rebased < 255):
            # ACWG 7.9.3: only the format/exponent bias changes. The low
            # 29 mantissa bits survive until the following arithmetic
            # operation rounds once to SN (avoiding int64 double rounding).
            extended = sign << 63 | (rebased+896) << 52 | fraction
        return FpValue(bits, 32, extended), False
    if op in ('r32tor64', 'r64tor32'):
        target = 64 if op == 'r32tor64' else 32
        if precision == target:
            raise NotImplementedError('FP conversion source precision mismatch')
        if classification == 'nan':
            if target == 32:
                return _invalid(32, 6)
            return _make(_sign(value), 64, payload=(value.bits & 0x7fffff) << 29), True
        if classification == 'infinity':
            return _make(_sign(value), target, True), True
        return _round(*_ratio(value), target, mode, _sign(value))
    if op in ('int', 'rtoi32', 'chki32', 'chki64'):
        if nonfinite:
            return value, True
        n, d = _ratio(value)
        rounded = _integer(n, d, mode) if op in ('int', 'rtoi32') else None
        result = (_round(rounded, 1, precision, mode, _sign(value))[0]
                  if rounded is not None else value)
        if op == 'int':
            return result, False
        width = 64 if op == 'chki64' else 32
        # ACWG requires an integral operand, where this is the closed
        # MinINT..MaxINT interval. For fractional inputs outside that
        # precondition, T805G CHKI32 DB packet 80 and both adjacent lower
        # boundary packets establish the observed half-open extension.
        outside = (not -(1 << (width-1))*d <= n < (1 << (width-1))*d)
        if rounded is not None:
            outside = not -(1 << (width-1)) <= rounded < 1 << (width-1)
        return result, outside
    if op == 'sqrt':
        if classification == 'nan':
            return value, True
        if classification == 'infinity':
            return _invalid(precision, 5) if _sign(value) else (value, True)
        return _sqrt(value, mode)
    shifts = {'mulby2': 1, 'divby2': -1, 'expinc32': 32, 'expdec32': -32}
    if op in shifts:
        if nonfinite:
            return value, True
        sign, sig, exponent = _decode(value)
        bits, overflow, _, _ = round_ratio(sign, sig, 1, exponent+shifts[op], precision, mode)
        return FpValue(bits, precision), overflow
    raise ValueError('Unknown FP unary operation')
