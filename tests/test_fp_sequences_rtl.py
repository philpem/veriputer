"""Original sqrt/remainder sequences at the complete CPU/write/FP interface.

ACWG 7.5.4 defines the complete sequences and intentionally leaves partial
register values and remainder iteration counts unspecified. Fixtures compare
those states under the shared deterministic model policy as well as checking
independent final values. No downloaded program or vector bytes are used.
"""
from tests.core_edge_utils import BaseCoreRtl, run_sim
from tests import test_fpu_stack_rtl as fixtures
from tests.test_fpu_stack_rtl import DATA, OUTPUT, seed, readback


def words(bits, precision):
    return tuple((bits >> shift) & 0xffffffff for shift in range(0, precision, 32))


def selector(code):
    return f'ldc {code}\nfpentry\n'


ROUND_SELECTORS = {'nearest': 0x22, 'zero': 0x06,
                   'positive': 0x04, 'negative': 0x05}


class TestFpSequencesRtl(BaseCoreRtl):
    run_fp = fixtures.TestFpuStackRtl.run_fp
    assert_readback = fixtures.TestFpuStackRtl.assert_readback

    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def sqrt_body(self, operand, precision, mode='nearest'):
        suffix = 'sn' if precision == 32 else 'db'
        body = seed(DATA, *words(operand, precision))
        body += f'ldc {DATA}\nfpldnl{suffix}\n'
        body += selector(1) + selector(2)*(2 if precision == 32 else 5)
        # The rounding selection belongs immediately before the last step.
        body += selector(ROUND_SELECTORS[mode]) + selector(3)
        body += f'ldc {OUTPUT}\nfpstnl{suffix}\n'
        return body + readback(OUTPUT, precision//32)

    def test_square_root_exact_special_and_nan_results(self):
        for precision, cases in (
                (32, [(0x40000000, 0x3fb504f3, False),
                      (0x40800000, 0x40000000, False),
                      (0x80000000, 0x80000000, False),
                      (0xbf800000, 0x7f840000, True),
                      (0x7f800000, 0x7f800000, True),
                      (0x7f800035, 0x7f800035, True)]),
                (64, [(0x4000000000000000, 0x3ff6a09e667f3bcd, False),
                      (0x4010000000000000, 0x4000000000000000, False),
                      (0x8000000000000000, 0x8000000000000000, False),
                      (0xbff0000000000000, 0x7ff0800000000000, True),
                      (0x7ff0000000000000, 0x7ff0000000000000, True),
                      (0x7ff0000000000035, 0x7ff0000000000035, True)])):
            for operand, expected, error in cases:
                with self.subTest(precision=precision, operand=hex(operand)):
                    cpu, fp, labels = self.run_fp(self.sqrt_body(operand, precision))
                    self.assert_readback(cpu, labels, words(expected, precision))
                    self.assertEqual(fp[-1]['error'], error)
                    self.assertEqual(fp[-1]['rounding'], 'nearest')

    def test_inexact_square_root_last_step_rounding_modes(self):
        # Adjacent encodings bracketing sqrt(2); nearest selects the lower
        # single encoding and upper double encoding respectively.
        for precision, operand, lower, upper, nearest in (
                (32, 0x40000000, 0x3fb504f3, 0x3fb504f4, 0x3fb504f3),
                (64, 0x4000000000000000, 0x3ff6a09e667f3bcc,
                 0x3ff6a09e667f3bcd, 0x3ff6a09e667f3bcd)):
            for mode in ROUND_SELECTORS:
                expected = nearest if mode == 'nearest' else upper if mode == 'positive' else lower
                with self.subTest(precision=precision, mode=mode):
                    cpu, fp, labels = self.run_fp(self.sqrt_body(operand, precision, mode))
                    self.assert_readback(cpu, labels, words(expected, precision))
                    self.assertFalse(fp[-1]['error'])

    def remainder_body(self, dividend, divisor, precision):
        suffix = 'sn' if precision == 32 else 'db'
        count = precision//32
        body = seed(DATA, *words(dividend, precision), *words(divisor, precision))
        body += f'ldc {DATA}\nfpldnl{suffix}\nldc {DATA+precision//8}\nfpldnl{suffix}\n'
        body += '''fpremfirst
eqc 0
cj rem_done
rem_loop:
fpremstep
cj rem_loop
rem_done:
'''
        body += (f'ldc {OUTPUT}\nfpstnl{suffix}\n'
                 f'ldc {OUTPUT+precision//8}\nfpstnl{suffix}\n')
        return body + readback(OUTPUT, count*2)

    def test_remainder_nearest_even_quotient_signed_zero_and_invalid(self):
        # Each row supplies dividend, divisor, exact remainder, FB quotient,
        # error, and whether the shared model policy needs a continuation.
        single = [
            (0x40e00000, 0x40800000, 0xbf800000, 0x40000000, False, False),
            (0x40c00000, 0x40800000, 0xc0000000, 0x40000000, False, False),
            (0xc0e00000, 0x40800000, 0x3f800000, 0xc0000000, False, False),
            (0xc1000000, 0x40800000, 0x80000000, 0xc0000000, False, False),
            (0, 0xc0800000, 0, 0x80000000, False, False),
            (0x62800000, 0x40400000, 0x3f800000, 0x61aaaaab, False, True),
            (0x7f800000, 0x40800000, 0x7f804000, 0x7f800000, True, False),
            (0x3f800000, 0, 0x7f802000, 0x7f800000, True, False),
            (0, 0, 0x7f802000, 0x7fc00000, True, False),
        ]
        double = [
            (0x401c000000000000, 0x4010000000000000, 0xbff0000000000000, 0x4000000000000000, False, False),
            (0x4018000000000000, 0x4010000000000000, 0xc000000000000000, 0x4000000000000000, False, False),
            (0xc01c000000000000, 0x4010000000000000, 0x3ff0000000000000, 0xc000000000000000, False, False),
            (0xc020000000000000, 0x4010000000000000, 0x8000000000000000, 0xc000000000000000, False, False),
            (0, 0xc010000000000000, 0, 0x8000000000000000, False, False),
            (0x4450000000000000, 0x4008000000000000, 0x3ff0000000000000, 0x4435555555555555, False, True),
            (0x7ff0000000000000, 0x4010000000000000, 0x7ff0080000000000, 0x7ff0020000000000, True, False),
            (0x3ff0000000000000, 0, 0x7ff0040000000000, 0x7ff0020000000000, True, False),
            (0, 0, 0x7ff0040000000000, 0x7ff0020000000000, True, False),
        ]
        for precision, cases in ((32, single), (64, double)):
            for dividend, divisor, result, quotient, error, continuation in cases:
                with self.subTest(precision=precision, dividend=hex(dividend), divisor=hex(divisor)):
                    cpu, fp, labels = self.run_fp(self.remainder_body(dividend, divisor, precision))
                    self.assert_readback(cpu, labels, words(result, precision)+words(quotient, precision))
                    self.assertEqual(fp[-1]['error'], error)
                    self.assertEqual(any(frame['op'] == 0x90 for frame in fp), continuation)

    def test_noround_remainder_ignores_directed_rounding(self):
        # Retained-precision extension: 1 + 2**-24 + 2**-30 is just above
        # an SN midpoint. With divisor +/-4 its exact remainder is itself;
        # quantizing the shadow must use nearest for every selected mode.
        # Plain SN/DB remainders are exact and cannot expose this boundary.
        for negative in (False, True):
            for divisor_negative in (False, True):
                for mode in ROUND_SELECTORS:
                    raw = 0x3ff0000010400000 | (int(negative) << 63)
                    divisor = 0x40800000 | (int(divisor_negative) << 31)
                    body = seed(DATA, *words(raw, 64), divisor)
                    body += f'ldc {DATA}\nfpldnldb\n' + selector(0x0d)
                    body += f'ldc {DATA+8}\nfpldnlsn\n'
                    body += selector(ROUND_SELECTORS[mode]) + 'fpremfirst\n'
                    body += f'ldc {OUTPUT}\nfpstnlsn\n' + readback(OUTPUT, 1)
                    with self.subTest(negative=negative, divisor_negative=divisor_negative,
                                      mode=mode):
                        cpu, fp, labels = self.run_fp(body)
                        self.assert_readback(cpu, labels,
                                             (0x3f800001 | (int(negative) << 31),))
                        self.assertFalse(fp[-1]['error'])
                        self.assertEqual(fp[-1]['rounding'], 'nearest')

    def test_int64_to_single_preserves_noround_significands(self):
        # Original integer 2**62 + 2**38 + 1 lies just above an SN midpoint.
        # ACWG p64 converts each 32-bit half exactly before tagging both SN;
        # only the final addition rounds. Truncating either hidden mantissa
        # early loses the midpoint bit and incorrectly returns 2**62.
        for mode in ROUND_SELECTORS:
            body = seed(DATA, 1, 0x40000040)
            body += f'ldc {DATA}\ndup\nfpb32tor64\n'
            body += selector(0x0d) + 'ldnlp 1\nfpi32tor64\n'
            body += selector(0x0a) + selector(0x0d)
            body += selector(ROUND_SELECTORS[mode]) + 'fpadd\n'
            body += f'ldc {OUTPUT}\nfpstnlsn\n' + readback(OUTPUT, 1)
            with self.subTest(mode=mode):
                cpu, fp, labels = self.run_fp(body)
                expected = 0x5e800001 if mode in ('nearest', 'positive') else 0x5e800000
                self.assert_readback(cpu, labels, (expected,))
                self.assertFalse(fp[-1]['error'])

    def test_noround_shadow_survives_abs_widen_and_integer_checks(self):
        # The first source is -(1 + 2**-24 + 2**-30). ABS must clear the
        # hidden sign too; widening must recover all retained fraction bits.
        negative = 0xbff0000010400000
        for widen in (False, True):
            body = seed(DATA, *words(negative, 64))
            body += f'ldc {DATA}\nfpldnldb\n' + selector(0x0d) + selector(0x0b)
            if widen:
                body += selector(7) + f'ldc {OUTPUT}\nfpstnldb\n'
                body += readback(OUTPUT, 2)
                expected = (0x10400000, 0x3ff00000)
            else:
                body += f'fpldzerosn\nfpadd\nldc {OUTPUT}\nfpstnlsn\n'
                body += readback(OUTPUT, 1)
                expected = (0x3f800001,)
            with self.subTest(widen=widen):
                cpu, fp, labels = self.run_fp(body)
                self.assert_readback(cpu, labels, expected)
                self.assertFalse(fp[-1]['error'])
        # Exact MaxINT32 is integral and inside both checked ranges. Its SN
        # tag exposes only 2147483520 until arithmetic rounds the retained
        # integer to 2147483648. A check must preserve that full significand.
        for check in (0x0e, 0x0f):
            body = seed(DATA, 0xffc00000, 0x41dfffff)
            body += f'ldc {DATA}\nfpldnldb\n' + selector(0x0d) + selector(check)
            body += f'fpldzerosn\nfpadd\nldc {OUTPUT}\nfpstnlsn\n'
            body += readback(OUTPUT, 1)
            with self.subTest(check=check):
                cpu, fp, labels = self.run_fp(body)
                self.assert_readback(cpu, labels, (0x4f000000,))
                self.assertFalse(fp[-1]['error'])

    def test_chki32_double_fractional_boundary_compatibility(self):
        # ACWG requires an integral input. These deliberately nonintegral
        # adjacent DB values test the observed half-open extension, while
        # 2**31 itself is outside both that extension and the integer range.
        for mode in ROUND_SELECTORS:
            for bits, no_error in ((0x41dfffffffffffff, 1),
                                   (0x41e0000000000000, 0),
                                   (0xc1e0000000000001, 0)):
                body = seed(DATA, *words(bits, 64))
                body += f'ldc {DATA}\nfpldnldb\n' + selector(ROUND_SELECTORS[mode])
                body += selector(0x0e)
                body += f'fptesterr\nldc {OUTPUT}\nstnl 0\n'
                body += f'ldc {OUTPUT+4}\nfpstnldb\n' + readback(OUTPUT, 3)
                with self.subTest(mode=mode, bits=hex(bits)):
                    cpu, fp, labels = self.run_fp(body)
                    self.assert_readback(cpu, labels, (no_error,)+words(bits, 64))
                    self.assertFalse(fp[-1]['error'])
