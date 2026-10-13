"""Phase 7b gate: BootFromROM entry selection.

With BootFromROM asserted the T425 fetches its first instruction from the ROM
entry byte 0x7FFFFFFE and starts with its workspace at MemStart (0x80000070), low
priority (t425.pdf 3.5/table 3.3). The external ROM contents and the
configuration scan are the memory controller's job (Phase 8), so this test
checks only the entry state: the first committed instruction's address and
workspace descriptor.

Run through the t425_top Verilator model with --bootfromrom; no image is
loaded, so the external stub answers with zero (a well-defined placeholder).
"""

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_path = os.path.join(ROOT, 'scripts')
import sys  # noqa: E402
sys.path.insert(0, sys_path)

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
        cls._exe = run_sim.build('t425_top')

    def test_entry_address_and_workspace(self):
        wd = os.path.join(ROOT, 'sim', 'build', 'bootfromrom')
        os.makedirs(wd, exist_ok=True)
        records, _mem = run_sim.run(
            't425_top', self._exe, wd,
            ['--bootfromrom', '--max-instructions', '1', '--max-cycles', '200'])
        self.assertTrue(records, 'no trace records emitted')
        self.assertEqual(records[0]['pc'], 0x7FFFFFFE,
                         'first fetch should be the ROM entry')
        self.assertEqual(records[0]['Wptr'], 0x80000070,
                         'BootFromROM workspace is MemStart, low priority')


if __name__ == '__main__':
    unittest.main()
