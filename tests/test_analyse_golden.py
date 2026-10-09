"""Golden-only: Phase 7 core service pins (t425.pdf 3.8/3.9).

Analyse (halt at the next descheduling point, testpranal, flag preservation),
Error/ErrorIn (the Error pin is OR(ErrorFlag, ErrorIn); ErrorIn alone changes
nothing) and HaltOnError (only the 0->1 Error rise while HaltOnError is set
halts; setting HaltOnError after Error does not).  The RTL corpora
tests/asm/sec_{analyse,haltonerror,errorin}.asm prove RTL==golden end to end;
these unit tests pin the model semantics directly.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import Machine, ERROR_FLAG, HALT_ON_ERROR_BIT  # noqa: E402
from tpasm import assemble                                  # noqa: E402

MAIN_WPTR = 0x80001000
BASE = MAIN_WPTR - 64           # ajw -16 words = -64 bytes; slot n at BASE+4n


def run_src(src, steps=40, **kwargs):
    blob, _labels = assemble(src)
    m = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                ram_range=(0x80000000, 0x80001000), **kwargs)
    m.mem.load(0x80000070, blob)
    m.run(steps)
    return m


class TestTestpranal(unittest.TestCase):
    def test_default_reset_reports_false(self):
        m = run_src("        ajw -16\n"
                    "        testpranal\n"
                    "        stl 0\n"
                    "end:    j end\n")
        self.assertEqual(m.rword(BASE), 0)

    def test_analyse_reset_reports_true(self):
        m = run_src("        ajw -16\n"
                    "        testpranal\n"
                    "        stl 0\n"
                    "end:    j end\n", analyse=True)
        self.assertEqual(m.rword(BASE), 1)


class TestAnalyseHalt(unittest.TestCase):
    def test_halts_at_descheduling_j(self):
        m = run_src("        ajw -16\n"
                    "        ldc 1\n"
                    "        testpranal\n"
                    "        stl 0\n"
                    "end:    j end\n"
                    "        stl 1\n"
                    "        ldc 0x2222\n", analyse=True)
        self.assertTrue(m.halted)
        self.assertTrue(m.analysed)
        self.assertEqual(m.rword(BASE), 1)          # testpranal stored TRUE
        self.assertEqual(m.rword(BASE + 4), 0)      # `stl 1` never ran
        self.assertEqual(m.trace[-1]['fn'], 0)      # last record is `j`

    def test_non_descheduling_instructions_do_not_halt(self):
        # no descheduling instruction is reached within the step budget
        m = run_src("        ajw -16\n"
                    "        ldc 0x1234\n"
                    "        stl 0\n"
                    "        ldc 0x5678\n"
                    "        stl 1\n"
                    "end:    j end\n", steps=4, analyse=True)
        # 4 steps: ajw, ldc, stl, ldc; the j has not run yet -> no halt
        self.assertFalse(m.halted)
        self.assertEqual(m.rword(BASE), 0x1234)


class TestHaltOnError(unittest.TestCase):
    def test_error_rise_with_halterr_halts(self):
        m = run_src("        ajw -16\n"
                    "        sethalterr\n"
                    "        seterr\n"
                    "        stl 0\n"
                    "        ldc 0x55\n"
                    "end:    j end\n")
        self.assertTrue(m.halted)
        self.assertTrue(m.error)
        self.assertEqual(m.rword(BASE), 0)          # `stl 0` never ran
        self.assertEqual(m.trace[-1]['op'], 0x10)   # last record is seterr

    def test_set_halterr_after_error_does_not_halt(self):
        m = run_src("        ajw -16\n"
                    "        seterr\n"
                    "        sethalterr\n"
                    "        ldc 0x55\n"
                    "        stl 0\n"
                    "end:    j end\n")
        self.assertFalse(m.halted)
        self.assertTrue(m.error)
        self.assertTrue(m.halterr)
        self.assertEqual(m.rword(BASE), 0x55)       # `stl 0` ran


class TestErrorPin(unittest.TestCase):
    def test_errorin_sets_pin_not_status(self):
        m = run_src("        ajw -16\n"
                    "        testerr\n"
                    "        stl 0\n"
                    "        testhalterr\n"
                    "        stl 1\n"
                    "end:    j end\n", error_in=True)
        self.assertTrue(m.error_pin)                # OR(flag, ErrorIn)
        self.assertFalse(m.error)                   # flag untouched
        self.assertEqual(m.rword(BASE), 1)          # testerr: no internal error
        self.assertEqual(m.rword(BASE + 4), 0)      # HaltOnError clear

    def test_error_flag_or_error_in(self):
        m = Machine(iptr=0x80000070, wptr=MAIN_WPTR,
                    ram_range=(0x80000000, 0x80001000))
        self.assertFalse(m.error_pin)
        m.error = True
        self.assertTrue(m.error_pin)
        m.error = False
        m.error_in = True
        self.assertTrue(m.error_pin)                # ErrorIn alone raises the pin
        self.assertFalse(m.error)                   # ...but not the flag


if __name__ == '__main__':
    unittest.main()
