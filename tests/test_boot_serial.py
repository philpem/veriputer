"""Phase 4d-2 gate: top-level serial boot integration.

Unlike tests/test_boot.py (boot over the parallel link byte lane), this runs
the REAL t425_top boot path behind the Phase 4c bit-serial serializer
`link_serial`: the host peer's bytes are framed onto the wire by a second
`link_serial` and cross-wired to physical Link0 of the core. Every bootstrap
byte therefore crosses the wire as Inmos start/data/stop frames before the
engine loads it.

`tb/tb_boot_serial.v` wires the two serializers and the core; the harness
`tb/tb_boot_serial.cpp` speaks the t425.pdf 3.5/3.6 control-byte protocol on
the host's parallel side. The resulting CPU commit trace is diffed against
the same golden oracle as the parallel boot path (`tools/golden_boot_trace.py`)
- identical records prove the serial transport delivered every byte intact.

Covered:
  * count-load then execute over the serial wire (golden trace diff);
  * a poke/peek round trip, proving the core->host direction carries the
    reply bytes (the "serial boot" style iserver read-back);
  * natural framing: the peek reply bytes carry varied bit patterns, which
    exercises the serializer's back-to-back byte handshake (a stale sample
    would duplicate a byte - the bug this test was written against).
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))


def verilator_available():
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestBootSerialRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = os.path.join(ROOT, 'tools')
        cls.bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(cls.bindir, exist_ok=True)
        cls.prog_src = os.path.join(ROOT, 'tests', 'boot', 'boot_exec.asm')
        cls.prog_bin = os.path.join(cls.bindir, 'boot_serial_exec.bin')
        subprocess.run(
            [sys.executable, os.path.join(cls.tools, 'tpasm.py'), cls.prog_src,
             '-o', cls.prog_bin, '-l', cls.prog_bin + '.lst'],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': cls.tools})

    def run_sim(self, args, wd):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'boot_serial', '--workdir', wd, *args],
            capture_output=True, text=True, cwd=ROOT)

    def test_count_load_then_execute_over_serial(self):
        wd = os.path.join(self.bindir, 'boot_serial_exec')
        r = self.run_sim(['--prog', self.prog_bin, '--steps', '12',
                          '--golden', '--entry', '0x80000070'], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        self.assertIn('PASS', r.stdout)

        # the loaded program's two writes must be visible in the RTL trace
        with open(os.path.join(wd, 'rtl.jsonl')) as f:
            recs = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(recs), 7)
        self.assertEqual(recs[0]['pc'], 0x80000070)     # started at MemStart
        got = {w[2] for rec in recs for w in rec['writes']}
        self.assertIn(0xDEADBEEF, got)
        self.assertIn(0x600DBEEF, got)

    def test_count_load_golden_records_identical(self):
        """The serial trace must match the parallel/golden boot trace exactly,
        proving no byte was lost or duplicated on the wire."""
        wd = os.path.join(self.bindir, 'boot_serial_golden')
        r = self.run_sim(['--prog', self.prog_bin, '--steps', '12',
                          '--golden', '--entry', '0x80000070'], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        with open(os.path.join(wd, 'golden.jsonl')) as f:
            golden = [json.loads(line) for line in f if line.strip()]
        with open(os.path.join(wd, 'rtl.jsonl')) as f:
            rtl = [json.loads(line) for line in f if line.strip()]
        # (run_sim already diffs; this pins the record-level equality in the
        # unit test as well)
        self.assertEqual(len(rtl), len(golden))
        for g, r in zip(golden, rtl):
            for k in ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes'):
                self.assertEqual(r.get(k), g.get(k),
                                 f'trace field {k}: rtl={r.get(k)} golden={g.get(k)}')

    def test_poke_peek_over_serial(self):
        """A word poked by the host is read back with a peek; the reply
        crosses the wire bit-serially in the core->host direction. Varied
        byte patterns catch a stale-sampled duplicate on the reply lane."""
        wd = os.path.join(self.bindir, 'boot_serial_peek')
        os.makedirs(wd, exist_ok=True)
        peek_out = os.path.join(wd, 'peeks.json')
        r = self.run_sim(['--poke', '0x80000F00:0x12345678',
                          '--poke', '0x80000F04:0x00000001',
                          '--poke', '0x80000F08:0xFFFFFFFF',
                          '--peek', '0x80000F00',
                          '--peek', '0x80000F04',
                          '--peek', '0x80000F08',
                          '--peek', '0x80000F0C',
                          '--peek-out', peek_out,
                          '--entry', '0x80000070', '--steps', '1'], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        with open(peek_out) as f:
            peeks = json.load(f)
        self.assertEqual(peeks['80000f00'], 0x12345678)
        self.assertEqual(peeks['80000f04'], 0x00000001)
        self.assertEqual(peeks['80000f08'], 0xFFFFFFFF)
        self.assertEqual(peeks['80000f0c'], 0)          # untouched


if __name__ == '__main__':
    unittest.main()
