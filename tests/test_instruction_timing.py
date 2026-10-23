"""Independent instruction results and audited basic execution costs."""
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import build_model

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]
from tpasm import assemble
from cpu_boot import build_link_image
M = (1 << 32) - 1
S = lambda v: v - (1 << 32) if v >> 31 else v
cases = []

def add(name, a, b, c, out, target, native=1):
    cases.append((name, a, b, c, out, target, native))
for a, b in [(1, 2), (2, 1), (2147483648, 2147483647)]:
    add('gt', a, b, 37, (int(S(b) > S(a)), 37, 37), 2)
for a, b in [(4, 4), (4, 5)]:
    add('eqc 4', a, b, 37, (int(a == 4), b, 37), 2)
for a, b in [(3, 7), (2147483648, 2), (2147483647, 2)]:
    p = S(a) * S(b)
    add('mul', a, b, 37, (p & M, 37, 37), 38, 33)
for a, b, c in [(3, 7, 37), (4294967295, 4294967295, 4294967295), (2147483648, 2, 1)]:
    p = a * b + c
    add('lmul', a, b, c, (p & M, p >> 32 & M, p >> 32 & M), 33, 33)
for a, b in [(0, 7), (1, 7), (2, 7), (4294967295, 7), (2147483648, 3), (1073741824, 3)]:
    n = abs(S(a)).bit_length()
    target = 3 if a == 0 else n - 1 + (5 if S(a) < 0 else 4)
    add('prod', a, b, 37, (a * b & M, 37, 37), target, max(1, n) + 1)
for a, b in [(3, 10), (3, 4294967286), (4294967293, 10)]:
    q = abs(S(b)) // abs(S(a))
    rem = abs(S(b)) % abs(S(a))
    sq = -q if (S(a) < 0) != (S(b) < 0) else q
    add('div', a, b, 37, (sq & M, 37, rem - (abs(S(a)) if q % 2 == 0 else 0) & M), 39, 35)
    add('rem', a, b, 37, ((-rem if S(b) < 0 else rem) & M, 37, rem), 37, 35)
for n in (0, 1, 31, 32, 33, 63, 64):
    p = 2309737967 << 32 | 305419896
    for name in ('lshl', 'lshr'):
        r = p << n & (1 << 64) - 1 if name == 'lshl' else p >> n
        add(name, n, 305419896, 2309737967, (r & M, r >> 32, r >> 32), 1)
for n in (0, 1, 31, 32):
    b = 2309737967
    rev = int(f'{b:032b}'[::-1], 2)
    r = 0 if n == 0 else rev >> 32 - n
    add('bitrevnbits', n, b, 37, (r, 37, 37), n + 4)
add('bitrevword', 305419896, 23, 37, (int(f'{305419896:032b}'[::-1], 2), 23, 37), 36)
for a in (1, 2, 2147483648, 4294967295):
    add('bitcnt', a, 23, 37, (23 + a.bit_count(), 37, 37), a.bit_length() + 1, a.bit_length() + 1)
for a, b, c in [(3, 7, 0), (3, 7, 1), (2147483647, 1, 1), (2147483648, 1, 1)]:
    for name in ('ladd', 'lsub', 'lsum', 'ldiff'):
        total = (S(b) + S(a) + (c & 1) if name == 'ladd' else S(b) - S(a) - (c & 1)) if name in ('ladd', 'lsub') else b + a + (c & 1) if name == 'lsum' else b - a - (c & 1)
        bout = b if name in ('ladd', 'lsub') else total >> 32 & 1
        add(name, a, b, c, (total & M, bout, c), 2 if name in ('ladd', 'lsub') else 3)
for a, b in [(4, 3), (4, 4), (4, 0), (4, 5)]:
    add('csub0', a, b, 37, (b, 37, 37), 2)
    add('ccnt1', a, b, 37, (b, 37, 37), 3)
add('testerr', 12, 23, 37, (1, 12, 23), 2)
for n in (0, 1, 31, 32, 33, 63, 64):
    p = 0 if n == 64 else 1 << 63 - n
    r = p << n & (1 << 64) - 1 if n < 64 else 0
    add('norm', p & M, p >> 32, 37, (r & M, r >> 32, n), 3 if n == 64 else n + 5 if n < 32 else n - 26,
        2 if n == 64 else n + 2 if n < 32 else n - 30)
for a, b in [(1073741824, 1), (1073741824, 3), (1073741824, 5), (2147483648, 2147483648), (0x3fffffff, 1), (0x40000001, 1), (0xc0000000, 1), (0xc0000000, 3), (0xbfffffff, 1)]:
    p = S(a) * S(b)
    floor = p >> 31
    res = p - (floor << 31)
    inc = res > 1 << 30 or (res == 1 << 30 and floor & 1)
    add('fmul', a, b, 37, (floor + inc & M, 37, floor & M), 40 if inc else 35, 33)
for a, b, c in [(3, 10, 0), (4294967295, 4294967294, 4294967294)]:
    q, r = divmod(c << 32 | b, a)
    add('ldiv', a, b, c, (q & M, r, r), 35, 35)

for n in (0, 31, 32, 65):
    for name in ('shl', 'shr'):
        b = 0x89abcdef
        result = ((b << n) & M if name == 'shl' else b >> n) if n < 32 else 0
        add(name, n, b, 37, (result, 37, 37), 1)
for name, bits in [('crcword', 32), ('crcbyte', 8)]:
    seed, data, generator = 0x12345678, 0x89abcdef, 0x04c11db7
    polynomial = (seed << 32) | data
    for _ in range(bits):
        feedback = polynomial >> 63
        polynomial = (polynomial << 1) & ((1 << 64) - 1)
        if feedback:
            polynomial ^= generator << 32
    result = polynomial >> 32
    add(name, data, seed, generator, (result, generator, result), 1)


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestInstructionTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='instruction-timing-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.executables = {}
        for mode in (0, 1):
            obj = cls.work / f'obj{mode}'
            command = [
                'verilator', '--cc', '--exe', '--build', '-j', '2',
                '-Wno-fatal', '--public-flat-rw', '-I' + str(ROOT / 'rtl/t425'),
                '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                f'-GACCURATE_INSTRUCTION_TIMING={mode}',
                '-GSHIFT_ALGORITHM=1', '-GCRC_ALGORITHM=1',
                '-GINCLUDE_T800_OPS=1', '-GSELF_TICK=0',
                '--Mdir', str(obj), '-o', 'instruction_timing_sim',
                '-CFLAGS', '-std=c++17',
                *map(str, sorted(all_sources(ROOT))),
                str(ROOT / 'tb/tb_t425_instruction_timing.cpp'),
            ]
            cls.executables[mode] = build_model(command)

    def test_values_latency_alignment_error_timer_reset_and_accelerators(self):
        for mode, exe in self.executables.items():
            for name, a, b, c, out, target, native in cases:
                for alignment in range(4):
                    olderr = bool(alignment & 1)
                    halt_mode = alignment >= 2
                    prefix, _ = assemble(('seterr\n' if olderr else 'testerr\n') + ('sethalterr\n' if halt_mode else '') + f'ldc {c}\nldc {b}\nldc {a}\n')
                    code, _ = assemble(name + '\n')
                    padding = (alignment - (len(prefix) + len(code) - 1)) % 4
                    program = prefix + bytes([32] * padding) + code + assemble('stopp\n')[0]
                    path = self.work / 'program.bin'
                    path.write_bytes(program)
                    path.with_name(path.name + '.boot').write_bytes(
                        build_link_image(path.read_bytes()).stream)
                    final = 2147483760 + len(prefix) + padding + len(code) - 1
                    fn = code[-1] >> 4
                    op = 4 if fn == 12 else 0
                    if fn == 15:
                        for byte in code:
                            op = op << 4 | byte & 15
                    overflow = name == 'mul' and (not -(1 << 31) <= S(a) * S(b) < 1 << 31)
                    if name in ('ladd', 'lsub'):
                        overflow = not -(1 << 31) <= (S(b) + S(a) + (c & 1) if name == 'ladd' else S(b) - S(a) - (c & 1)) < 1 << 31
                    if name == 'csub0':
                        overflow = b >= a
                    if name == 'ccnt1':
                        overflow = b == 0 or b > a
                    if name == 'fmul':
                        overflow = not -(1 << 31) <= (S(a) * S(b) >> 31) + (out[0] - (S(a) * S(b) >> 31) & M) < 1 << 31
                    actualout = (int(not olderr), a, b) if name == 'testerr' else out
                    actualtarget = (3 if olderr else 2) if name == 'testerr' else target
                    newerr = False if name == 'testerr' else olderr or overflow
                    cmd = [str(exe), str(path), str(fn), str(op), str(final), str(a), str(b), str(c), *map(str, actualout), str(int(olderr)), str(int(newerr)), str(actualtarget if mode else native)]
                    if mode and alignment == 3 and (actualtarget > 2):
                        cmd.append('reset')
                    elif halt_mode:
                        cmd.append('keep')
                    if halt_mode:
                        cmd.append('halt')
                    r = subprocess.run(cmd, capture_output=True, text=True)
                    if r.returncode:
                        self.fail(f'mode={mode!r} name={name!r} a={a:x} alignment={alignment!r} ' + r.stdout + r.stderr)
