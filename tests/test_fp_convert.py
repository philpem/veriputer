"""Standalone conversion RTL against exact integer/Fraction expectations.

Finite encodings use the separately tested IEEE packer; integer rounding and
range expectations use Fraction directly. Special results are original literal
fixtures from ACWG 7.9/Appendix G and the documented T805 TVS1 policies.
"""
from fractions import Fraction
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from scripts.verilator_cache import build_model

from fp_ieee import round_ratio
from fp_ops import unary
from fpu import FpValue


ROOT = Path(__file__).resolve().parents[1]
MODES = ('nearest', 'zero', 'positive', 'negative')


def exact_value(bits, precision):
    """Interpret finite bits independently of fp_ieee.decode()."""
    width, bias = (23, 127) if precision == 32 else (52, 1023)
    magnitude = bits & ((1 << (precision-1))-1)
    exponent, fraction = divmod(magnitude, 1 << width)
    significand = fraction + ((1 << width) if exponent else 0)
    power = (exponent if exponent else 1) - bias - width
    value = (Fraction(significand << power) if power >= 0 else
             Fraction(significand, 1 << -power))
    return -value if bits >> (precision-1) else value


def integral(value, mode):
    """Round an exact rational to an integer without host float conversion."""
    sign = value < 0
    magnitude = abs(value)
    quotient, remainder = divmod(magnitude.numerator, magnitude.denominator)
    if mode == 'nearest':
        twice = remainder * 2
        up = twice > magnitude.denominator or (twice == magnitude.denominator and quotient & 1)
    else:
        up = remainder != 0 and ((mode == 'positive' and not sign) or
                                 (mode == 'negative' and sign))
    return (-1 if sign else 1) * (quotient + int(up))


def pack_fraction(value, precision, mode, zero_sign=0):
    sign = int(value < 0) if value else zero_sign
    magnitude = abs(value)
    bits, overflow, _, _ = round_ratio(sign, magnitude.numerator,
                                       magnitude.denominator, 0, precision, mode)
    return bits, overflow


def finite_samples(precision):
    width, exponent_bits = (23, 8) if precision == 32 else (52, 11)
    infinity = ((1 << exponent_bits)-1) << width
    values = [0, 1, 2, (1 << width)-1, 1 << width, (1 << width)+1,
              infinity-1, infinity-2]
    # Half integers, powers around both signed integer bounds, and points
    # around REAL32's subnormal, normal and overflow rounding boundaries.
    for power in (-150, -149, -126, -1, 0, 23, 24, 30, 31, 32, 52, 62, 63, 64, 127, 128):
        for coefficient in (Fraction(1), Fraction(3, 2), Fraction(5, 2)):
            value = coefficient * (Fraction(1 << power) if power >= 0 else Fraction(1, 1 << -power))
            bits, overflow = pack_fraction(value, precision, 'nearest')
            if not overflow:
                values.extend(v for v in (bits-1, bits, bits+1) if 0 <= v < infinity)
    rng = random.Random(805+precision)
    for _ in range(300):
        values.append(rng.randrange(infinity))
    positive = sorted(set(values))
    return positive + [v | (1 << (precision-1)) for v in positive]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestFpConvert(unittest.TestCase):
    registered = False
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='t805-fp-convert-')
        cls.addClassCleanup(cls.directory.cleanup)
        directory = Path(cls.directory.name)
        harness = ROOT / 'tests/fixtures/fp-convert' / ('registered.cpp' if cls.registered else 'convert.cpp')
        build = directory / 'obj'
        cls.exe = str(build_model([
            'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
            '--top-module', 't805_fp_convert_datapath' if cls.registered else 't805_fp_convert',
            *(['-GPIPELINED=1'] if cls.registered else []), '--Mdir', str(build),
            str(ROOT/'rtl/t805/fpu/t805_fp_convert.v'), str(harness),
            '-o', 'convert'], timeout=120))

    def check_vectors(self, vectors):
        """Each row is (op,bits,source64,target64,unsigned,mode,result,error)."""
        source_rows = []
        for vector in vectors:
            op, bits, src, dst, unsign, mode = vector[:6]
            extended, shadow = vector[6:8] if len(vector) == 10 else (0, 0)
            source_rows.append(f'{op} {bits:x} {int(src)} {int(dst)} {int(unsign)} '
                               f'{mode} {extended} {shadow:x}\n')
        source = ''.join(source_rows)
        process = subprocess.run([self.exe], input=source, capture_output=True,
                                 text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        rows = process.stdout.splitlines()
        self.assertEqual(len(rows), len(vectors))
        for vector, line in zip(vectors, rows):
            bits, error = line.split()
            self.assertEqual((int(bits, 16), int(error)), vector[-2:],
                             f'conversion inputs={vector[:6]}')

    def test_int32_load_signed_unsigned_all_rounding_modes(self):
        vectors = []
        integers = [0, 1, 0xffffffff, 0x80000000, 0x7fffffff,
                    0x01000001, 0x01000003, 0xfeffffff]
        integers += [random.Random(17+i).getrandbits(32) for i in range(100)]
        for bits in integers:
            for unsigned in (False, True):
                value = bits if unsigned or bits < 1 << 31 else bits-(1 << 32)
                for precision in (32, 64):
                    for mode, name in enumerate(MODES):
                        expected, _ = pack_fraction(Fraction(value), precision, name)
                        vectors.append((0, bits, 0, precision == 64, unsigned,
                                        mode, expected, 0))
        self.check_vectors(vectors)

    def test_finite_format_conversion_including_subnormals_and_overflow(self):
        vectors = []
        for source in (32, 64):
            target = 96-source
            for bits in finite_samples(source):
                exact = exact_value(bits, source)
                for mode, name in enumerate(MODES):
                    expected, overflow = pack_fraction(exact, target, name,
                                                        bits >> (source-1))
                    vectors.append((1, bits, source == 64, target == 64, 0,
                                    mode, expected, int(overflow)))
        self.check_vectors(vectors)

    def test_integral_rounding_and_round_then_int32_range(self):
        vectors = []
        for precision in (32, 64):
            for bits in finite_samples(precision):
                value = exact_value(bits, precision)
                for mode, name in enumerate(MODES):
                    rounded = integral(value, name)
                    expected, _ = pack_fraction(Fraction(rounded), precision,
                                                 'nearest', bits >> (precision-1))
                    for op in (2, 3):
                        error = op == 3 and not -(1 << 31) <= rounded <= (1 << 31)-1
                        vectors.append((op, bits, precision == 64, 0, 0,
                                        mode, expected, int(error)))
        self.check_vectors(vectors)

    def test_roundcheck32_halfway_and_directed_boundaries(self):
        # Nearest has asymmetric equality at the two signed endpoints.
        # Test neighbours of B-1, B-1/2, B, B+1/2 and B+1, not just B.
        vectors = []
        for precision in (32, 64):
            magnitudes = set()
            for offset in (Fraction(-1), Fraction(-1, 2), Fraction(0),
                           Fraction(1, 2), Fraction(1)):
                bits, _ = pack_fraction(Fraction(1 << 31)+offset,
                                        precision, 'nearest')
                magnitudes.update((bits-1, bits, bits+1))
            for magnitude in magnitudes:
                for sign in (0, 1):
                    bits = magnitude | (sign << (precision-1))
                    for mode, name in enumerate(MODES):
                        rounded = integral(exact_value(bits, precision), name)
                        expected, _ = pack_fraction(Fraction(rounded), precision,
                                                    'nearest', sign)
                        error = not -(1 << 31) <= rounded < (1 << 31)
                        vectors.append((3, bits, precision == 64, 0, 0,
                                        mode, expected, int(error)))
        self.check_vectors(vectors)

    def test_all_finite_exponents_and_significand_leading_positions(self):
        # Sweep the complete unpack exponent domain, including extreme shift
        # counts, carry into the next exponent, and every subnormal leading
        # position. Fraction expectations do not depend on RTL widths/LZD.
        vectors = []
        for precision, width, exponent_bits in ((32, 23, 8), (64, 52, 11)):
            samples = {(exponent << width) | fraction
                       for exponent in range((1 << exponent_bits)-1)
                       for fraction in (0, 1, (1 << width)-1)}
            samples.update(1 << bit for bit in range(width))
            for magnitude in sorted(samples):
                for sign in (0, 1):
                    bits = magnitude | (sign << (precision-1))
                    value = exact_value(bits, precision)
                    for mode, name in enumerate(MODES):
                        converted, overflow = pack_fraction(value, 96-precision,
                                                            name, sign)
                        vectors.append((1, bits, precision == 64,
                                        precision != 64, 0, mode,
                                        converted, int(overflow)))
                        rounded = integral(value, name)
                        packed, _ = pack_fraction(Fraction(rounded), precision,
                                                  name, sign)
                        for op in (2, 3):
                            error = op == 3 and not -(1 << 31) <= rounded < (1 << 31)
                            vectors.append((op, bits, precision == 64, 0, 0,
                                            mode, packed, int(error)))
        self.check_vectors(vectors)

    def test_checks_and_unbounded_truncation_low_word(self):
        vectors = []
        for precision in (32, 64):
            samples = finite_samples(precision)
            # TVS CHKI32 DB packet80 accepts fractional values below the
            # exclusive positive bound; ACWG requires integral operands.
            if precision == 64:
                samples += [pack_fraction(Fraction((1 << 31)-1)+Fraction(1, 2),
                                          64, 'nearest')[0]]
            for bits in samples:
                value = exact_value(bits, precision)
                for op, bound in ((4, 31), (5, 63)):
                    error = not -(1 << bound) <= value < (1 << bound)
                    vectors.append((op, bits, precision == 64, 0, 0, 0,
                                    bits, int(error)))
                expected = (value.numerator // value.denominator) & 0xffffffff
                vectors.append((6, bits, precision == 64, 0, 0, 0, expected, 0))
        self.check_vectors(vectors)

    def test_signed_check_bounds_and_fractional_compatibility(self):
        vectors = []
        for precision in (32, 64):
            for op, bound in ((4, 31), (5, 63)):
                positive = pack_fraction(Fraction(1 << bound), precision, 'nearest')[0]
                sign = 1 << (precision - 1)
                # Literal adjacent encodings bracket each signed endpoint.
                # DB just below +2**31 is fractional and must be accepted;
                # -2**31 is accepted, but its next larger magnitude fails.
                for bits, error in ((positive-1, 0), (positive, 1), (positive+1, 1),
                                    ((positive-1) | sign, 0), (positive | sign, 0),
                                    ((positive+1) | sign, 1)):
                    for mode in range(4):
                        vectors.append((op, bits, precision == 64, 0, 0,
                                        mode, bits, error))
                if precision == 64:
                    for raw, error in ((positive-1, 0), (positive, 1), (positive+1, 1),
                                       ((positive-1) | sign, 0), (positive | sign, 0),
                                       ((positive+1) | sign, 1)):
                        visible, _ = unary('noround', FpValue(raw, 64))
                        for mode in range(4):
                            vectors.append((op, visible.bits, 0, 0, 0, mode,
                                            1, raw, visible.bits, error))
        # Independent TVS-discriminating original fixtures around MaxINT32.
        for raw in (0x41dfffffffc00001, 0x41dfffffffe00000, 0x41dfffffffffffff):
            for mode in range(4):
                vectors.append((4, raw, 1, 0, 0, mode, raw, 0))
        self.check_vectors(vectors)

    def test_nonfinite_literals_and_absolute_sign(self):
        vectors = []
        specials = {
            32: [(0x7f800000, 0x7ff0000000000000),
                 (0xff800000, 0xfff0000000000000),
                 (0x7f800001, 0x7ff0000020000000),
                 (0xffc12345, 0xfff82468a0000000)],
            64: [(0x7ff0000000000000, 0x7f800000),
                 (0xfff0000000000000, 0xff800000),
                 (0x7ff0000000000001, 0x7f820000),
                 (0xfff8123456789abc, 0x7f820000)]}
        for precision, cases in specials.items():
            for bits, converted in cases:
                for mode in range(4):
                    vectors.append((1, bits, precision == 64, precision != 64,
                                    0, mode, converted, 1))
                    for op in (2, 3, 4, 5):
                        vectors.append((op, bits, precision == 64, 0, 0,
                                        mode, bits, 1))
                    vectors.append((6, bits, precision == 64, 0, 0, mode, 0, 0))
                    vectors.append((8, bits, precision == 64, 0, 0, mode,
                                    bits & ((1 << (precision-1))-1), 1))
        for precision in (32, 64):
            for bits in finite_samples(precision):
                vectors.append((8, bits, precision == 64, 0, 0, 0,
                                bits & ((1 << (precision-1))-1), 0))
        self.check_vectors(vectors)

    def test_noround_shadow_numeric_conversions_and_visible_passthrough(self):
        vectors = []
        # Literal widening witness: the visible SN has fraction zero, but
        # NOROUND retained the full negative DB significand.
        vectors.append((1, 0xbf800000, 0, 1, 0, 0, 1,
                        0xbff0000018000000, 0xbff0000018000000, 0))
        # Positive MaxINT32 + .5 remains below the observed exclusive
        # CHKI32 bound, including when carried in a NOROUND shadow.
        vectors.append((4, 0x4effffff, 0, 0, 0, 0, 1,
                        0x41dfffffffe00000, 0x4effffff, 0))
        samples = [bits for bits in finite_samples(64)
                   if 896 < ((bits >> 52) & 2047) < 1151]
        samples += [0xbff0000018000000, 0x3ff0000018000000,
                    0x41dfffffffe00000, 0xc1e0000000100000]
        names = {1: 'r32tor64', 2: 'int', 3: 'rtoi32',
                 4: 'chki32', 5: 'chki64', 8: 'abs'}
        for shadow in samples:
            visible, _ = unary('noround', FpValue(shadow, 64))
            self.assertEqual(visible.extended_bits, shadow)
            value = FpValue(visible.bits, 32, shadow)
            exact = exact_value(shadow, 64)
            for mode, name in enumerate(MODES):
                for op, operation in names.items():
                    result, error = unary(operation, value, name)
                    vectors.append((op, visible.bits, 0, op == 1, 0, mode,
                                    1, shadow, result.bits, int(error)))
                floor_word = (exact.numerator // exact.denominator) & 0xffffffff
                vectors.append((6, visible.bits, 0, 0, 0, mode,
                                1, shadow, floor_word, 0))
                # Independently verify FPINT's two rounding stages to the
                # original SN tag rather than the numeric DB source format.
                integer = integral(exact, name)
                packed, _ = pack_fraction(Fraction(integer), 32, name, shadow >> 63)
                vectors.append((2, visible.bits, 0, 0, 0, mode,
                                1, shadow, packed, 0))
        # Integer loads ignore any incidental FP shadow metadata.
        vectors.append((0, 0x01000001, 0, 0, 0, 0, 1,
                        0xbff0000018000000, 0x4b800000, 0))
        self.check_vectors(vectors)

    def test_noround_raw_rebias_policy(self):
        # No arithmetic normalization: exponent-zero operands retain zero
        # exponent, normal exponents wrap on rebias, NaNs keep top payload.
        cases = [(0, 0), (0x8000000000000000, 0x80000000),
                 (1, 0), (0x000fffffffffffff, 0x007fffff),
                 (0x3ff0000000000000, 0x3f800000),
                 (0x7ff0000000000000, 0x3f800000),
                 (0xfff8123456789abc, 0xbfc091a2),
                 (0x0010000000000000, 0x40800000)]
        self.check_vectors([(7, bits, 1, 0, 0, mode, expected, 0)
                            for bits, expected in cases for mode in range(4)])


class TestFpConvertRegistered(TestFpConvert):
    """Same independent numerical corpus across capture, mutation and reset."""
    registered = True
