"""Phase 4d gate: boot-from-link over the parallel link interface.

Golden-model unit tests for tools/boot.py (count-load / poke / peek) plus
Verilator integration tests that run the RTL boot receiver through the
tb_boot host peer:

  * count-load then execute - the engine loads a program to MemStart and
    the core runs it; the RTL commit trace must equal the golden boot
    model's trace, and the program's writes must be visible.
  * poke - a word written by the host is read back with a peek.
  * peek - a poked word and an untouched location are returned on the
    link's output lane (little-endian).

Boot protocol: t425.pdf section 3.5 (bootstrap) and 3.6 (peek and poke).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import Machine          # noqa: E402
from boot import (MEM_START, BootReceiver, HostPeer,  # noqa: E402
                  boot_program, link_in_word, _align4)


def verilator_available():
    return shutil.which('verilator') is not None


class TestBootGolden(unittest.TestCase):
    def make(self):
        return Machine(iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))

    def test_cold_golden_boot_matches_elaboration_heads_without_reset_initialisation(self):
        from tpasm import assemble
        code, _ = assemble('ldc 0x80000024\nldnl 0\nldc 0x80000028\nldnl 0\nstopp\n')
        with tempfile.TemporaryDirectory(prefix='golden-boot-heads-') as directory:
            image = os.path.join(directory, 'program.bin')
            trace = os.path.join(directory, 'trace.jsonl')
            with open(image, 'wb') as output:
                output.write(code)
            result = subprocess.run([
                sys.executable, os.path.join(ROOT, 'tools/golden_boot_trace.py'),
                '--bin', image, '--steps', '20', '--out', trace],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with open(trace) as source:
                records = [json.loads(line) for line in source]
        self.assertEqual([row['A'] for row in records if row['fn'] == 3], [0, 0])
        self.assertTrue(all(row['Wptr'] == _align4(MEM_START + len(code)) for row in records))
        # BootReceiver itself preserves existing memory; these cold zeros are
        # the current module's elaboration policy, never an effect of Reset.
        machine = self.make()
        machine.mem.w32(0x80000024, 0x80000c00)
        machine.mem.w32(0x80000028, 0x80000d00)
        boot_program(machine, code)
        self.assertEqual(machine.mem.r32(0x80000024), 0x80000c00)
        self.assertEqual(machine.mem.r32(0x80000028), 0x80000d00)

    def test_count_load_writes_and_starts(self):
        m = self.make()
        program = bytes([0x45, 0x90, 0x21, 0xF5])   # arbitrary bytes
        rx = boot_program(m, program)
        self.assertEqual(m.Iptr, MEM_START)
        self.assertEqual((m.Wptr & 0xFFFFFFFE), _align4(MEM_START + len(program)))
        self.assertEqual(m.WdescReg & 1, 1)          # low priority
        # F12: C is the boot link's input-channel word, A = B = 0
        self.assertEqual((m.A, m.B), (0, 0))
        self.assertEqual(m.C, link_in_word(0))       # Link0In = 0x80000010
        for i, b in enumerate(program):
            self.assertEqual(m.mem.r8(MEM_START + i), b)

    def test_workspace_rounds_up_to_word(self):
        m = self.make()
        rx = boot_program(m, bytes([0x45, 0x90, 0x21]))   # 3 bytes
        self.assertEqual(rx.workspace, _align4(MEM_START + 3))

    def test_poke_then_peek(self):
        m = self.make()
        rx = BootReceiver(m)
        host = HostPeer(rx, link=1)
        host.poke(0x80000F00, 0xDEADBEEF)
        self.assertEqual(m.mem.r32(0x80000F00), 0xDEADBEEF)
        self.assertFalse(rx.booted)
        self.assertEqual(host.peek(0x80000F00), 0xDEADBEEF)
        self.assertEqual(host.peek(0x80000F10), 0)        # untouched

    def test_peek_is_little_endian(self):
        m = self.make()
        rx = BootReceiver(m)
        host = HostPeer(rx)
        host.poke(0x80000F00, 0x11223344)
        reply = rx.control(0, 1, (0x80000F00).to_bytes(4, 'little'))
        self.assertEqual(reply, bytes([0x44, 0x33, 0x22, 0x11]))


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestBootRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = os.path.join(ROOT, 'tools')
        cls.bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(cls.bindir, exist_ok=True)
        cls.prog_src = os.path.join(ROOT, 'tests', 'boot', 'boot_exec.asm')
        cls.prog_bin = os.path.join(cls.bindir, 'boot_exec.bin')
        subprocess.run(
            [sys.executable, os.path.join(cls.tools, 'tpasm.py'), cls.prog_src,
             '-o', cls.prog_bin, '-l', cls.prog_bin + '.lst'],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': cls.tools})
        cls.race_src = os.path.join(ROOT, 'tests', 'boot', 'boot_race.asm')
        cls.race_bin = os.path.join(cls.bindir, 'boot_race.bin')
        subprocess.run(
            [sys.executable, os.path.join(cls.tools, 'tpasm.py'), cls.race_src,
             '-o', cls.race_bin, '-l', cls.race_bin + '.lst'],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': cls.tools})

    def run_sim(self, args, wd):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'boot', '--workdir', wd, *args],
            capture_output=True, text=True, cwd=ROOT)

    def test_count_load_then_execute(self):
        wd = os.path.join(self.bindir, 'boot_exec')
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

    def test_poke_readback(self):
        wd = os.path.join(self.bindir, 'boot_poke')
        peek_out = os.path.join(wd, 'peeks.json')
        r = self.run_sim(['--poke', '0x80000F00:0xCAFEBABE',
                          '--peek', '0x80000F00',
                          '--peek-out', peek_out,
                          '--entry', '0x80000070', '--steps', '1'], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        with open(peek_out) as f:
            peeks = json.load(f)
        self.assertEqual(peeks['80000f00'], 0xCAFEBABE)

    def test_peek_any_link_and_untouched(self):
        wd = os.path.join(self.bindir, 'boot_peek')
        peek_out = os.path.join(wd, 'peeks.json')
        r = self.run_sim(['--link', '2',
                          '--poke', '0x80000F10:0x11223344',
                          '--poke', '0x80000F14:0x55667788',
                          '--peek', '0x80000F10',
                          '--peek', '0x80000F14',
                          '--peek', '0x80000F20',
                          '--peek-out', peek_out,
                          '--entry', '0x80000070', '--steps', '1'], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        with open(peek_out) as f:
            peeks = json.load(f)
        self.assertEqual(peeks['80000f10'], 0x11223344)
        self.assertEqual(peeks['80000f14'], 0x55667788)
        self.assertEqual(peeks['80000f20'], 0)

    def test_race_first_arrival_retained(self):
        # Two peers present a control byte on links 3 and 0. The link-3 byte
        # arrives first, so it wins and boots; the link-0 byte is retained
        # with no acknowledge and later consumed by a normal `in`.
        wd = os.path.join(self.bindir, 'boot_race')
        race_out = os.path.join(wd, 'race.json')
        r = self.run_sim(['--prog', self.race_bin, '--steps', '20',
                          '--entry', '0x80000070',
                          '--race-win', '3', '--race-lose', '0',
                          '--race-byte', '0x5a',
                          '--race-out', race_out], wd)
        self.assertEqual(r.returncode, 0, f'{r.stdout}\n{r.stderr}')
        with open(race_out) as f:
            race = json.load(f)
        # the losing link's byte was retained, never acknowledged, while boot
        # was committed to the winning link
        self.assertFalse(race['loser_acked'])
        # the winning link booted the core at MemStart
        with open(os.path.join(wd, 'rtl.jsonl')) as f:
            recs = [json.loads(line) for line in f if line.strip()]
        self.assertTrue(recs)
        self.assertEqual(recs[0]['pc'], 0x80000070)
        # the retained byte was consumable by a later normal `in`
        self.assertIn(0x5A, race['new_values'])


if __name__ == '__main__':
    unittest.main()
