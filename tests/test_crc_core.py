"""Independent CRC architecture, accepted-decode timing, and reset scoreboard.

ACWG 8.2/F.4: process data MSB first using generator feedback from the
accumulator's high bit. Serial basic operation takes 35/11 processor cycles;
parallel mode commits at decode. Prefix/fetch overhead is excluded.
"""
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import build_model

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tpasm import assemble
from cpu_boot import build_link_image

ROOT = Path(__file__).resolve().parents[1]


def image(seed, data, generator, byte=False, alignment=0, error=False):
    prefix, _ = assemble(('seterr\n' if error else 'testerr\n') +
                         f'ldc {generator}\nldc {seed}\nldc {data}\n')
    padding = (alignment - (len(prefix) + 1)) % 4
    opcode = bytes([0x20] * padding + [0x27, 0xf5 if byte else 0xf4])
    suffix, _ = assemble('testerr\nstopp\n')
    return prefix + opcode + suffix


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestCrcCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='crc-core-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.executables = {}
        for algorithm in (0, 1):
            obj = cls.work / f'obj{algorithm}'
            executable = obj / 'crc_core_sim'
            command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                       '-Wno-fatal', '-I'+str(ROOT/'rtl/t425'), '--public-flat-rw',
                       '--top-module', 't425_top', '-GENABLE_OBSERVATION=1', f'-GCRC_ALGORITHM={algorithm}',
                       '-GSHIFT_ALGORITHM=1', '-GINCLUDE_T800_OPS=1', '-GSELF_TICK=0',
                       '--Mdir', str(obj), '-o', 'crc_core_sim',
                       '-CFLAGS', f'-std=c++17 -DCRC_TEST_ALGORITHM={algorithm}',
                       *map(str, sorted(all_sources(ROOT))),
                       str(ROOT/'tb/tb_t425_crc_core.cpp')]
            cls.executables[algorithm] = build_model(command)

    def run_image(self, algorithm, seed, data, generator, byte, alignment, error, reset=False):
        binary = self.work / 'program.bin'
        binary.write_bytes(image(seed, data, generator, byte, alignment, error))
        binary.with_name(binary.name + '.boot').write_bytes(
            build_link_image(binary.read_bytes()).stream)
        command = [str(self.executables[algorithm]), str(binary), str(seed), str(data),
                   str(generator), str(int(byte)), str(alignment), str(int(error))]
        if reset:
            restart = self.work / 'restart.bin'
            restart.write_bytes(image(0, 0x81000000, 0, True, 2, False))
            restart.with_name(restart.name + '.boot').write_bytes(
                build_link_image(restart.read_bytes()).stream)
            command.append(str(restart))
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_values_latency_alignment_timer_and_preserved_error(self):
        # Literals include an all-zero request (no early exit), high-bit
        # feedback, MSB-byte distinction, and nonstandard generators.
        cases = ((0, 0, 0), (0, 0x81123456, 0x04c11db7),
                 (0xffffffff, 0, 0), (0x80000000, 1, 1),
                 (0x13579bdf, 0x89abcdef, 0x80000000),
                 (0xffffffff, 0xffffffff, 0xffffffff),
                 (0x12345678, 0x87654321, 0xa55aa55a))
        for algorithm in (0, 1):
            for byte in (False, True):
                for seed, data, generator in cases:
                    for alignment in range(4):
                        with self.subTest(algorithm=algorithm, byte=byte, seed=seed,
                                          data=data, generator=generator, alignment=alignment):
                            self.run_image(algorithm, seed, data, generator, byte,
                                           alignment, bool(alignment & 1))

    def test_reset_cancels_pending_word_and_byte(self):
        for byte in (False, True):
            with self.subTest(byte=byte):
                self.run_image(0, 0xffffffff, 0x12345678, 0x04c11db7,
                               byte, 3, True, reset=True)
