"""Finite RTL arithmetic against exact integer/Fraction rounding."""
from fractions import Fraction
from pathlib import Path
from scripts.verilator_cache import build_model
import random
import shutil
import subprocess
import tempfile
import unittest

from fp_ieee import decode, round_ratio
from fp_ops import remainder, remainder_quotient, unary
from fpu import FpValue


ROOT = Path(__file__).resolve().parents[1]
MODES = ('nearest', 'zero', 'positive', 'negative')


def exact(bits, precision):
    sign, sig, exponent = decode(bits, precision)
    result = Fraction(sig << exponent) if exponent >= 0 else Fraction(sig, 1 << -exponent)
    return -result if sign else result


def expected(op, precision, mode, scale, a, b, a_extended=0, b_extended=0):
    av = (unary('noround', FpValue(a, 64))[0] if a_extended else FpValue(a, precision))
    bv = (unary('noround', FpValue(b, 64))[0] if b_extended else FpValue(b, precision))
    if op == 5:
        result, error = unary('sqrt', av, MODES[mode])
        return result.bits, int(error), 0
    if op == 6:
        result, quotient = remainder(bv, av)
        quotient_bits = remainder_quotient(bv, av).bits
        return result.bits, 0, quotient_bits
    pa = 64 if a_extended else precision
    pb = 64 if b_extended else precision
    fa, fb = exact(a, pa), exact(b, pb)
    sa, sb = a >> (pa - 1), b >> (pb - 1)
    if op in (0, 1):
        value = fb + fa if op == 0 else fb - fa
        effective_a_sign = sa ^ (op == 1)
        sign = (sa if op == 0 else effective_a_sign) if effective_a_sign == sb else mode == 3
    elif op == 2:
        value, sign = fb * fa, sa ^ sb
    elif op == 3:
        value, sign = fb / fa, sa ^ sb
    else:
        value = fa * (Fraction(1 << scale) if scale >= 0 else Fraction(1, 1 << -scale))
        sign = sa
    if value:
        sign = value < 0
    magnitude = abs(value)
    bits, overflow, _, _ = round_ratio(int(sign), magnitude.numerator,
                                      magnitude.denominator, 0, precision, MODES[mode])
    return bits, int(overflow), 0


@unittest.skipUnless(shutil.which('verilator'), 'Verilator is required')
class TestFpArith(unittest.TestCase):
    # Exercise the DSP default without an override, and explicit LUT-only below.
    use_dsp = None
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='transputer-fp-arith-')
        cls.build = Path(cls.temp.name)
        command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                   '-Wno-fatal', '--top-module', 't805_fp_arith',
                   '--Mdir', str(cls.build),
                   str(ROOT / 'rtl/t805/fpu/t805_fp_arith.v'),
                   str(ROOT / 'tests/fp_arith_tb.cpp')]
        if cls.use_dsp is not None:
            command.insert(1, '-GFPU_USE_DSP=' + str(cls.use_dsp))
        cls.exe = build_model(command)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_engine_latency_for_normal_dependent_arithmetic(self):
        # Engine clocks after the launch edge, as counted by fp_arith_tb.cpp.
        # These are regression ceilings, not INMOS instruction-cycle claims.
        vectors = []
        ceilings = []
        for precision in (32, 64):
            a = round_ratio(0, 3, 2, 0, precision)[0]
            b = round_ratio(0, 5, 2, 0, precision)[0]
            for op in (0, 1, 2, 3):
                vectors.append((op, precision, 0, 0, a, b, 0, 0))
                ceilings.append({0: 7, 1: 7,
                                  2: 11 if precision == 32 else 15,
                                 3: 15 if precision == 32 else 20}[op])
        source = ''.join(f'{op} {p} {mode} {scale} {a:x} {b:x} {ae} {be}\n'
                         for op, p, mode, scale, a, b, ae, be in vectors)
        result = subprocess.run([str(self.exe)], input=source,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(vectors))
        for vector, ceiling, line in zip(vectors, ceilings, lines):
            bits, overflow, quotient, cycles = line.split()
            with self.subTest(vector=vector, use_dsp=self.use_dsp):
                self.assertEqual((int(bits, 16), int(overflow, 16),
                                  int(quotient, 16)), expected(*vector))
                self.assertLessEqual(int(cycles), ceiling)

    def test_remainder_quotient_fallback_completion(self):
        # A wide exponent gap takes the fallback divide in both precisions.
        # A zero dividend and smallest subnormal divisor bypass Round.
        # Nonzero quotients pass through Round. Both must publish
        # their result and quotient on the original engine completion edge.
        cases = (
            (32, 0x00000001, 0x00000000, 0x00000000, 0x00000000, 46),
            (32, 0x00000001, 0x80000000, 0x80000000, 0x80000000, 46),
            (64, 0x0000000000000001, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 75),
            (64, 0x0000000000000001, 0x8000000000000000, 0x8000000000000000, 0x8000000000000000, 75),
            (32, 0x40400000, 0x4B800000, 0x3F800000, 0x4AAAAAAC, 49),
            (64, 0x4008000000000000, 0x41F0000000100000, 0xBFF0000000000000, 0x41D5555555800000, 57),
        )
        inputs = ''.join(f'6 {precision} 0 0 {a:x} {b:x} 0 0\n'
                         for precision, a, b, *_ in cases)
        run = subprocess.run([str(self.exe)], input=inputs, capture_output=True,
                             text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), len(cases), run.stdout)
        for case, line in zip(cases, lines, strict=True):
            precision, a, b, remainder, quotient, clocks = case
            result, overflow, result_quotient, engine_clocks = line.split()
            with self.subTest(precision=precision, a=hex(a), b=hex(b), use_dsp=self.use_dsp):
                self.assertEqual((int(result, 16), int(overflow, 16), int(result_quotient, 16),
                                  int(engine_clocks)), (remainder, 0, quotient, clocks))

    def test_exact_finite_vectors_and_transaction_contract(self):
        rng = random.Random(0x805)
        vectors = []
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            one = bias << width
            maximum = (((1 << (precision - width - 1)) - 1) << width) - 1
            sign = 1 << (precision - 1)
            interesting = [0, sign, 1, 2, 3, (1 << width) - 1, 1 << width,
                           one, one + 1, one - 1, maximum, maximum | sign,
                           one | sign, 1 | sign]
            pairs = [(a, b) for a in interesting for b in interesting]
            # Exact squares, irrational roots and nearest-even quotient
            # halfway cases (odd dividends modulo two/four), with signs.
            for divisor in (1, 2, 3, 4, 5, 9, 16, 25):
                a = round_ratio(0, divisor, 1, 0, precision)[0]
                for dividend in (1, 3, 5, 7, 9, 10, 17):
                    b = round_ratio(0, dividend, 1, 0, precision)[0]
                    pairs.extend(((a, b), (a | sign, b), (a, b | sign)))
            # Undefined FB reconstruction uses rounded divide, then integer
            # rounding. Exercise its threshold and both integer tie parities.
            limit = 30 if precision == 64 else 20
            for exponent in (limit - 1, limit, limit + 1, width - 1, width, width + 1):
                for fraction in (0, 1, (1 << width) - 1):
                    b = ((bias + exponent) << width) | fraction
                    pairs.extend(((one, b), (one | sign, b), (one, b | sign)))
                if exponent < width:
                    half = 1 << (width - exponent - 1)
                    for fraction in (half, half | (half << 1)):
                        b = ((bias + exponent) << width) | fraction
                        pairs.extend(((one, b), (one | sign, b)))
            half_ulp = (bias - width - 1) << width
            pairs.extend((a, b) for a in (half_ulp, half_ulp | sign)
                         for b in (one, one + 1, one | sign, (one + 1) | sign))
            exponent_mask = (1 << (precision - width - 1)) - 1
            for _ in range(100):
                a, b = rng.getrandbits(precision), rng.getrandbits(precision)
                if (a >> width) & exponent_mask == exponent_mask:
                    a ^= 1 << width
                if (b >> width) & exponent_mask == exponent_mask:
                    b ^= 1 << width
                pairs.append((a, b))
            # Close opposite signs exercise cancellation after alignment.
            pairs.extend((one + n, (one + m) | sign)
                         for n in range(8) for m in range(8))
            for op in range(7):
                for a, b in pairs:
                    if op in (3, 6) and a & (sign - 1) == 0:
                        continue
                    if op == 5 and a & sign and a & (sign - 1):
                        continue
                    scales = [rng.choice((-4096, -1075, -150, -1, 0, 1, 128, 1024, 4095))] if op == 4 else [0]
                    for scale in scales:
                        for mode in range(4):
                            vectors.append((op, precision, mode, scale, a, b, 0, 0))
        # Shadow encodings from int64 -> DB -> NOROUND retain all 53 bits
        # until this operation rounds to SN. Mix normal and shadow operands.
        shadows = [round_ratio(sign, integer, 1, 0, 64)[0]
                   for sign in (0, 1)
                   for integer in ((1 << 53) + 1, (1 << 62) - (1 << 38) - 1,
                                   (1 << 62) + (1 << 38) + 1, (1 << 63) - 1)]
        shadows += [round_ratio(rng.randrange(2), rng.getrandbits(63), 1, 0, 64)[0]
                    for _ in range(80)]
        single_values = [0, 0x80000000, 0x3f800000, 0xbf800000, 0x5e800000,
                         0xde800000, 0x33800000]
        for raw in shadows:
            for plain in single_values:
                for op in range(7):
                    for mode in range(4):
                        for a, b, ae, be in ((raw, plain, 1, 0), (plain, raw, 0, 1),
                                              (raw, raw ^ (1 << 63), 1, 1)):
                            if op in (3, 6) and exact(a, 64 if ae else 32) == 0:
                                continue
                            if op == 5 and exact(a, 64 if ae else 32) < 0:
                                continue
                            vectors.append((op, 32, mode, 0, a, b, ae, be))
        # Overlapping directed families repeat complete input tuples. Keep
        # each tuple's first occurrence, including both operand/extension tags;
        # deduplicate after generation so random-number consumption is stable.
        vectors = list(dict.fromkeys(vectors))
        source = ''.join(f'{op} {precision} {mode} {scale} {a:x} {b:x} {ae} {be}\n'
                         for op, precision, mode, scale, a, b, ae, be in vectors)
        result = subprocess.run([str(self.exe)], input=source,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(vectors), result.stdout[-1000:])
        for vector, line in zip(vectors, lines):
            bits, overflow, quotient, cycles = line.split()
            with self.subTest(vector=vector):
                self.assertEqual((int(bits, 16), int(overflow, 16), int(quotient, 16)), expected(*vector))
                self.assertLess(int(cycles), 2500)


class TestFpArithLogicTiles(TestFpArith):
    use_dsp = 0


if __name__ == '__main__':
    unittest.main()
