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

from tests.soc2_utils import artifact_directory

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS = os.path.join(ROOT, 'tests', 'channels', 'soc2_exchange')
REC_RE = re.compile(r'core0 (\d+) records, core1 (\d+) records')


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestSoc2Exchange(unittest.TestCase):
    def test_two_core_exchange(self):
        bindir = str(artifact_directory(self.id()))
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
        with open(os.path.join(wd, 'runner.log'), 'w') as log:
            log.write(r.stdout + r.stderr)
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


class TestSoc2BootOracle(unittest.TestCase):
    def test_canonical_pair_entry_preserves_startup_and_running_clocks(self):
        from cpu_boot import MEM_START
        from device_ids import DEVICE_ID_T425_A
        from soc2_boot import canonical_machine
        from tpasm import assemble
        for entry in (MEM_START, MEM_START + 16):
            machine, program, boundary = canonical_machine(
                assemble('ldc 42\nstopp\n')[0], entry, 0x80000800,
                device_id=DEVICE_ID_T425_A)
            self.assertEqual(machine.Iptr, entry)
            self.assertEqual(machine.Wptr, 0x80000800)
            self.assertGreater(boundary, 0)
            self.assertEqual(len(machine.trace), boundary)
            self.assertTrue(any(row['writes'] for row in machine.trace))
            self.assertGreaterEqual(machine.ClockReg[0], boundary)
            clock = machine.ClockReg[0]
            machine.step()
            self.assertGreater(machine.ClockReg[0], clock)
            self.assertEqual(machine.trace[-1]['pc'], program.entry_pc)
        for entry, workspace in ((MEM_START+1, 0x80001000),
                                 (MEM_START, 0x80000801),
                                 (MEM_START, 0x80001004)):
            with self.subTest(entry=entry, workspace=workspace), self.assertRaises(ValueError):
                canonical_machine(b'\x40', entry, workspace, device_id=DEVICE_ID_T425_A)


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestSoc2BootContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts.run_sim import build
        cls.exe = build('soc2')

    def test_malformed_stream_metadata_limits_and_preload_fail_closed(self):
        from cpu_boot import build_link_image
        from pathlib import Path
        from tpasm import assemble
        directory = artifact_directory(self.id())
        image = build_link_image(assemble('ldc 42\nstopp\n')[0])
        complete = directory/'complete.btl'
        short = directory/'short.btl'
        truncated = directory/'truncated.btl'
        complete.write_bytes(image.stream)
        short.write_bytes(bytes((5, 0x40)))
        truncated.write_bytes(image.stream[:-1])
        standard = ['--link-stream', str(complete), '--link-stream2', str(complete),
                    '--max-cycles', '5000']
        cases = [([], 2),
                 (standard + ['--boot-core1'], 2),
                 (standard + ['--mem-load', str(complete)], 2),
                 (['--link-stream', str(complete), '--boot-core1', '--entry1', '0x80000070'], 2),
                 (['--link-stream', str(complete), '--boot-core1', '--wptr1', '0x80001000'], 2),
                 (['--link-stream', str(short), '--link-stream2', str(complete)], 2),
                 (['--link-stream', str(truncated), '--link-stream2', str(complete),
                   '--max-cycles', '5000'], 3)]
        for option, value in (('--entry0', '0x80000070junk'), ('--entry1', '0x80000071'),
                              ('--wptr0', '0x80000801'), ('--wptr1', '0x100000000'),
                              ('--max-instructions', '-1'), ('--max-cycles', '1x'),
                              ('--max-cycles', '0'), ('--max-cycles', '18446744073709551616')):
            cases.append((standard + [option, value], 2))
        # Valid values must also match the stream's actual software startup.
        cases.append((standard + ['--wptr0', '0x80000800'], 3))
        for index, (options, expected) in enumerate(cases):
            with self.subTest(options=options):
                capture = ['--trace-out', str(directory/f'case-{index}-cpu0.jsonl'),
                           '--trace-out2', str(directory/f'case-{index}-cpu1.jsonl'),
                           '--mem-out', str(directory/f'case-{index}-mem0.json'),
                           '--mem-out2', str(directory/f'case-{index}-mem1.json')]
                result = subprocess.run([str(self.exe), *options, *capture],
                                        capture_output=True, text=True, timeout=10)
                (directory/f'case-{index}.json').write_text(json.dumps({
                    'arguments': options + capture, 'stdout': result.stdout,
                    'stderr': result.stderr, 'returncode': result.returncode}))
                self.assertEqual(result.returncode, expected,
                                 f'{directory}: {result.stdout}{result.stderr}')

    def test_guarded_entry_and_custom_workspace_use_real_startup(self):
        from pathlib import Path
        from tpasm import assemble
        directory = artifact_directory(self.id())
        binary = directory/'program.bin'
        binary.write_bytes(assemble('ldc 42\nstopp\n')[0])
        command = [sys.executable, os.path.join(ROOT, 'scripts/run_sim.py'),
                   '--top', 'soc2', '--prog', str(binary), '--prog2', str(binary),
                   '--entry', '0x80000080', '--entry2', '0x80000080',
                   '--wptr', '0x80000800', '--wptr2', '0x80000800',
                   '--steps', '20', '--golden', '--workdir', str(directory)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        (directory/'runner.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
        for core in (0, 1):
            records = [json.loads(row) for row in
                       (directory/f'rtl{core}.jsonl').read_text().splitlines()]
            body = next(row for row in records if row['pc'] == 0x80000080)
            self.assertEqual((body['A'], body['Wptr']), (42, 0x80000800))


if __name__ == '__main__':
    unittest.main()
