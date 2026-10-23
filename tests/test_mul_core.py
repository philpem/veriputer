"""Independent native multiply integration values, inclusive edges and external ticks."""
from scripts.rtl_sources import all_sources
from scripts.batch_args import encode_batch_record
from scripts.verilator_cache import build_model

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]
from tpasm import assemble
from cpu_boot import build_link_image
MASK = 0xffffffff

def signed(x):
    return x if x < 0x80000000 else x - (1 << 32)

def image(op, a, b, c, align=0, error=False, halt=False):
    setup = ('seterr\n' if error else 'testerr\n')
    setup += ('sethalterr\n' if halt else '')
    setup += f'ldc {c}\nldc {b}\nldc {a}\n'
    p, _ = assemble(setup)
    enc, _ = assemble(op + '\n')
    pad = (align - (len(p) + len(enc) - 1)) % 4
    tail, _ = assemble('testerr\nstopp\n')
    return p + bytes([32] * pad) + enc + tail

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestMulCore(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='mul-core-proposal-')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.work = Path(cls.tmp.name)
        cls.executables = {}
        for algorithm, mode in ((0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)):
            cls.build_model(algorithm, mode)

    @classmethod
    def build_model(cls, algorithm, mode):
        obj = cls.work / f'obj{algorithm}_{mode}'
        command = [
            'verilator',
            '--cc',
            '--exe',
            '--build',
            '-j',
            '2',
            '-Wno-fatal',
            '-I' + str(ROOT / 'rtl/t425'),
            '--public-flat-rw',
            '--top-module',
            't425_top', '-GENABLE_OBSERVATION=1',
            '-GSELF_TICK=0',
            f'-GMUL_ALGORITHM={algorithm}',
            f'-GACCURATE_INSTRUCTION_TIMING={mode}',
            '--Mdir',
            str(obj),
            '-o',
            'check',
            '-CFLAGS',
            f'-std=c++17 -DMUL_CORE_STEPS={(32, 17, 3)[algorithm]}',
            *map(str, sorted(all_sources(ROOT))),
            str(ROOT / 'tb/tb_t425_mul_core.cpp'),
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

    def case(self, op, a, b, c, align=0, error=False, reset=False, halt=False):
        if op == 'lmul':
            p = a * b + c
            ea = p & MASK
            eb = ec = p >> 32
            overflow = False
            lat = 33
        elif op == 'fmul':
            p = signed(a) * signed(b)
            floor = p // (1 << 31)
            rem = p % (1 << 31)
            ea = floor + (rem > 1 << 30 or (rem == 1 << 30 and floor & 1)) & MASK
            eb = c
            ec = floor & MASK
            overflow = a == b == 0x80000000
            lat = 33
        else:
            p = signed(a) * signed(b)
            ea = p & MASK
            eb = ec = c
            overflow = op == 'mul' and (not -(1 << 31) <= p < 1 << 31)
            lat = max(1, abs(signed(a)).bit_length()) + 1 if op == 'prod' else 33
        binary = self.work / f'{self._testMethodName} case {self.case_count}.bin'
        self.case_count += 1
        binary.write_bytes(image(op, a, b, c, align, error, halt))
        binary.with_name(binary.name + '.boot').write_bytes(
            build_link_image(binary.read_bytes()).stream)
        opcode = {'lmul': 49, 'fmul': 114, 'mul': 83, 'prod': 8}[op]
        cmd = [
            str(next(iter(self.executables.values()))),
            str(binary),
            *map(str, (opcode, a, b, c, ea, eb, ec, lat, align, int(error), int(error or overflow), int(halt and overflow and (not error)))),
        ]
        if reset:
            restart = self.work / 'restart.bin'
            restart.write_bytes(image('lmul', 1, 2, 3))
            restart.with_name(restart.name + '.boot').write_bytes(
                build_link_image(restart.read_bytes()).stream)
            cmd.append(str(restart))
        for (algorithm, mode), exe in self.executables.items():
            steps = (32, 17, 3)[algorithm]
            if op == 'prod' and algorithm != 2:
                bits = abs(signed(a)).bit_length()
                steps = bits // 2 + 1 if algorithm else max(1, bits)
            latency = steps + 1
            if mode and algorithm == 0:
                if op == 'mul':
                    latency = steps + 6
                elif op == 'fmul':
                    residue = p % (1 << 31)
                    rounding = residue > (1 << 30) or (residue == (1 << 30) and floor & 1)
                    latency = steps + (8 if rounding else 3)
                elif op == 'prod':
                    latency = 3 if a == 0 else steps + (4 if signed(a) < 0 else 3)
            cmd[0] = str(exe)
            cmd[9] = str(latency)
            # Cancel after acceptance and each DSP pipeline phase,
            # including immediately before architectural completion.
            # Stock and radix-4 retain their mid-operation reset test.
            offsets = (0, 1, 2) if reset and algorithm == 2 else (7,)
            for offset in offsets:
                invocation = cmd + [str(offset)] if reset else cmd
                self.pending[algorithm, mode].append(invocation[1:].copy())

    def test_batch_protocol_and_standalone_compatibility(self):
        # Exercise literal control characters, quotes, backslashes and Unicode
        # through both the standalone argv and the native batch reader.
        self.case('lmul', 3, 10, 7)
        self.case('lmul', 3, 10, 7)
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

    def test_values_timing_alignments_flags(self):
        vectors = [
            (0, 0xffffffff, 0x13579bdf),
            (1, 0xffffffff, 1),
            (3, 0x80000003, 0x13579bdf),
            (0xffffffff, 0x80000003, 7),
            (0x80000000, 2, 0),
            (0xffffffff, 0xffffffff, 0xffffffff),
            (0x12345678, 0x9abcdef0, 0x13579bdf),
            (0xffff0001, 0xffff0001, 0xffffffff),
            (0x0001ffff, 0xffff0001, 0xffffffff),
            (0x80000000, 0x80000000, 0),
            (3, 0x40000000, 7),
            (5, 0xc0000000, 7),
        ]
        for op in ('lmul', 'prod', 'mul', 'fmul'):
            for a, b, c in vectors:
                for align in range(4):
                    with self.subTest(op=op, a=a, b=b, align=align):
                        self.case(op, a, b, c, align, bool(align & 1))
        self.run_batch()

    def test_halt_on_error_rise_and_sticky_error(self):
        for op in ('mul', 'fmul'):
            self.case(op, 0x80000000, 0x80000000, 7, halt=True)
            self.case(op, 0x80000000, 0x80000000, 7, error=True, halt=True)
        self.case('prod', 0x80000000, 0x80000000, 7, halt=True)
        self.case('lmul', 0x80000000, 0x80000000, 7, halt=True)
        self.run_batch()

    def test_reset_pending(self):
        for op in ('lmul', 'prod', 'mul', 'fmul'):
            self.case(op, 0x80000000, 0xffffffff, 7, 3, True, True)
        self.run_batch()
if __name__ == '__main__':
    unittest.main()
