"""Held hardware Reset repeats START; release captures live I/W exactly once."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tpasm import assemble
from tests.test_event_alt import build_harness


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class BootResetLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = build_harness('boot_reset_lifecycle')

    def test_running_stopped_and_polling_contexts(self):
        probe = assemble('stl 1\nstl 2\nstart\n')[0]
        for phase, adjust in [('running', -8), ('stopped', 8), ('polling', 16), ('empty', 24)]:
            terminal = 'start' if phase == 'polling' else ('stopp' if phase == 'empty' else 'loop: j loop')
            initial = assemble(f'ajw {adjust}\nseterr\nsethalterr\nsetj0break\n'
                               f'ldc 17\nldc 34\n{terminal}\n')[0]
            for analyse in (False, True):
                with self.subTest(phase=phase, analyse=analyse), tempfile.TemporaryDirectory() as directory:
                    first = Path(directory) / 'original-first.bin'
                    after = Path(directory) / 'original-probe.bin'
                    first.write_bytes(initial)
                    after.write_bytes(probe)
                    result = subprocess.run([self.exe, str(first), str(after), phase, str(int(analyse))],
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('FIRST_OPCODE_OK', result.stdout)
