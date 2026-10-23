"""NORM selector x timing tests: independent results, retire budgets and flags."""
from scripts.rtl_sources import all_sources
from scripts.batch_args import encode_batch_record
from scripts.verilator_cache import build_model

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from tpasm import assemble
from cpu_boot import build_link_image
ROOT = Path(__file__).resolve().parents[1]
M = (1 << 32) - 1
cases = []
# All leading positions, with lower-bit tails to check 64-bit carry propagation.
for n in range(65):
    for tail in (False, True):
        p = 0 if n == 64 else (1 << (63-n))
        if tail and p:
            p |= p-1
        r = (p << n) & ((1 << 64)-1) if p else 0
        reference = 3 if n == 64 else n+5 if n < 32 else n-26
        native = 2 if n == 64 else n+2 if n < 32 else n-30
        cases.append(('norm', p & M, p >> 32, 0xabcdef37,
                      (r & M, r >> 32, n), reference, native))
@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestNormCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='instruction-timing-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.executables = {}
        for mode in (0, 1):
            for algorithm in (0, 1):
                obj = cls.work / f'obj{mode}-{algorithm}'
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw', '-I' + str(ROOT / 'rtl/t425'),
                    '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                    f'-GACCURATE_INSTRUCTION_TIMING={mode}',
                    '-GSHIFT_ALGORITHM=1', '-GCRC_ALGORITHM=1', f'-GNORM_ALGORITHM={algorithm}',
                    '-GINCLUDE_T800_OPS=1', '-GSELF_TICK=0',
                    '--Mdir', str(obj), '-o', 'instruction_timing_sim',
                    '-CFLAGS', '-std=c++17',
                    *map(str, sorted(all_sources(ROOT))),
                    str(ROOT / 'tb/tb_t425_instruction_timing.cpp'),
                ]
                cls.executables[mode, algorithm] = build_model(command)
    def test_values_latency_alignment_flags_ticks_and_reset(self):
        for (mode, algorithm), exe in self.executables.items():
            commands = []
            for name, a, b, c, out, target, native in cases:
                for alignment in range(4):
                    olderr = bool(alignment & 1)
                    halt_mode = alignment >= 2
                    prefix, _ = assemble(('seterr\n' if olderr else 'testerr\n') + ('sethalterr\n' if halt_mode else '') + f'ldc {c}\nldc {b}\nldc {a}\n')
                    code, _ = assemble(name + '\n')
                    padding = (alignment - (len(prefix) + len(code) - 1)) % 4
                    program = prefix + bytes([32] * padding) + code + assemble('stopp\n')[0]
                    path = self.work / f'core{mode}_{algorithm} case {len(commands)}.bin'
                    path.write_bytes(program)
                    path.with_name(path.name + '.boot').write_bytes(
                        build_link_image(path.read_bytes()).stream)
                    final = 2147483760 + len(prefix) + padding + len(code) - 1
                    fn = code[-1] >> 4
                    op = 4 if fn == 12 else 0
                    if fn == 15:
                        for byte in code:
                            op = op << 4 | byte & 15
                    overflow = False
                    actualout = (int(not olderr), a, b) if name == 'testerr' else out
                    actualtarget = (3 if olderr else 2) if name == 'testerr' else target
                    newerr = False if name == 'testerr' else olderr or overflow
                    cmd = [str(exe), str(path), str(fn), str(op), str(final), str(a), str(b), str(c), *map(str, actualout), str(int(olderr)), str(int(newerr)), str((actualtarget if mode else native) if algorithm == 0 else 1)]
                    if algorithm == 0 and alignment == 3 and ((actualtarget if mode else native) > 1):
                        cmd.append('reset')
                    elif halt_mode:
                        cmd.append('keep')
                    if halt_mode:
                        cmd.append('halt')
                    commands.append(cmd[1:])
            # Every record owns its image through reset/reload and receives a
            # fresh DUT from the shared instruction-timing harness.
            records = '\n'.join(encode_batch_record(command)
                                for command in commands) + '\n'
            r = subprocess.run([str(exe), '--batch'], input=records,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0,
                             f'{mode=} {algorithm=} ' + r.stdout + r.stderr)
            self.assertEqual(r.stdout, f'batch-ok {len(commands)}\n')
