"""Phase 4b gate: two-core SoC trace-equivalence.

Assembles the two soc2_exchange images, runs the cross-wired two-core RTL
(rtl/simulation/soc2.v) and the two-core golden co-simulation, and asserts both
per-core commit traces agree record-for-record. Also checks the payload
actually crossed the link: core1's trace must contain the write of the
sender's first source word.
"""

import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, 'tests', 'channels', 'soc2_exchange')
REC_RE = re.compile(r'core0 (\d+) records, core1 (\d+) records')


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestSoc2Exchange(unittest.TestCase):
    def test_two_core_exchange(self):
        bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(bindir, exist_ok=True)
        tools = os.path.join(ROOT, 'tools')
        bins = []
        for core in ('core0', 'core1'):
            src = os.path.join(CORPUS, core + '.asm')
            out = os.path.join(bindir, 'soc2_' + core + '.bin')
            subprocess.run(
                [sys.executable, os.path.join(tools, 'tpasm.py'), src,
                 '-o', out, '-l', out + '.lst'],
                check=True, cwd=ROOT, env={**os.environ, 'PYTHONPATH': tools})
            bins.append(out)

        wd = os.path.join(bindir, 'soc2_exchange')
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'soc2',
             '--prog', bins[0], '--prog2', bins[1],
             '--entry', '0x80000070', '--entry2', '0x80000070',
             '--wptr', '0x80001000', '--wptr2', '0x80001000',
             '--steps', '400', '--golden', '--workdir', wd],
            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0,
                         f'soc2_exchange: {r.stdout}\n{r.stderr}')
        m = REC_RE.search(r.stdout)
        self.assertIsNotNone(m, r.stdout)
        n0, n1 = int(m.group(1)), int(m.group(2))
        self.assertGreater(n0, 0)
        self.assertGreater(n1, 0)

        # payload check: core1 read back 0x11223344 (word 0 from core0)
        with open(os.path.join(wd, 'rtl1.jsonl')) as f:
            recs = [json.loads(line) for line in f if line.strip()]
        got = {w[2] for rec in recs for w in rec['writes']}
        self.assertIn(0x11223344, got,
                      'core1 did not record the received word 0x11223344')
        self.assertIn(0x55667788, got,
                      'core1 did not record the received word 0x55667788')


if __name__ == '__main__':
    unittest.main()
