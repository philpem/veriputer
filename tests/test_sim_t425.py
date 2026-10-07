"""Phase 2a gate: t425_top trace-equivalence vs the golden model.

For every tests/asm/*.asm: assemble, run golden model for N steps, run the
RTL for N instructions, diff commit traces (including per-instruction writes).
"""

import glob
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STEPS_RE = re.compile(r';\s*steps=(\d+)')


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestT425Golden(unittest.TestCase):
    def check(self, asm_path):
        stem = os.path.splitext(os.path.basename(asm_path))[0]
        if stem.startswith('timer_'):
            raise unittest.SkipTest('timer_* needs the Phase 3c RTL timers')
        with open(asm_path) as f:
            src = f.read()
        m = STEPS_RE.search(src)
        steps = int(m.group(1)) if m else 80

        bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(bindir, exist_ok=True)
        asm_out = os.path.join(bindir, stem + '.lst')
        bin_path = os.path.join(bindir, stem + '.bin')
        subprocess.run(
            [sys.executable, os.path.join(ROOT, 'tools', 'tpasm.py'),
             asm_path, '-o', bin_path, '-l', asm_out],
            check=True, cwd=ROOT, env={**os.environ, 'PYTHONPATH': os.path.join(ROOT, 'tools')})

        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 't425_top', '--prog', bin_path,
             '--steps', str(steps), '--golden',
             '--workdir', os.path.join(ROOT, 'sim', 'build', stem)],
            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0,
                         f'{stem}: {r.stdout}\n{r.stderr}')
        self.assertIn('PASS', r.stdout)

    def test_corpus(self):
        # tests/asm = integer core; tests/sched = scheduler corpus (Phase 3b)
        patterns = [os.path.join(ROOT, 'tests', 'asm', '*.asm'),
                    os.path.join(ROOT, 'tests', 'sched', '*.asm'),
                    os.path.join(ROOT, 'tests', 'timer', '*.asm')]
        for pattern in patterns:
            for asm_path in sorted(glob.glob(pattern)):
                with self.subTest(asm=os.path.basename(asm_path)):
                    self.check(asm_path)


if __name__ == '__main__':
    unittest.main()
