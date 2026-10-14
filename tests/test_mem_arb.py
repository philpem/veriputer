"""Stage B2 gate: mem_arb CPU/engine arbitration.

Builds the self-checking Verilator harness (tb/tb_mem_arb.cpp +
tb/tb_mem_arb.v) against rtl/t425/memory/mem_arb.v and runs it. The harness asserts
the contract the t425_top integration tests cannot reach, because inside
t425_top the CPU freezes while it pumps the engine so the two masters never
contend: CPU priority on a tie, no starvation, and no preemption of an
in-flight transfer.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available() and run_sim is not None,
                     'verilator not installed')
class TestMemArb(unittest.TestCase):
    _exe = None

    @classmethod
    def setUpClass(cls):
        cls._exe = run_sim.build('mem_arb')

    def test_arbitration(self):
        r = subprocess.run([self._exe], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0,
                         f'mem_arb harness failed:\n{r.stdout}\n{r.stderr}')
        self.assertIn('all checks passed', r.stdout)


if __name__ == '__main__':
    unittest.main()
