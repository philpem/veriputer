"""Intentional hardware latches must fail the actual lint and synthesis gates."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LatchGateRejection(unittest.TestCase):
    def run_gate(self, target):
        with tempfile.TemporaryDirectory(prefix='transputer-latch-gate-') as temporary:
            source = Path(temporary) / 'probe.v'
            source.write_text(
                'module t425_top(input wire en, input wire d, output reg q);\n'
                'always @* if (en) q = d;\nendmodule\n')
            result = subprocess.run(
                ['make', '--no-print-directory', target, 'CORE_RTL='+str(source)],
                cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
        return result.stdout+result.stderr

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
    def test_lint_rejects_latch_despite_nonfatal_other_warnings(self):
        self.assertIn('%Error-LATCH:', self.run_gate('lint'))

    @unittest.skipUnless(shutil.which('yosys'), 'Yosys required')
    def test_synthesis_rejects_mapped_latch_that_check_accepts(self):
        output = self.run_gate('synth-check')
        self.assertIn('Assertion failed: selection is not empty', output)
        self.assertIn('latch', output.lower())
