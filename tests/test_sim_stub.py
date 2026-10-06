"""Phase 1 gate: stub DUT runs under Verilator and its trace matches spec."""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stub_mem_expect():
    """Final memory image expected from the stub."""
    return json.dumps({
        "00000100": 286331153,
        "00000104": 572662306,
        "00000108": 858993459,
    })


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSimStub(unittest.TestCase):
    def test_stub_trace_and_memory(self):
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'tb_stub',
             '--expect', os.path.join(ROOT, 'tests', 'expected_stub.jsonl'),
             '--mem-expect', stub_mem_expect()],
            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('PASS', r.stdout)


if __name__ == '__main__':
    unittest.main()
