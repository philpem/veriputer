"""T805 nonfinite resolver: observed constants and model cross-checks."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from fp_ieee import kind
from fp_ops import binary, unary
from fpu import FpValue


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator is required')
class TestFpSpecial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='transputer-fp-special-')
        cls.build = Path(cls.temp.name)
        command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                   '--top-module', 't805_fp_special', '--Mdir', str(cls.build),
                   str(ROOT / 'rtl/t805/fpu/t805_fp_special.v'),
                   str(ROOT / 'tests/fp_special_tb.cpp')]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_vectors(self, vectors):
        source = ''.join(f'{op} {precision} {a:x} {b:x}\n'
                         for op, precision, a, b in vectors)
        result = subprocess.run([str(self.build / 'Vt805_fp_special')], input=source,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(vectors))
        return [tuple(int(field, 16) for field in line.split()) for line in lines]

    def test_observed_invalid_constants_and_nan_selection(self):
        vectors, wanted = [], []
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            sign = 1 << (precision - 1)
            infinity = ((1 << (precision - width - 1)) - 1) << width
            one = bias << width
            cases = [(0, infinity, infinity | sign, infinity | (1 << (width - 4))),
                     (1, infinity, infinity, infinity | (1 << (width - 4))),
                     (2, infinity, 0, infinity | (1 << (width - 3))),
                     (3, infinity, infinity, infinity | (1 << (width - 2))),
                     (3, 0, 0, infinity | (1 << (width - 1))),
                     (3, sign, one, infinity | sign),
                     (3, infinity | sign, one, sign),
                     (0, infinity | 2 | sign, infinity | 1, infinity | 2 | sign),
                     (0, infinity | 2 | sign, infinity | 2, infinity | 2),
                     (1, infinity | 3, infinity | 2, infinity | 3 | sign),
                     (2, infinity | 3, one | sign, infinity | 3 | sign),
                     (3, infinity | 3, one | sign, infinity | 3 | sign),
                     (4, infinity | 3 | sign, infinity, infinity | 3 | sign),
                     (5, one | sign, 0, infinity | (1 << (width - 5))),
                     (5, infinity | sign, 0, infinity | (1 << (width - 5))),
                     (5, infinity, 0, infinity),
                     (5, infinity | 3 | sign, 0, infinity | 3 | sign),
                     (6, one, infinity, infinity | (1 << (width - 9))),
                     (6, 0, one, infinity | (1 << (width - 10))),
                     (6, infinity, one | sign, one | sign)]
            for op, a, b, expected in cases:
                vectors.append((op, precision, a, b))
                wanted.append((1, expected, 1))
            # Scale ignores FB, including its NaNs.
            vectors.append((4, precision, one, infinity | 3))
            wanted.append((0, 0, 0))
        self.assertEqual(self.run_vectors(vectors), wanted)

    def test_cross_product_against_numeric_model(self):
        vectors, wanted = [], []
        for precision, width, bias in ((32, 23, 127), (64, 52, 1023)):
            infinity = ((1 << (precision - width - 1)) - 1) << width
            positive = [0, 1, (1 << width) - 1, bias << width,
                        infinity - 1, infinity, infinity | 1, infinity | 2,
                        infinity | (1 << (width - 1)), infinity | ((1 << width) - 1)]
            values = positive + [bits | (1 << (precision - 1)) for bits in positive]
            for op in range(7):
                for a in values:
                    for b in values:
                        special_a = kind(a, precision) in ('nan', 'infinity')
                        special_b = kind(b, precision) in ('nan', 'infinity')
                        if op == 4:
                            handled = special_a
                        elif op == 5:
                            handled = special_a or (bool(a >> (precision - 1)) and
                                                    kind(a, precision) != 'zero')
                        else:
                            handled = special_a or special_b or (op in (3, 6) and
                                                                 kind(a, precision) == 'zero')
                        if handled:
                            if op in (4, 5):
                                result, error = unary('mulby2' if op == 4 else 'sqrt',
                                                      FpValue(a, precision))
                            else:
                                result, error = binary({0: 'add', 1: 'sub', 2: 'mul', 3: 'div', 6: 'rem'}[op],
                                                       FpValue(b, precision), FpValue(a, precision))
                            expected = (1, result.bits, int(error))
                        else:
                            expected = (0, 0, 0)
                        vectors.append((op, precision, a, b))
                        wanted.append(expected)
        results = self.run_vectors(vectors)
        for vector, result, expected in zip(vectors, results, wanted):
            with self.subTest(vector=vector):
                self.assertEqual(result, expected)


if __name__ == '__main__':
    unittest.main()
