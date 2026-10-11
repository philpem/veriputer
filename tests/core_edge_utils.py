"""Reference-derived edge cases independent of golden/RTL agreement."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import run_sim


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class BaseCoreRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A build failure is a failure, not permission to skip RTL coverage.
        cls.exe = run_sim.build('t425_top')

    def run_source(self, source, steps, loopback=False):
        blob, _ = assemble(source)
        with tempfile.TemporaryDirectory(prefix='t425-edges-') as wd:
            binary = Path(wd) / 'program.bin'
            trace = Path(wd) / 'trace.jsonl'
            binary.write_bytes(blob)
            cmd = [self.exe, '--mem-load', str(binary), '--mem-base',
                   '0x80000070', '--max-instructions', str(steps),
                   '--max-cycles', '200000', '--trace-out', str(trace)]
            if loopback:
                cmd.append('--loopback')
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return [json.loads(line) for line in trace.read_text().splitlines()]
