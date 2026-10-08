"""Phase 4d-2: occam bootstrap-image (VIRTUAL.IN%) linkage.

Documents and pins the finding in FINDINGS F14: a plain `in ? x` on a
PROC-parameter channel is compiled to a reference to the external symbol
VIRTUAL.IN%, which `ilink` resolves from `virtual.lib` and links into the
image. So VIRTUAL.IN% is supplied at link/config time, not decoded by the
core.

`tests/occam/vchan.occ` nests a PROC that takes a `CHAN OF INT` and does
`in ? x`; `tests/occam/compute.occ` has no channels. The test builds both
with the D7205A toolchain and inspects the linked `*.cah`:

  * vchan.cah records `LIB virtual.lib ... : VIRTUAL.IN%` (routine spliced in);
  * compute.cah contains no VIRTUAL.IN%.

It also pins the `.btl` wire-image format: the first byte is the engine's
count byte (240 = 0xF0), so a real bootstrap image is a count-load of 240
bytes followed by the loader's input stream.

Skipped when the toolchain is not installed (the D7205A tools run through the
pahihu t4 emulator; see docs/verification.md).
"""

import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D7205 = os.path.expanduser('~/d7205')
T4BIN = os.path.expanduser('~/.local/opt/t4/bin/t4lnx64')


def toolchain_available():
    return (os.path.exists(os.path.join(D7205, 'itools', 'oc')) and
            os.path.exists(T4BIN) and shutil.which('bash') is not None)


@unittest.skipUnless(toolchain_available(), 'D7205A occam toolchain not installed')
class TestOccamVirtualLinkage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = os.path.join(ROOT, 'sim', 'build', 'occam')
        for name in ('compute', 'vchan'):
            r = subprocess.run(['bash', os.path.join(ROOT, 'scripts',
                                                     'build_occam.sh'), name],
                               capture_output=True, text=True, cwd=ROOT)
            if r.returncode != 0 or not os.path.exists(
                    os.path.join(cls.out, name + '.btl')):
                raise unittest.SkipTest(
                    f'build_occam.sh {name} failed: {r.stdout}\n{r.stderr}')

    def test_vchan_links_virtual_routine(self):
        with open(os.path.join(self.out, 'vchan.cah'), 'rb') as f:
            cah = f.read()
        self.assertIn(b'VIRTUAL.IN%', cah,
                      'PROC-parameter `in` should reference VIRTUAL.IN%')
        self.assertIn(b'virtual.lib', cah,
                      'VIRTUAL.IN% should be resolved from virtual.lib')

    def test_compute_has_no_virtual_routine(self):
        with open(os.path.join(self.out, 'compute.cah'), 'rb') as f:
            cah = f.read()
        self.assertNotIn(b'VIRTUAL.IN%', cah,
                         'a channel-free program should not pull virtual.lib')

    def test_btl_is_a_count_load(self):
        with open(os.path.join(self.out, 'compute.btl'), 'rb') as f:
            btl = f.read()
        self.assertGreater(btl[0], 1, 'first byte is the engine count byte')
        self.assertEqual(btl[0], 240, 'compute.btl primary bootstrap is 240 bytes')


if __name__ == '__main__':
    unittest.main()
