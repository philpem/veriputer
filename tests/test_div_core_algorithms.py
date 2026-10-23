"""Independent division results and accepted-decode costs for all three datapaths.

The shared C++ scoreboard checks external ticks, unchanged pending registers,
retirement traces, error flags, halt-on-error and reset before completion.
"""
from scripts.rtl_sources import all_sources
from scripts.batch_args import encode_batch_record
from scripts.verilator_cache import build_model

from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'tools/tpasm.py').is_file())
sys.path.insert(0, str(ROOT / 'tools'))
from tpasm import assemble
from cpu_boot import build_link_image

MASK = (1 << 32) - 1


def signed(value):
    return value - (1 << 32) if value & (1 << 31) else value


def oracle(op, a, b, c):
    error = a == 0 or (op == 'div' and b == 0x80000000 and a == MASK)
    if op == 'ldiv':
        error = c >= a
    if error:
        return ((a if op == 'div' else b), c, c), True
    if op == 'ldiv':
        quotient, remainder = divmod((c << 32) | b, a)
        return (quotient, remainder, remainder), False
    quotient, remainder = divmod(abs(signed(b)), abs(signed(a)))
    if op == 'rem':
        result = -remainder if signed(b) < 0 else remainder
        return (result & MASK, c, remainder), False
    result = -quotient if (signed(a) < 0) != (signed(b) < 0) else quotient
    tail = remainder - (abs(signed(a)) if quotient % 2 == 0 else 0)
    return (result & MASK, c, tail & MASK), False


def vectors():
    signed_cases = [
        (0, 0), (0, 17), (0, 0x80000000), (MASK, 0x80000000),
        (1, 0x80000000), (0x80000000, 0x80000000),
        (0x80000000, 0x7fffffff), (0x80000001, 0x80000000),
        (MASK, MASK), (1, 0), (3, 0), (0x7fffffff, MASK),
    ]
    # Every sign combination, with zero/even/odd quotient and nonzero
    # remainder, discriminates DIV's working-remainder C tail.
    for divisor_sign in (1, -1):
        for dividend_sign in (1, -1):
            for magnitude in (1, 7, 10):
                signed_cases.append(((divisor_sign * 3) & MASK,
                                     (dividend_sign * magnitude) & MASK))
    for bit in (1, 15, 30):
        power = 1 << bit
        signed_cases.extend((power, b) for b in (power - 1, power, power + 1))
    for op in ('div', 'rem'):
        for a, b in signed_cases:
            yield op, a, b, 0x13579bdf
    unsigned_cases = [
        (0, 0, 0), (0, MASK, 1), (1, MASK, 0), (1, 17, 1),
        (3, 10, 0), (3, MASK, 2), (3, 17, 3), (3, 17, 4),
        (MASK, MASK, MASK - 1), (MASK, 0, MASK),
        (0x80000000, MASK, 0x7fffffff),
        (0x80000000, MASK, 0x80000000),
        (0x80000001, MASK, 0x80000000),
        (0x7fffffff, 0x80000000, 0x7ffffffe),
    ]
    for bit in (1, 16, 31):
        power = 1 << bit
        unsigned_cases.extend((power, b, power - 1) for b in (power - 1, power, power + 1))
    for a, b, c in unsigned_cases:
        yield 'ldiv', a, b, c
    rng = random.Random(0x425d1)
    for _ in range(8):
        a, b, c = (rng.getrandbits(32) for _ in range(3))
        yield 'div', a, b, c
        yield 'rem', a, b, c
        yield 'ldiv', a or 1, b, c % (a or 1)


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestDivCoreAlgorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='div-core-algorithms-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.executables = {}
        for algorithm in (0, 1, 2):
            for mode in (0, 1):
                obj = cls.work / f'obj{algorithm}_{mode}'
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
                    '--public-flat-rw', '-I' + str(ROOT / 'rtl/t425'),
                    '--top-module', 't425_top', '-GENABLE_OBSERVATION=1', '-GSELF_TICK=0',
                    f'-GDIV_ALGORITHM={algorithm}', f'-GACCURATE_INSTRUCTION_TIMING={mode}',
                    '--Mdir', str(obj), '-o', 'check', '-CFLAGS', '-std=c++17',
                    *map(str, sorted(all_sources(ROOT))),
                    str(ROOT / 'tb/tb_t425_instruction_timing.cpp'),
                ]
                cls.executables[algorithm, mode] = build_model(command)

    def setUp(self):
        self.pending = {key: [] for key in self.executables}
        self.case_count = 0

    def run_batch(self):
        for key, commands in self.pending.items():
            if not commands:
                continue
            with self.subTest(configuration=key):
                records = '\n'.join(encode_batch_record(command)
                                    for command in commands) + '\n'
                result = subprocess.run([str(self.executables[key]), '--batch'],
                                        input=records, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout, f'batch-ok {len(commands)}\n')

    def case(self, op, a, b, c, alignment, reset=False):
        answer, error = oracle(op, a, b, c)
        # Each vector crosses all four byte positions and exercises both
        # sticky Error and HaltOnError, including a fresh Error rise.
        old_error = bool(alignment & 1)
        halt = alignment >= 2
        prefix, _ = assemble(('seterr\n' if old_error else 'testerr\n') +
                             ('sethalterr\n' if halt else '') + f'ldc {c}\nldc {b}\nldc {a}\n')
        code, _ = assemble(op + '\n')
        padding = (alignment - (len(prefix) + len(code) - 1)) % 4
        path = self.work / f'{self._testMethodName} case {self.case_count}.bin'
        self.case_count += 1
        path.write_bytes(prefix + bytes([0x20] * padding) + code + assemble('stopp\n')[0])
        path.with_name(path.name + '.boot').write_bytes(
            build_link_image(path.read_bytes()).stream)
        pc = 0x80000070 + len(prefix) + padding + len(code) - 1
        opcode = 0
        for byte in code:
            opcode = opcode << 4 | (byte & 15)
        for (algorithm, mode), exe in self.executables.items():
            latency = {1: 19, 2: 11}[algorithm] if algorithm else ({'div': 39, 'rem': 37, 'ldiv': 35}[op] if mode else 35)
            command = [str(exe), str(path), str(code[-1] >> 4), str(opcode), str(pc),
                       str(a), str(b), str(c), *map(str, answer),
                       str(int(old_error)), str(int(old_error or error)), str(latency)]
            if reset or halt:
                command.append('reset' if reset else 'keep')
            if halt:
                command.append('halt')
            self.pending[algorithm, mode].append(command[1:])

    def test_batch_protocol_and_standalone_compatibility(self):
        # Exercise literal control characters, quotes, backslashes and Unicode
        # through both the standalone argv and the native batch reader.
        self.case('div', 3, 10, 7, 0)
        self.case('div', 3, 10, 7, 0)
        for key, commands in self.pending.items():
            exe = self.executables[key]
            for index, command in enumerate(commands):
                original = Path(command[0])
                unusual = original.with_name(f'case {index} tab\tline\nreturn\rquote"slash\\"終.bin')
                unusual.write_bytes(original.read_bytes())
                unusual.with_name(unusual.name + '.boot').write_bytes(
                    build_link_image(unusual.read_bytes()).stream)
                command[0] = str(unusual)
                result = subprocess.run([str(exe), *command], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            records = '\n'.join(encode_batch_record(command) for command in commands)
            # A bad later record must fail with its position and full input,
            # rather than silently accepting the preceding successful cases.
            result = subprocess.run([str(exe), '--batch'], input=records + '\ninvalid\n',
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('batch case 3: invalid', result.stderr)
            result = subprocess.run([str(exe), '--batch'], input=records + '\n"unclosed',
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('batch case 3: "unclosed', result.stderr)
        self.run_batch()

    def test_results_native_timing_errors_flags_alignments_and_ticks(self):
        for op, a, b, c in vectors():
            for alignment in range(4):
                self.case(op, a, b, c, alignment)
        self.run_batch()

    def test_reset_pending_valid_and_error_results(self):
        for op, a, b, c in [('div', 3, 0x80000000, 7), ('rem', MASK, 0x80000000, 7),
                            ('ldiv', MASK, MASK, MASK - 1), ('div', 0, 17, 7),
                            ('rem', 0, 17, 7), ('ldiv', 3, 17, 3)]:
            for alignment in range(4):
                self.case(op, a, b, c, alignment, reset=True)
        self.run_batch()


if __name__ == '__main__':
    unittest.main()
