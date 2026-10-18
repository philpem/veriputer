"""Cross-core link-boot gate: core0 bootstraps core1 over the soc2 link.

core0 boots through its external Link0 endpoint and runs a sender that hard-outs the
bootstrap byte stream [N, code...] on its Link1. soc2.v cross-wires
core0.Link1 <-> core1.Link2 with no glue; core1 (boot_en high, no RAM image)
has its engine boot receiver consume the stream, count-load it to MemStart and
start it there.

The test assembles core1.asm, appends its exact bootstrap stream after
core0.asm's sender code, and runs the cross-core RTL against the two-core
golden co-simulation (tools/golden_trace_soc2_boot.py). Both per-core commit
traces must agree record-for-record (boot DMA is invisible to the trace, like
the existing soc2_exchange test), and the golden sink asserts the bytes that
actually crossed the link equal core1's intended image.
"""

import json
import os
import re
import subprocess
import sys
import unittest

from tests.soc2_utils import artifact_directory

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, 'tests', 'channels', 'soc2_boot')
REC_RE = re.compile(r'core0 (\d+) records, core1 (\d+) records')


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestSoc2Boot(unittest.TestCase):
    def assemble(self, name, bindir):
        src = os.path.join(CORPUS, name + '.asm')
        out = os.path.join(bindir, 'soc2_boot_' + name + '.bin')
        subprocess.run(
            [sys.executable, os.path.join(ROOT, 'tools', 'tpasm.py'), src,
             '-o', out, '-l', out + '.lst'],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': os.path.join(ROOT, 'tools')})
        with open(out, 'rb') as f:
            return out, f.read()

    def test_cross_core_link_boot(self):
        bindir = str(artifact_directory(self.id()))
        os.makedirs(bindir, exist_ok=True)

        # core1's program is the source of truth; core0's image carries the
        # bootstrap stream [N, code...] appended right after its sender code
        # (the `data` label sits at the end of core0.asm).
        _c1_path, code = self.assemble('core1', bindir)
        c0_path, c0_base = self.assemble('core0', bindir)
        stream = bytes([len(code)]) + code
        c0_img = os.path.join(bindir, 'soc2_boot_core0.bin')
        with open(c0_img, 'wb') as f:
            f.write(c0_base + stream)
        # the appended stream is what core0 actually outputs; sanity-check it
        self.assertEqual(stream[0], len(code))

        wd = os.path.join(bindir, 'soc2_boot')
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'soc2_boot',
             '--prog', c0_img, '--prog2', _c1_path,
             '--entry', '0x80000070', '--wptr', '0x80001000',
             '--steps', '400', '--golden', '--workdir', wd],
            capture_output=True, text=True, cwd=ROOT)
        with open(os.path.join(wd, 'runner.log'), 'w') as log:
            log.write(r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0,
                         f'soc2_boot: {r.stdout}\n{r.stderr}')
        m = REC_RE.search(r.stdout)
        self.assertIsNotNone(m, r.stdout)
        n0, n1 = int(m.group(1)), int(m.group(2))
        self.assertGreater(n0, 0)
        self.assertGreater(n1, 0)

        # the exact byte stream that crossed the link equals core1's image
        with open(os.path.join(wd, 'boot_stream.json')) as f:
            boot = json.load(f)
        self.assertTrue(boot['done'])
        self.assertEqual(boot['stream'], list(stream),
                         'the bootstrap stream that crossed the link differs '
                         'from core1\'s intended image')

        # core1 really ran the transferred code: its traced writes include the
        # two constants from core1.asm, written after the count-load.
        with open(os.path.join(wd, 'rtl1.jsonl')) as f:
            recs = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(recs[0]['pc'], 0x80000070)   # started at MemStart
        got = {w[2] for rec in recs for w in rec['writes']}
        self.assertIn(0x12345678, got,
                      'core1 did not write the transferred constant #1')
        self.assertIn(0xC0FFEE00, got,
                      'core1 did not write the transferred constant #2')


if __name__ == '__main__':
    unittest.main()
