"""Phase 4d gate: boot a REAL occam .btl over the bit-serial link and assert
program-level equivalence.

The chain under test is the full one: host peer -> link_serial -> physical
Link0 -> link engine boot receiver (count-load of the primary bootstrap) ->
the running primary loader consumes the rest of the .btl through the hard
in-channel -> user program runs.

Two program-level checks:

  1. RTL vs the golden model: final on-chip RAM must match word-for-word
     (354 non-zero words on compute.btl), including the eight computed
     results. This is the CPU-write-mirror blind spot FINDINGS F15 called
     out: the loaded program arrives by engine DMA, so only a real RAM
     readback can reconstruct final memory. tb_boot_serial.cpp now dumps
     mem_core.peek_word (a read-only public simulator function).

  2. RTL vs the pahihu t4 emulator (when present): the emulator boots the
     same .btl and prints its final processor state. It uses
     MemStart = 0x80000048 (FINDINGS F17), so the golden is re-run at that
     base and the final IPtr/WPtr/A/B and the four queue pointers must match
     the emulator's exactly. The emulator has no non-interactive memory-dump
     path (save_dump only fires on a real Error flag; sp_core needs analyse
     mode plus an iserver SP client), so final memory is cross-checked
     against the RTL/golden, not the emulator.

The tests are skipped when the D7205A occam toolchain or Verilator is absent.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

D7205 = os.path.expanduser('~/d7205')
T4BIN = os.path.expanduser('~/.local/opt/t4/bin/t4lnx64')

# Eight expected results of tests/occam/compute.occ (see the program source):
# r[0..7] = 21, 42, 63, 20, 100, 100/7, 100 rem 7, sum(1..1000)
EXPECTED_RESULTS = [0x15, 0x2A, 0x3F, 0x14, 0x64, 0x0E, 0x02, 0x7A314]
RESULTS_ADDR = 0x800001D0     # for our MemStart = 0x80000070


def verilator_available():
    return shutil.which('verilator') is not None


def toolchain_available():
    return (os.path.exists(os.path.join(D7205, 'itools', 'oc')) and
            os.path.exists(T4BIN) and shutil.which('bash') is not None)


def build_btl(name='compute'):
    out = os.path.join(ROOT, 'sim', 'build', 'occam', name + '.btl')
    r = subprocess.run(['bash', os.path.join(ROOT, 'scripts', 'build_occam.sh'),
                        name], capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0 or not os.path.exists(out):
        return None
    return out


def _read(path):
    with open(path, 'rb') as f:
        return f.read()


def golden_ram(btl_path, steps, mem_start=0x80000070):
    """Run the golden model over the raw .btl; return (records, ram-dict)."""
    from golden import Machine
    from boot import boot_btl
    btl = _read(btl_path)
    m = Machine(iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))
    boot_btl(m, btl, mem_start=mem_start)
    m.run(steps)
    ram = {a: v for a, v in m.mem.words.items() if v != 0}
    return m, ram


@unittest.skipUnless(verilator_available(), 'verilator not installed')
@unittest.skipUnless(toolchain_available(), 'D7205A occam toolchain not installed')
class TestOccamBtlEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.btl = build_btl('compute')
        if cls.btl is None:
            raise RuntimeError('build_occam.sh compute failed')
        cls.wd = os.path.join(ROOT, 'sim', 'build', 'occam_btl_e2e')
        os.makedirs(cls.wd, exist_ok=True)
        # one RTL run, reused by both tests
        cls.rtl_rc = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'boot_serial', '--workdir', cls.wd,
             '--raw-prog', cls.btl, '--steps', '20000',
             '--entry', '0x80000070'],
            capture_output=True, text=True, cwd=ROOT)
        cls.rtl = [json.loads(l) for l in
                   _read(os.path.join(cls.wd, 'rtl.jsonl')).decode().splitlines()
                   if l.strip()]
        cls.rtl_ram = {int(k, 16): v for k, v in
                       json.loads(_read(os.path.join(cls.wd, 'mem.json'))).items()}
        cls.golden_m, cls.golden_ram = golden_ram(cls.btl, 20000)

    def test_rtl_boots_and_halts(self):
        self.assertEqual(self.rtl_rc.returncode, 0,
                         f'{self.rtl_rc.stdout}\n{self.rtl_rc.stderr}')
        self.assertIn('PASS', self.rtl_rc.stdout)
        # the RTL and golden stop at the same instruction count
        self.assertEqual(len(self.rtl), len(self.golden_m.trace))
        self.assertTrue(self.golden_m.halted)

    def test_final_memory_matches_golden(self):
        # word-for-word equivalence of the final user RAM (engine DMA
        # included). The reserved low page (0x80000000..0x8000006F) is not
        # RAM since stage B (it is the core/link register banks), so the
        # comparison starts at MemStart.
        lo = 0x80000070
        rtl = {a: v for a, v in self.rtl_ram.items() if a >= lo}
        gold = {a: v for a, v in self.golden_ram.items() if a >= lo}
        self.assertEqual(rtl, gold)
        for i, want in enumerate(EXPECTED_RESULTS):
            a = RESULTS_ADDR + 4 * i
            self.assertEqual(self.rtl_ram.get(a), want,
                             f'r[{i}] at {a:#x}: {self.rtl_ram.get(a)} != {want}')

    def test_trace_matches_golden_execution(self):
        """Every pc/fn/op/A/B/C/Wptr and every write's new value must match.
        (Write OLD values are excluded: the loader DMA-writes the program via
        the engine, which the RTL CPU-write mirror cannot see - FINDINGS F15.)
        """
        self.assertEqual(len(self.rtl), len(self.golden_m.trace))
        for i, (r, g) in enumerate(zip(self.rtl, self.golden_m.trace)):
            for k_r, k_g in (('pc', 'pc'), ('fn', 'fn'), ('op', 'op'),
                             ('A', 'A'), ('B', 'B'), ('C', 'C'),
                             ('Wptr', 'Wptr')):
                self.assertEqual(r[k_r], g[k_g], f'record {i} field {k_r}')
            rw = [w[2] for w in r['writes']]        # new values only
            gw = [w[2] for w in g['writes']]
            self.assertEqual(rw, gw, f'record {i} write new values')


@unittest.skipUnless(toolchain_available(), 'D7205A occam toolchain not installed')
class TestOccamBtlVsEmulator(unittest.TestCase):
    """Cross-check the golden model against the pahihu t4 emulator.

    The emulator boots the .btl at MemStart = 0x80000048 (FINDINGS F17), so
    the golden is re-run at that base. The emulator prints its final
    processor state on halt; IPtr/WPtr/A/B and the four queue pointers must
    agree exactly. The architecturally-undefined C at idle is not compared.
    """

    @classmethod
    def setUpClass(cls):
        cls.btl = build_btl('compute')
        if cls.btl is None:
            raise RuntimeError('build_occam.sh compute failed')
        try:
            r = subprocess.run([T4BIN, '-si', '-se', '-sb', cls.btl],
                               capture_output=True, text=True,
                               cwd=os.path.dirname(cls.btl), timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise unittest.SkipTest(f'emulator not runnable: {e}')
        cls.emu_out = r.stdout + r.stderr

    def test_emulator_final_state(self):
        txt = self.emu_out
        self.assertIn('Processor state', txt, txt)
        def grab(name):
            # e.g. "FPtr0 (High     #80000000" / "BPtr0  queue)  #8000059C"
            m = re.search(rf'{name}\b[^\n]*#([0-9A-Fa-f]{{8}})', txt)
            self.assertIsNotNone(m, f'{name} not found in emulator output')
            return int(m.group(1), 16)
        emu = {
            'IPtr': grab('IPtr'), 'WPtr': grab('WPtr'),
            'AReg': grab('AReg'), 'BReg': grab('BReg'),
            'FPtr0': grab(r'FPtr0'), 'BPtr0': grab(r'BPtr0'),
            'FPtr1': grab(r'FPtr1'), 'BPtr1': grab(r'BPtr1'),
        }
        from golden import Machine
        from boot import boot_btl
        btl = _read(self.btl)
        m = Machine(iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))
        # pahihu's timeslicing is driven by the host TOD clock (update_time):
        # in this fast, headless run no wall time elapses, so its timeslice
        # never fires. Disable the golden's instruction-tick timeslicing so
        # the scheduler-queue comparison is like-for-like. (Timeslicing is
        # covered by tests/test_timeslice_golden.py and the timeslice_*.asm
        # RTL trace corpora.)
        m.timeslice_enable = False
        boot_btl(m, btl, mem_start=0x80000048)      # emulator's MemStart (F17)
        m.run(20000)
        self.assertTrue(m.halted)
        got = {
            'IPtr': m.Iptr, 'WPtr': m.Wptr, 'AReg': m.A, 'BReg': m.B,
            'FPtr0': m.FptrReg[0], 'BPtr0': m.BptrReg[0],
            'FPtr1': m.FptrReg[1], 'BPtr1': m.BptrReg[1],
        }
        for k in emu:
            self.assertEqual(got[k], emu[k],
                             f'{k}: golden={got[k]:#x} emulator={emu[k]:#x}')

    def test_emulator_results_land_at_shifted_base(self):
        """The program's eight results sit 0x28 below our MemStart (the exact
        MemStart difference); their values are unchanged."""
        import boot
        from golden import Machine
        btl = _read(self.btl)
        m = Machine(iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))
        boot.boot_btl(m, btl, mem_start=0x80000048)
        m.run(20000)
        base = RESULTS_ADDR - (0x80000070 - 0x80000048)
        for i, want in enumerate(EXPECTED_RESULTS):
            self.assertEqual(m.mem.words.get(base + 4 * i), want,
                             f'r[{i}] at {base + 4*i:#x}')


if __name__ == '__main__':
    unittest.main()
