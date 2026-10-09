"""Phase 3a gate: scheduler semantics in the golden model.

Golden-ONLY: the scheduler corpus (tests/sched/*.asm) runs on the golden
model and asserts on final memory + scheduler state. The RTL gains the
scheduler in Phase 3b; until then tests/test_sim_t425.py skips sched_*.
"""

import glob
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (Machine, NOT_PROCESS_P, MOVE_BIT, EREG_INT_SAVE,  # noqa: E402
                    BM_SRC_INT_SAVE, BM_DST_INT_SAVE, BM_LEN_INT_SAVE,
                    SAVE_BASE)
from tpasm import assemble                          # noqa: E402

STEPS_RE = re.compile(r';\s*steps=(\d+)')

MAIN_WPTR = 0x80001000          # boot workspace (slots live BELOW it)


def run_asm(stem, steps=None):
    """Assemble tests/sched/<stem>.asm and run it on the golden model."""
    path = os.path.join(ROOT, 'tests', 'sched', stem + '.asm')
    with open(path) as f:
        src = f.read()
    m = STEPS_RE.search(src)
    steps = steps or (int(m.group(1)) if m else 120)
    blob, _labels = assemble(src)
    mach = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                   ram_range=(0x80000000, 0x80001000))
    mach.mem.load(0x80000070, blob)
    mach.run(steps)
    return mach


class TestSchedulerGolden(unittest.TestCase):
    def test_ldpri_boot_priority(self):
        m = run_asm('sched_ldpri')
        self.assertEqual(m.rword(MAIN_WPTR - 16), 1)    # slot0 = Priority 1

    def test_startp_high_preempts_and_resumes(self):
        m = run_asm('sched_startp')
        base = MAIN_WPTR - 6 * 4                        # main workspace
        self.assertEqual(m.rword(base), 77)             # main slot0 (after resume)
        self.assertEqual(m.rword(base + 16), 99)        # child slot0 (preempted main)
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])
        self.assertEqual(m.BptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])
        self.assertEqual(m.Wptr, base)                  # main restored
        self.assertEqual(m.Priority, 1)
        self.assertEqual(m.StatusReg, 0)                # GotoSNP cleared, nothing pending

    def test_stopp_ping_pong(self):
        m = run_asm('sched_stopp')
        base = MAIN_WPTR - 8 * 4
        self.assertEqual(m.rword(base), 1)              # main slot0 before stopp
        self.assertEqual(m.rword(base + 16), 2)         # child slot0
        self.assertEqual(m.rword(base + 4 * 1), 3)      # main slot1 after resume
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])

    def test_endp_becomes_continuation(self):
        m = run_asm('sched_endp')
        base = MAIN_WPTR - 6 * 4
        rec = base + 16
        self.assertEqual(m.rword(rec), 55)              # continuation marker
        self.assertEqual(m.rword(rec + 4), 1)           # count ends at 1
        self.assertEqual(m.Wptr, rec)                   # continuation workspace
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])

    def test_runp_low_and_idle_halt(self):
        m = run_asm('sched_runp')
        base = MAIN_WPTR - 6 * 4
        self.assertTrue(m.halted)                       # idle -> halt
        self.assertEqual(m.rword(base), 1)              # main slot0
        self.assertEqual(m.rword(base + 16), 2)         # child slot0
        self.assertEqual(m.Wptr, NOT_PROCESS_P)         # idle descriptor
        self.assertEqual(m.WdescReg, NOT_PROCESS_P | 1)
        self.assertEqual(m.FptrReg, [NOT_PROCESS_P, NOT_PROCESS_P])

    def test_stoperr_deschedules_only_on_error(self):
        # no error: stoperr is a no-op
        m = Machine(iptr=0x80000000, wptr=MAIN_WPTR,
                    ram_range=(0x80000000, 0x80001000))
        blob, _ = assemble("        ajw -4\n        stoperr\n        spin:\n        j spin\n")
        m.mem.load(0x80000000, blob)
        m.run(20)
        self.assertFalse(m.halted)
        # with the error flag set: stoperr deschedules -> idle -> halt
        m2 = Machine(iptr=0x80000000, wptr=MAIN_WPTR,
                     ram_range=(0x80000000, 0x80001000))
        blob2, _ = assemble("        ajw -4\n        seterr\n        stoperr\n        spin:\n        j spin\n")
        m2.mem.load(0x80000000, blob2)
        m2.run(20)
        self.assertTrue(m2.halted)
        self.assertEqual(m2.Wptr, NOT_PROCESS_P)

    def test_ereg_and_move_cursor_save_restore(self):
        # SaveRegisters with MoveBit journals Ereg (slot 6) and the in-flight
        # block-move cursor (slots 7-9); RestoreRegisters brings them back.
        m = Machine()
        m.Priority = 1
        m.Wptr = 0x1000
        m.WdescReg = m.Wptr | 1
        m.A, m.B, m.C = 32, 0x2000, 0x3000
        m.Ereg = 0x1234
        m.bm_src, m.bm_dst, m.bm_len = 0x3005, 0x2005, 27
        m.StatusReg = MOVE_BIT
        m._save_registers(save_ereg=True)
        self.assertEqual(m.rword(SAVE_BASE + 4 * EREG_INT_SAVE), 0x1234)
        self.assertEqual(m.rword(SAVE_BASE + 4 * BM_SRC_INT_SAVE), 0x3005)
        self.assertEqual(m.rword(SAVE_BASE + 4 * BM_DST_INT_SAVE), 0x2005)
        self.assertEqual(m.rword(SAVE_BASE + 4 * BM_LEN_INT_SAVE), 27)
        # clobber then restore
        m.Ereg = 0
        m.bm_src = m.bm_dst = m.bm_len = 0
        m._restore_registers()
        self.assertEqual(m.Ereg, 0x1234)
        self.assertEqual(m.bm_src, 0x3005)
        self.assertEqual(m.bm_dst, 0x2005)
        self.assertEqual(m.bm_len, 27)
        self.assertTrue(m.StatusReg & MOVE_BIT)


if __name__ == '__main__':
    unittest.main()
