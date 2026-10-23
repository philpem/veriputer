"""BITCNT architectural commit, cost, alignment, flags, ticks and reset phases."""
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
MASK = (1 << 32)-1

@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestBitcntCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='bitcnt-core-')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.work = Path(cls.tmp.name)
        cls.executables = {}
        for algorithm in (0, 1):
            for accurate in (0, 1):
                obj = cls.work/f'obj{algorithm}{accurate}'
                cmd = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
                       '--public-flat-rw', '-I'+str(ROOT/'rtl/t425'), '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                       f'-GBITCNT_ALGORITHM={algorithm}', f'-GACCURATE_INSTRUCTION_TIMING={accurate}',
                       '-GINCLUDE_T800_OPS=1', '-GSELF_TICK=0', '--Mdir', str(obj), '-o', 'check',
                       '-CFLAGS', '-std=c++17', *map(str, sorted(all_sources(ROOT))),
                       str(ROOT/'tb/tb_t425_instruction_timing.cpp')]
                cls.executables[algorithm, accurate] = build_model(cmd)

    def setUp(self):
        self.case_count = 0

    def run_batch(self, exe, commands):
        records = '\n'.join(encode_batch_record(command)
                            for command in commands) + '\n'
        r = subprocess.run([str(exe), '--batch'], input=records,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout, f'batch-ok {len(commands)}\n')

    def check(self, exe, algorithm, a, b, c, alignment, olderr, halt, reset=None):
        prefix = assemble(('seterr\n' if olderr else 'testerr\n')+
                          ('sethalterr\n' if halt else '')+f'ldc {c}\nldc {b}\nldc {a}\n')[0]
        code = assemble('bitcnt\n')[0]
        padding = (alignment-(len(prefix)+len(code)-1))%4
        # Distinct images survive until the batch, including reset/reload.
        path = self.work / f'{self._testMethodName} case {self.case_count}.bin'
        self.case_count += 1
        path.write_bytes(prefix+bytes([32]*padding)+code+assemble('stopp\n')[0])
        path.with_name(path.name + '.boot').write_bytes(
            build_link_image(path.read_bytes()).stream)
        pc = 0x80000070+len(prefix)+padding+len(code)-1
        cost = 1 if algorithm or not a else a.bit_length()+1
        args = [str(exe), str(path), '15', '118', str(pc), str(a), str(b), str(c),
                str((b+a.bit_count())&MASK), str(c), str(c), str(int(olderr)), str(int(olderr)), str(cost)]
        if reset is not None: args.append(f'reset:{reset}')
        elif halt: args.append('keep')
        if halt: args.append('halt')
        return args[1:]

    def test_values_cost_alignment_flags_and_ticks(self):
        values = [0, 1, 2, 3, 0x55555555, 0xaaaaaaaa, 0x80000000, 0x80000001, MASK]
        values += [1 << k for k in range(32)]
        for (algorithm, accurate), exe in self.executables.items():
            commands = []
            for i, a in enumerate(values):
                for alignment in range(4):
                    commands.append(self.check(
                        exe, algorithm, a, [0, 23, MASK, MASK-16][i%4], 0x89abcdef,
                        alignment, bool(alignment&1), alignment>=2))
            self.run_batch(exe, commands)

    def test_reset_each_serial_phase_and_reuse(self):
        for (algorithm, accurate), exe in self.executables.items():
            if algorithm: continue
            commands = []
            for phase in range(1, 33):
                commands.append(self.check(
                    exe, algorithm, 0x80000001, MASK, 0x89abcdef, phase%4,
                    bool(phase&1), bool(phase&2), reset=phase))
            self.run_batch(exe, commands)
