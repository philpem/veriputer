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

from golden import Machine, ERROR_FLAG, HALT_ON_ERROR_BIT, PERFORM_IO, TIMER_BASE, TLINK_S, POINTER_S, READY_P, NOT_PROCESS_P  # noqa: E402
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
    def test_analyse_drains_buffered_byte_but_stops_output_reads(self):
        m=Machine(); m.engine.loopback([0])
        out=m.engine.chans[0]; incoming=m.engine.chans[4]
        out.cpu_token(PERFORM_IO,ptr=0x80000c00,cnt=3)
        m.mem.w32(0x80000c00,0x00332211)
        self.assertTrue(out.pump_one())  # first byte offered; ACK delayed
        incoming.cpu_token(PERFORM_IO,ptr=0x80000d00,cnt=3)
        m.analyse=True; m.engine.pump()
        self.assertEqual(m.mem.r8(0x80000d00),0x11)
        self.assertEqual((out.ptr,out.cnt),(0x80000c01,2))
        self.assertTrue(out.ready)       # offered byte was acknowledged
        self.assertEqual((incoming.ptr,incoming.cnt),(0x80000d01,2))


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
    def test_overflow_snapshot_survives_analyse_reset(self):
        for immediate in (1,16):
            source=f"ajw -16\nsethalterr\nldc 0x7fffffff\nadc {immediate}\n"
            expected=0x80000070+len(assemble(source)[0])+1
            m=run_src(source)
            self.assertTrue(m.halted)
            self.assertEqual(m.Iptr,expected)
            m.reset(analyse=True,bootfromrom=True)
            self.assertEqual((m.A,m.B),(expected,BASE|1))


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


class TestArchitecturalStop(unittest.TestCase):
    def test_repeated_step_keeps_processor_stopped_with_pending_services(self):
        for error in (False,True):
            source='ajw -16\n'+('sethalterr\nseterr' if error else 'j 0')+'\nldc 99\n'
            m=run_src(source,analyse=not error)
            self.assertTrue(m.debug_stopped)
            snapshot=(m.Iptr,m.WdescReg,m.A,m.B,m.C,len(m.trace))
            m.event_req=True
            m.TEnabled=[True,True];m.TNextReg=[0,0]
            for queue in (0,1):
                front=0x80000b00+queue*0x80
                m.mem.w32(TIMER_BASE+4*queue,front)
                m.mem.w32(front+4*TLINK_S,NOT_PROCESS_P)
                m.mem.w32(front+4*POINTER_S,READY_P)
            for _ in range(5):
                self.assertIsNone(m.step())
                self.assertEqual((m.Iptr,m.WdescReg,m.A,m.B,m.C,len(m.trace)),snapshot)
            m.reset(analyse=False)
            self.assertFalse(m.debug_stopped)
            self.assertIsNotNone(m.step())
            m.debug_stopped=True;m.halted=True;m._op_start()
            self.assertFalse(m.debug_stopped);self.assertFalse(m.halted)

    def test_transport_drains_after_error_halt_without_cpu_trace(self):
        m=run_src('sethalterr\nseterr\nldc 99\n')
        m.engine.loopback([0]);m.mem.w32(0x80000c00,0x00332211)
        m.engine.cpu_token(0,PERFORM_IO,ptr=0x80000c00,cnt=3)
        m.engine.cpu_token(4,PERFORM_IO,ptr=0x80000d00,cnt=3)
        records=len(m.trace)
        self.assertIsNone(m.step())
        self.assertEqual(m.mem.r32(0x80000d00),0x00332211)
        self.assertEqual(len(m.trace),records)
        self.assertTrue(m.debug_stopped)


if __name__ == '__main__':
    unittest.main()
