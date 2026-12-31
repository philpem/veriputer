"""Independent long-shift arithmetic, algorithm costs, and cancellation.

The stock T425 table 11.12 and recovered ROM take n+3 clocks below 32,
and n-28 for 32..64. BARREL retires in the ordinary decode edge. The
measured silicon register contract is A=low and B=C=high in both directions,
including all-zero output for unsigned counts above 64.
The accelerated core shares its barrel with SHL/SHR. The word cases check
that this sharing preserves both the zero-fill width and the decode latency.
"""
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
MASK = (1 << 32) - 1
VALUES = (0, 1, 1 << 31, 1 << 32, 1 << 63,
          0xffffffffffffffff, 0x89abcdef12345679)
COUNTS = (*range(66), 0x80000000, 0xffffffff)


@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestLongshiftAlgorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='longshift-algorithms-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.executables = {}
        for algorithm in (0, 1):
            unit = cls.work / f'unit{algorithm}'
            command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                       '-Wall', '-I' + str(ROOT / 'rtl/t425'),
                       '--top-module', 't425_longshift',
                       f'-GSHIFT_ALGORITHM={algorithm}', '--Mdir', str(unit),
                       str(ROOT / 'rtl/t425/arithmetic/t425_longshift.v'),
                       str(ROOT / 'tb/tb_t425_longshift.cpp'),
                       '-CFLAGS', f'-std=c++17 -DSHIFT_SERIAL={1-algorithm}',
                       '-o', 'longshift_unit']
            cls.executables[('unit', algorithm)] = build_model(command)
            for timing in (0, 1):
                obj = cls.work / f'core{algorithm}_{timing}'
                command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                           '-Wno-fatal', '--public-flat-rw',
                           '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                           f'-GSHIFT_ALGORITHM={algorithm}',
                           f'-GACCURATE_INSTRUCTION_TIMING={timing}', '-GSELF_TICK=0',
                           '--Mdir', str(obj), '-o', 'longshift_core',
                           '-CFLAGS', '-std=c++17',
                           *map(str, sorted(all_sources(ROOT))),
                           str(ROOT / 'tb/tb_t425_instruction_timing.cpp')]
                cls.executables[(algorithm, timing)] = build_model(command)

    def test_unit_edges_and_cancellation(self):
        for algorithm in (0, 1):
            result = subprocess.run([str(self.executables['unit', algorithm])],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_core_values_timing_alignment_flags_ticks_and_reset(self):
        for algorithm in (0, 1):
            for timing in (0, 1):
                exe = self.executables[algorithm, timing]
                commands = []
                shifts = [('lshl', COUNTS, VALUES), ('lshr', COUNTS, VALUES)]
                if algorithm == 1:
                    word_counts = (0, 1, 31, 32, 33, 64, 0xffffffff)
                    shifts.extend([('shl', word_counts, VALUES[-1:]),
                                   ('shr', word_counts, VALUES[-1:])])
                for name, counts, operands in shifts:
                    long_shift = name in ('lshl', 'lshr')
                    width = 64 if long_shift else 32
                    for count in counts:
                        for value in operands:
                            # Every count covers all four opcode alignments and
                            # combinations of sticky Error and HaltOnError. Extra
                            # patterns rotate alignment to avoid a redundant matrix.
                            alignments = range(4) if value == VALUES[-1] else (count % 4,)
                            for alignment in alignments:
                                old_error = bool(alignment & 1)
                                halt = alignment >= 2
                                b, c = value & MASK, value >> 32
                                answer = 0
                                if count < width:
                                    shift_operand = value if long_shift else b
                                    if name in ('lshl', 'shl'):
                                        answer = (shift_operand << count) & ((1 << width) - 1)
                                    else:
                                        answer = shift_operand >> count
                                high_word = answer >> 32 if long_shift else c
                                out = (answer & MASK, high_word, high_word)
                                prefix = assemble(('seterr\n' if old_error else 'testerr\n') +
                                                  ('sethalterr\n' if halt else '') +
                                                  f'ldc {c}\nldc {b}\nldc {count}\n')[0]
                                opcode = assemble(name + '\n')[0]
                                padding = (alignment - (len(prefix) + len(opcode) - 1)) % 4
                                path = self.work / f'core{algorithm}_{timing} case {len(commands)}.bin'
                                path.write_bytes(prefix + bytes([0x20] * padding) +
                                                 opcode + assemble('stopp\n')[0])
                                path.with_name(path.name + '.boot').write_bytes(
                                    build_link_image(path.read_bytes()).stream)
                                pc = 0x80000070 + len(prefix) + padding + len(opcode) - 1
                                op = 0
                                for byte in opcode:
                                    op = (op << 4) | (byte & 15)
                                cost = 1
                                if algorithm == 0 and count <= 64:
                                    if timing:
                                        cost = count + 3 if count < 32 else count - 28
                                    else:
                                        cost = count + 2 if count < 32 else count - 30
                                command = [str(exe), str(path), '15', str(op), str(pc),
                                           str(count), str(b), str(c), *map(str, out),
                                           str(int(old_error)), str(int(old_error)), str(cost)]
                                if algorithm == 0 and count in (0, 1, 31, 32, 33, 63, 64) \
                                        and value == VALUES[-1] and alignment == 3:
                                    command.append('reset')
                                elif halt:
                                    command.append('keep')
                                if halt:
                                    command.append('halt')
                                commands.append(command[1:])
                # Keep every image intact until the harness has consumed the
                # batch; each record still constructs and resets a fresh DUT.
                records = '\n'.join(encode_batch_record(command)
                                    for command in commands) + '\n'
                result = subprocess.run([str(exe), '--batch'], input=records,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0,
                                 f'{algorithm=} {timing=}\n' + result.stdout + result.stderr)
                self.assertEqual(result.stdout, f'batch-ok {len(commands)}\n')
