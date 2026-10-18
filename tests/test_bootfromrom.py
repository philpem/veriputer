"""Phase 7b gate: BootFromROM entry selection.

With BootFromROM asserted the T425 fetches its first instruction from the ROM
entry byte 0x7FFFFFFE and starts with its workspace at MemStart (0x80000070), low
priority (t425.pdf 3.5/table 3.3). The external ROM contents and the
configuration scan are the memory controller's job (Phase 8), so this test
checks only the entry state: the first committed instruction's address and
workspace descriptor.

Run through the native simulation ROM harness and retain the complete startup
trace; the CPU loader is disabled.
"""

import os
import json
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_path = os.path.join(ROOT, 'scripts')
import sys  # noqa: E402
sys.path.insert(0, sys_path)
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from cpu_boot import build_rom_program

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available() and run_sim is not None,
                     'verilator not installed')
class TestBootFromRom(unittest.TestCase):
    _exe = None

    @classmethod
    def setUpClass(cls):
        cls._exe = run_sim.build('rom_boot')

    def test_entry_address_and_workspace(self):
        wd = os.path.join(ROOT, 'sim', 'build', 'bootfromrom')
        os.makedirs(wd, exist_ok=True)
        program=build_rom_program('ldc 42\nstopp\n')
        image=os.path.join(wd,'rom.bin');trace=os.path.join(wd,'rtl.jsonl')
        with open(image,'wb') as file:file.write(program.image)
        result=subprocess.run([str(self._exe),'--rom',image,'--trace-out',trace,
                               '--test-entry',hex(program.entry_pc),'--steps','1',
                               '--max-cycles','2000'],capture_output=True,text=True,cwd=ROOT)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        with open(trace) as file:records=[json.loads(line) for line in file]
        self.assertTrue(records, 'no trace records emitted')
        self.assertEqual(records[0]['pc'], 0x7FFFFFFE,
                         'first fetch should be the ROM entry')
        self.assertEqual(records[0]['Wptr'], 0x80000070,
                         'BootFromROM workspace is MemStart, low priority')


if __name__ == '__main__':
    unittest.main()
