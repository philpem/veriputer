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

from tpasm import assemble_file

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STEPS_RE = re.compile(r';\s*steps=(\d+)')
ENTRY_RE = re.compile(r';\s*entry=(\S+)')
LOOPBACK_RE = re.compile(r';\s*loopback=(\d+)')
ANALYSE_RE = re.compile(r';\s*analyse=(\d+)')
ERRORIN_RE = re.compile(r';\s*errorin=(\d+)')
EVENTREQ_RE = re.compile(r';\s*eventreq=(\d+)')
T800_RE = re.compile(r';\s*t800=(\d+)')



# Explicit migration boundary: reviewed corpus programs use real link boot.
# Pin/reset/custom-entry/channel cases retain their reviewed route. Raw bytes
# and the full startup trace are preserved; delayed-host timer phases need
# a separate time-aware oracle.
LINK_BOOT_CORPUS = frozenset({
    'calls.asm', 'prefixes.asm', 'read_after_write.asm', 'sec_alu.asm',
    'sec_checks.asm', 'sec_div.asm', 'sec_haltonerror.asm', 'sec_lddevid.asm', 'sec_ldmemstartval.asm',
    'sec_long.asm', 'sec_misc.asm', 'sec_misc2.asm', 'sec_move.asm',
    'sec_ptrstore.asm', 'sec_t425_extra.asm', 'sec_t800_alu.asm',
    'smoke_direct.asm',
})


LINK_BOOT_SCHEDULER = frozenset({
    'sched_startp.asm', 'sched_endp.asm', 'sched_ldpri.asm',
    'sched_stopp.asm', 'sched_runp.asm',
})
LINK_BOOT_TIMER = frozenset({
    'timer_softcopy_preempt.asm', 'timer_move_preempt.asm',
    'timer_ldtimer.asm', 'timer_alt_timer.asm', 'timer_alt_skip.asm',
    'timer_dist_queued.asm', 'timer_tin_wait.asm', 'timer_tin_preempt.asm',
    'timer_tin_late.asm',
})
LINK_BOOT_CONTROLS = frozenset({
    'timeslice_j.asm', 'timeslice_lend.asm', 'timeslice_link.asm',
    'sec_testreg.asm', 'sec_debug.asm', 'sec_analyse.asm', 'sec_start.asm',
    'sec_errorin.asm', 'sec_event.asm',
})

LINK_BOOT_EXTENSIONS = frozenset({'sec_t800_move2d.asm'})

LINK_BOOT_SOFT_CHANNELS = frozenset({
    'chan_alt.asm',
    'chan_in_mainfirst.asm',
    'chan_in_peerfirst.asm',
    'chan_out_mainfirst.asm',
    'chan_out_peerfirst.asm',
    'chan_outbyte.asm',
    'chan_outword.asm',
    'chan_resetch.asm',
})

LINK_BOOT_BY_DIRECTORY = {
    'asm': LINK_BOOT_CORPUS | LINK_BOOT_CONTROLS | LINK_BOOT_EXTENSIONS,
    'sched': LINK_BOOT_SCHEDULER,
    'timer': LINK_BOOT_TIMER,
    'channels': LINK_BOOT_SOFT_CHANNELS,
}


def uses_link_boot(asm_path):
    directory = os.path.basename(os.path.dirname(asm_path))
    return os.path.basename(asm_path) in LINK_BOOT_BY_DIRECTORY.get(directory, ())


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestT425Golden(unittest.TestCase):
    def check(self, asm_path):
        from tests.network_boot_corpus import uses_network_boot, check_network_corpus
        if uses_network_boot(asm_path):
            check_network_corpus(self, asm_path)
            return
        stem = os.path.splitext(os.path.basename(asm_path))[0]
        with open(asm_path) as f:
            src = f.read()
        m = STEPS_RE.search(src)
        steps = int(m.group(1)) if m else 80
        # entry= overrides the load/entry address. Images load at MemStart
        # (0x80000070) by default: since stage B the reserved low page
        # (0x80000000..0x8000006F) is registers, not RAM, so code must not
        # occupy it. A few tests rebase their absolute code-label references
        # on 0x80000070 accordingly.
        e = ENTRY_RE.search(src)
        entry = e.group(1) if e else '0x80000070'
        lb = LOOPBACK_RE.search(src)
        loopback = bool(lb and lb.group(1) != '0')
        t8 = T800_RE.search(src)
        t800 = bool(t8 and t8.group(1) != '0')
        an = ANALYSE_RE.search(src)
        analyse = bool(an and an.group(1) != '0')
        ei = ERRORIN_RE.search(src)
        errorin = bool(ei and ei.group(1) != '0')
        er = EVENTREQ_RE.search(src)
        eventreq = bool(er and er.group(1) != '0')

        bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(bindir, exist_ok=True)
        asm_out = os.path.join(bindir, stem + '.lst')
        bin_path = os.path.join(bindir, stem + '.bin')
        assemble_file(asm_path, bin_path, asm_out)

        cmd = [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
               '--top', 't425_top', '--prog', bin_path,
               '--steps', str(steps), '--golden',
               '--entry', entry,
               '--workdir', os.path.join(ROOT, 'sim', 'build', stem)]
        if uses_link_boot(asm_path):
            cmd += ['--cpu-boot', 'link']
        if os.path.basename(asm_path) == 'sec_testreg.asm':
            cmd += ['--link', '3']
        if os.path.basename(asm_path) == 'sec_start.asm':
            cmd += ['--boot-runs', '2']
        if analyse and uses_link_boot(asm_path):
            cmd.append('--relocatable-payload')
        if loopback:
            cmd.append('--loopback')
        if t800:
            cmd.append('--t800')
        if analyse:
            cmd.append('--analyse')
        if errorin:
            cmd.append('--errorin')
        if eventreq:
            cmd.append('--eventreq')
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0,
                         f'{stem}: {r.stdout}\n{r.stderr}')
        self.assertIn('PASS', r.stdout)

    def test_corpus(self):
        # tests/asm = integer core; tests/sched = scheduler corpus (Phase 3b)
        # tests/timer = timer corpus (Phase 3d); tests/channels = channel
        # semantics corpus (Phase 4a)
        patterns = [os.path.join(ROOT, 'tests', 'asm', '*.asm'),
                    os.path.join(ROOT, 'tests', 'sched', '*.asm'),
                    os.path.join(ROOT, 'tests', 'timer', '*.asm'),
                    os.path.join(ROOT, 'tests', 'channels', '*.asm')]
        for pattern in patterns:
            for asm_path in sorted(glob.glob(pattern)):
                with self.subTest(asm=os.path.basename(asm_path)):
                    self.check(asm_path)


if __name__ == '__main__':
    unittest.main()
