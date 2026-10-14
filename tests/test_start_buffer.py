"""Software START polls a previously received nonwinning link byte.

Reference: Transputer Instruction Set Appendix section 2, printed pages 5-6,
11: START does not perform the other effects of pin Reset, and polls Link0
through Link3 for an already received byte. Datasheet 3.5 retention applies
until input; START's own bootstrap input is an eligible consumer.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestStartBufferedInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='start-buffer-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.exe = cls.work / 'obj/start_buffer_sim'
        command = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '1',
                   '-Wno-fatal', '--top-module', 't425_top',
                   '--Mdir', str(cls.work / 'obj'), '-o', 'start_buffer_sim',
                   '-CFLAGS', '-std=c++17',
                   *map(str, sorted(all_sources(ROOT))),
                   str(ROOT / 'tb/tb_start_buffer.cpp')]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def test_start_consumes_held_boot_control_once(self):
        # The first STL exposes the initial boot C through B; REV then puts
        # it in A for a store. The literals independently identify Link0 and
        # successful execution, without using a golden bootstrap model.
        program, _ = assemble('''stl 0
            rev
            ldc 0x80000f30
            stnl 0
            ldc 0x11223344
            ldc 0x80000f34
            stnl 0
            stopp
        ''')
        image = self.work / 'second.bin'
        image.write_bytes(program)
        result = subprocess.run([str(self.exe), str(image)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
