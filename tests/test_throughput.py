"""M0 throughput regression (pipelined-core plan, docs/architecture.md).

The commit trace is cycle-agnostic, so it cannot see a throughput regression.
This test measures cycles/commit directly: it builds t425_top once, assembles a
small fixture set (register ops, ldc, ldl, ldnl, stl, stnl, a taken branch loop
and a prefix chain), link-boots each and measures the payload retirement
window reported by the harness. Complete startup traces remain in JSONL.

F54/S5 gives the instruction fetch its own RAM port, so a word-boundary fetch is
always hidden and every op takes its EXACT datasheet per-op integer cycle count
from internal RAM, independent of word alignment. The test asserts that
directly: each fixture is run at two commit counts STEP apart and the
*steady-state* delta (c2 - c1) must equal `cycles_per_commit * STEP` exactly, so
a fractional average or an alignment-dependent boundary penalty fails the test.
(The absolute cycles/commit includes a small fixed startup cost, so a delta -
not the average - is what proves the integer rate.)

    adc/ldc 1   stl 1   ldl 2   ldnl 2   stnl 2   taken j 3   prefix ldc 7

CAVEAT (FINDINGS F55; docs/architecture.md). The datasheet integer is
the instruction's EXECUTION latency, not a sustained rate. The real T425
internal RAM is single-access-per-cycle (Inmos patent US4724517: one shared
memory interface; T805/T425 datapath figures: one RAM, one address bus), so a
pure back-to-back store stream sustains ~1.25 cycles/instruction - the datasheet
`stl` 1 hides the fetch in spare bandwidth. S5 hides the fetch on a dedicated
port and is therefore FASTER than silicon on store streams. So the register,
load and branch integers below are silicon-exact, while the pure-store `stl`
1.00 is S5's model rate (silicon ~1.25), and `stnl` 2 is likewise S5's model
rate. Asserted as the model rate to keep S5's behaviour pinned.
"""

import os
import json
import re
import subprocess
import sys
import shutil
import unittest
from pathlib import Path

from cpu_boot import build_link_image
from scripts.run_sim import build, diff_traces, project
from scripts.run_link import golden_trace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMITS_RE = re.compile(r'test_records=(\d+).*test_cycles=(\d+)')

# steady-state window: the rate over these two runs must be exactly the integer
ROUND_A = 300
STEP = 100

# fixture name -> (source, cycles/commit model rate; see the caveat above)
FIXTURES = {
    'reg':    ('adc 0\n' * 400, 1),
    'ldc':    ('ldc 5\n' * 400, 1),
    'ldl':    ('ajw -4\n' + 'ldl 0\n' * 400, 2),
    # ldnl needs A to stay a valid internal pointer: store the pointer's own
    # address at 0x80000800 and reload A with it, so each ldnl reads a
    # self-pointer and the stream is pure ldnl (the setup is 4 instructions).
    'ldnl':   ('ajw -512\nldc 0x80000800\nstl 0\nldc 0x80000800\n'
               + 'ldnl 0\n' * 400, 2),
    'stl':    ('ajw -4\n' + 'stl 0\n' * 400, 1),
    # stnl: A and C hold an internal pointer, B the stored value, so
    # `stnl 0` (mem[A] := B; A := C) is a self-sustaining pure-stnl stream.
    'stnl':   ('ldc 0x80000800\nldc 5\nldc 0x80000800\n' + 'stnl 0\n' * 400, 2),
    'branch': ('loop:  j loop\n', 3),
    'prefix': ('ldc 0x1234567\n' * 480, 7),
}


def verilator_available():
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestThroughput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = str(build('cpu_link_boot'))
        cls.bindir = os.path.join(ROOT, 'sim', 'build', 'throughput')
        os.makedirs(cls.bindir, exist_ok=True)

    def assemble(self, name, src):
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
        Path(binp + '.boot').write_bytes(build_link_image(Path(binp).read_bytes()).stream)
        return binp

    def measure(self, name, binp, instructions):
        output = os.path.join(self.bindir, f'{name}-{instructions}.jsonl')
        r = subprocess.run(
            [self.exe, '--link-stream', binp + '.boot', '--entry-visits', '2',
             '--test-entry', '0x80000070', '--steps', str(instructions),
             '--max-cycles', '200000', '--trace-out', output],
            capture_output=True, text=True, cwd=self.bindir)
        self.assertEqual(r.returncode, 0, f'{name}: {r.stdout}\n{r.stderr}')
        records = [json.loads(line) for line in Path(output).read_text().splitlines()]
        startup = golden_trace(build_link_image(Path(binp).read_bytes()), 0)
        self.assertEqual(diff_traces(project(records[:len(startup)]), startup), [])
        self.assertEqual(records[len(startup)]['pc'], 0x80000070)
        self.assertEqual(len(records) - len(startup), instructions)
        m = COMMITS_RE.search(r.stdout)
        self.assertIsNotNone(m, f'{name}: no payload timing in {r.stdout!r}')
        return int(m.group(1)), int(m.group(2))

    def test_throughput(self):
        for name, (src, per_commit) in FIXTURES.items():
            with self.subTest(fixture=name):
                binp = self.assemble(name, src)
                n1, c1 = self.measure(name, binp, ROUND_A)
                n2, c2 = self.measure(name, binp, ROUND_A + STEP)
                self.assertEqual(n2 - n1, STEP,
                                 f'{name}: expected {STEP} more commits, '
                                 f'got {n2} - {n1}')
                self.assertEqual(
                    c2 - c1, per_commit * STEP,
                    f'{name}: steady-state rate {(c2 - c1) / STEP:.3f} '
                    f'cycles/commit, model rate {per_commit}')

    def test_byte_load_lanes_values_and_rate(self):
        # Three one-byte opcodes rotate LB through every instruction lane.
        # Native timing uses the direct two-cycle data port. The accurate
        # profile retains the routed path and its measured alignment effects.
        # Twelve commits cover four triplets and every instruction lane.
        for timing, cycles_per_group in ((0, 16), (1, 23)):
            self.exe = str(build('cpu_link_boot', accurate_instruction_timing=timing))
            for lane in range(4):
                with self.subTest(timing=timing, lane=lane):
                    name = f'lb-{timing}-{lane}'
                    source = ('ajw -4\nldc 0xd4c3b2a1\nstl 0\n' +
                              f'ldlp 0\nadc {lane}\nlb\n' * 150)
                    binary = self.assemble(name, source)
                    _, first = self.measure(name, binary, 300)
                    _, second = self.measure(name, binary, 396)
                    self.assertEqual(second - first, 8 * cycles_per_group)
                    trace = Path(self.bindir, f'{name}-396.jsonl')
                    records = [json.loads(line) for line in trace.read_text().splitlines()]
                    loads = [row for row in records if row['fn'] == 15 and row['op'] == 1]
                    self.assertGreater(len(loads), 100)
                    self.assertEqual({row['A'] for row in loads},
                                     {(0xd4c3b2a1 >> (8 * lane)) & 255})
                    self.assertEqual({row['pc'] % 4 for row in loads}, {0, 1, 2, 3})


if __name__ == '__main__':
    unittest.main()
