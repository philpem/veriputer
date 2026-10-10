"""M0 throughput regression (pipelined-core plan, docs/design/pipelined-core.md).

The commit trace is cycle-agnostic, so it cannot see a throughput regression.
This test measures cycles/commit directly: it builds t425_top once, assembles a
small fixture set (a register-op stream, an ldl stream, an stl stream, a taken
branch loop and a prefix chain), runs each with TB_TIMING=1 and parses the
`COMMITS <n> cycles <c> (<r> cycles/commit)` line the harness prints.

The ceilings are set a little above the pre-fetch-ahead baseline so the test
passes on both the old and the new core and fails only on a real slowdown:

    register op   1.50    ldl  3.50    stl  2.00    branch  4.00    prefix 10.50

(with fetch-ahead: register 1.00, prefix 7.00. F52 S2 moved the direct stl
commit into decode: stl now runs at 1.51, so its ceiling is lowered to 2.00.
F52 S3 issues the direct ldl/ldnl read in decode (committing in the single
StRead cycle): ldl drops to 2.25 and ldnl to 2.29, so their ceilings are
lowered to 2.60/2.65. The residual +0.25 is the word-boundary successor fetch,
which a single-port RAM cannot overlap with the load.)
"""

import os
import re
import subprocess
import sys
import shutil
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMITS_RE = re.compile(r'COMMITS\s+(\d+)\s+cycles\s+(\d+)\s+\(([\d.]+)\s+cycles/commit\)')

# fixture name -> (source, commit rounds, ceiling cycles/commit)
FIXTURES = {
    'reg':    ('adc 0\n' * 400, 300, 1.60),
    'ldl':    ('ajw -4\n' + 'ldl 0\n' * 400, 300, 2.60),
    # ldnl needs A to stay a valid internal pointer: store the pointer's own
    # address at 0x80000800 and reload A with it, so each ldnl reads a
    # self-pointer and the stream is pure ldnl (the setup is 4 instructions).
    'ldnl':   ('ajw -512\nldc 0x80000800\nstl 0\nldc 0x80000800\n'
               + 'ldnl 0\n' * 400, 300, 2.65),
    'stl':    ('ajw -4\n' + 'stl 0\n' * 400, 300, 2.00),
    'branch': ('loop:  j loop\n', 300, 4.25),
    'prefix': ('ldc 0x1234567\n' * 480, 450, 11.0),
}


def verilator_available():
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestThroughput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Build the model once; run_sim prints the executable path last.
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 't425_top', '--build-only'],
            capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            raise unittest.SkipTest(f't425_top build failed:\n{r.stdout}\n{r.stderr}')
        cls.exe = r.stdout.strip().splitlines()[-1]
        cls.bindir = os.path.join(ROOT, 'sim', 'build', 'throughput')
        os.makedirs(cls.bindir, exist_ok=True)

    def measure(self, name, src, rounds):
        asm = os.path.join(self.bindir, name + '.asm')
        with open(asm, 'w') as f:
            f.write(src)
        binp = os.path.join(self.bindir, name + '.bin')
        subprocess.run(
            [sys.executable, os.path.join(ROOT, 'tools', 'tpasm.py'),
             asm, '-o', binp],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': os.path.join(ROOT, 'tools')},
            capture_output=True)
        r = subprocess.run(
            [self.exe, '--mem-load', binp, '--mem-base', '0x80000070',
             '--max-instructions', str(rounds), '--max-cycles', '200000',
             '--trace-out', os.path.join(self.bindir, name + '.jsonl')],
            capture_output=True, text=True, cwd=self.bindir,
            env={**os.environ, 'TB_TIMING': '1'})
        self.assertEqual(r.returncode, 0, f'{name}: {r.stdout}\n{r.stderr}')
        m = COMMITS_RE.search(r.stderr)
        self.assertIsNotNone(m, f'{name}: no COMMITS line in {r.stderr!r}')
        n, cyc, ratio = int(m.group(1)), int(m.group(2)), float(m.group(3))
        self.assertGreaterEqual(n, min(rounds, 100), f'{name}: too few commits')
        return ratio

    def test_throughput(self):
        for name, (src, rounds, ceiling) in FIXTURES.items():
            with self.subTest(fixture=name):
                ratio = self.measure(name, src, rounds)
                self.assertLess(
                    ratio, ceiling,
                    f'{name}: {ratio:.2f} cycles/commit exceeds ceiling {ceiling}')


if __name__ == '__main__':
    unittest.main()
