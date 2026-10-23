"""Counted SHL/SHR core integration, with an independent edge scoreboard.

T425 datasheet 11.1.3/Table 11.11: basic operation takes n+2 processor
cycles; prefixes cost additional cycles. t414b.occ 1375-1399 defines logical
zero-fill and zero results for counts at least the word width.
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


def image(count, value, right=False, alignment=0, error=False):
    prefix, _ = assemble(('seterr\n' if error else 'testerr\n') +
                         f'ldc 0x13579bdf\nldc {value}\nldc {count}\n')
    # Redundant zero prefixes preserve the operand stack and make the final
    # opcode land in each byte position. No padding instruction consumes A.
    padding = (alignment - (len(prefix) + 1)) % 4
    opcode = bytes([0x20] * padding + [0x24, 0xf0 if right else 0xf1])
    suffix, _ = assemble('testerr\nstopp\n')
    return prefix + opcode + suffix


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestShiftCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='shift-core-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.exe = cls.work / 'obj/shift_core_sim'
        command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                   '-Wno-fatal', '-I'+str(ROOT/'rtl/t425'), '--public-flat-rw', '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                   '-GSHIFT_ALGORITHM=0', '-GSELF_TICK=0',
                   '--Mdir', str(cls.work / 'obj'), '-o', 'shift_core_sim',
                   '-CFLAGS', '-std=c++17',
                   *map(str, sorted(all_sources(ROOT))),
                   str(ROOT / 'tb/tb_t425_shift_core.cpp')]
        cls.exe = build_model(command)

    def run_image(self, count, value, right, alignment, error, reset=False):
        binary = self.work / 'program.bin'
        binary.write_bytes(image(count, value, right, alignment, error))
        binary.with_name(binary.name + '.boot').write_bytes(
            build_link_image(binary.read_bytes()).stream)
        command = [str(self.exe), str(binary), str(count), str(value),
                   str(int(right)), str(alignment), str(int(error))]
        if reset:
            restart = self.work / 'restart.bin'
            restart.write_bytes(image(1, 0x2468ace1))
            restart.with_name(restart.name + '.boot').write_bytes(
                build_link_image(restart.read_bytes()).stream)
            command.append(str(restart))
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_values_latency_alignment_and_timer(self):
        for right in (False, True):
            for count in (0, 1, 31, 32, 33, 1000):
                for value in (0x80000000, 0xffffffff, 0x89abcdef):
                    for alignment in range(4):
                        with self.subTest(right=right, count=count,
                                          value=value, alignment=alignment):
                            self.run_image(count, value, right, alignment,
                                           error=bool(alignment & 1))

    def test_reset_cancels_full_unsigned_count(self):
        for right in (False, True):
            with self.subTest(right=right):
                self.run_image(0xffffffff, 0x80000001, right, 3, True,
                               reset=True)


if __name__ == '__main__':
    unittest.main()
