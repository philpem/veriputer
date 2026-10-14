"""START transfers caller Iptr/Wdesc into bootstrap A/B (appendix §6)."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from golden import Machine, ERROR_FLAG, HALT_ON_ERROR_BIT, MEM_START, ROM_ENTRY
from tpasm import assemble
from tests import test_tvs2_transport as transport


class StartBootstrapGolden(unittest.TestCase):
    def test_real_start_waits_then_adopts_second_image_workspace(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300, bootstrap_polling=True)
        m.Iptr = 0x80000123
        m.A, m.B, m.C = 12, 34, 56
        m.StatusReg = ERROR_FLAG | HALT_ON_ERROR_BIT
        m.j0break = True
        m._op_start()
        self.assertEqual((m.Iptr, m.WdescReg, m.A, m.B),
                         (0x80000123, MEM_START | 1, 0x80000123, 0x80000301))
        self.assertIsNone(m.step())
        second = assemble('stl 1\nstl 2\nstl 3\nstart\n')[0]
        m.complete_bootstrap(second, link=2)
        second_workspace = (MEM_START + len(second) + 3) & ~3
        self.assertNotEqual(second_workspace, 0x80000300)
        self.assertEqual((m.A, m.B, m.C, m.Wptr),
                         (0x80000123, 0x80000301, 0x80000018, second_workspace))
        self.assertEqual(m.StatusReg, ERROR_FLAG | HALT_ON_ERROR_BIT)
        self.assertTrue(m.j0break)

    def test_real_reset_held_captures_once_and_distinguishes_analyse(self):
        for analyse, stopped in ((False, False), (True, False), (True, True)):
            with self.subTest(analyse=analyse, stopped=stopped):
                m = Machine(iptr=MEM_START, wptr=0x80000300,
                            bootstrap_polling=True)
                m.Iptr = 0x80000123
                m._analyse_iptr, m._analyse_wdesc = 0x80000199, 0x80000501
                m.halted = m.analysed = stopped
                m._halt_snapshot_valid = stopped
                m.A, m.B, m.C = 12, 34, 56
                m.StatusReg = ERROR_FLAG | HALT_ON_ERROR_BIT
                m.j0break = True
                m.assert_bootstrap_reset(analyse=analyse)
                expected = ((0x80000199, 0x80000501) if analyse and stopped else
                            (0x80000123, 0x80000301))
                m.assert_bootstrap_reset(analyse=analyse)
                self.assertEqual((m.A, m.B, m.C, m.WdescReg),
                                 (12, 34, 0, 0x80000301))
                self.assertIsNone(m.step())
                m.release_bootstrap_reset()
                self.assertEqual((m.A, m.B, m.WdescReg),
                                 (*expected, MEM_START | 1))
                # A subsequent release cannot overwrite live registers.
                m.A, m.B = 77, 88
                m.release_bootstrap_reset()
                self.assertEqual((m.A, m.B), (77, 88))
                m.A, m.B = expected
                self.assertIsNone(m.step())
                image = assemble('testpranal\nstl 1\nstart\n')[0]
                m.complete_bootstrap(image)
                self.assertEqual((m.A, m.B), expected)
                self.assertEqual(m.StatusReg,
                                 ERROR_FLAG | HALT_ON_ERROR_BIT if analyse else 0)
                self.assertEqual(m.j0break, analyse)
                m._op_testpranal()
                self.assertEqual(m.A, int(analyse))

    def test_analyse_boot_report_does_not_make_idle_snapshot_valid(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300,
                    bootstrap_polling=True)
        m.assert_bootstrap_reset(analyse=True)
        m.release_bootstrap_reset()
        m.analyse = False
        m.complete_bootstrap(assemble('stopp\n')[0])
        m.step()
        self.assertIsNone(m.step())
        self.assertTrue(m.halted)
        self.assertTrue(m.analysed)
        self.assertFalse(m._halt_snapshot_valid)
        m.assert_bootstrap_reset(analyse=True)
        m.release_bootstrap_reset()
        self.assertEqual((m.A, m.B), (0x80000072, 0x80000001))

    def test_warm_reset_invalidates_previous_analyse_halt_snapshot(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300,
                    bootstrap_polling=True)
        m.analyse = True
        m.mem.load(MEM_START, assemble('j 0\n')[0])
        m.step()
        self.assertTrue(m._halt_snapshot_valid)
        self.assertEqual(m._analyse_wdesc, 0x80000301)
        m.assert_bootstrap_reset(analyse=True)
        self.assertFalse(m._halt_snapshot_valid)
        m.release_bootstrap_reset()
        m.analyse = False
        m.complete_bootstrap(assemble('stopp\n')[0])
        m.step()
        m.step()
        m.assert_bootstrap_reset(analyse=True)
        m.release_bootstrap_reset()
        self.assertEqual((m.A, m.B), (0x80000072, 0x80000001))

    def test_error_halt_snapshot_is_valid_without_analyse_report(self):
        for analyse in (False, True):
            with self.subTest(analyse=analyse):
                m = Machine(iptr=MEM_START, wptr=0x80000300,
                            bootstrap_polling=True)
                image = assemble('sethalterr\nseterr\n')[0]
                m.mem.load(MEM_START, image)
                m.step()
                m.step()
                self.assertTrue(m.halted)
                self.assertFalse(m.analysed)
                self.assertFalse(m.error_halt)
                self.assertTrue(m._halt_snapshot_valid)
                expected = (MEM_START + len(image) + 1, 0x80000301)
                self.assertEqual((m._analyse_iptr, m._analyse_wdesc), expected)
                m.assert_bootstrap_reset(analyse=analyse)
                m.release_bootstrap_reset()
                self.assertEqual((m.A, m.B), expected)
                self.assertFalse(m._halt_snapshot_valid)
                self.assertEqual(m.StatusReg,
                                 ERROR_FLAG | HALT_ON_ERROR_BIT if analyse else 0)

    def test_real_link_reset_rejects_rom_before_changing_context(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300,
                    bootstrap_polling=True, bootfromrom=True)
        m.A, m.B, m.C = 12, 34, 56
        with self.assertRaisesRegex(ValueError, 'link boot only'):
            m.assert_bootstrap_reset()
        self.assertEqual((m.A, m.B, m.C, m.WdescReg),
                         (12, 34, 56, 0x80000301))
        self.assertFalse(m._bootstrap_reset_held)

    def test_link_handoff_preserves_context_flags_and_memory(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300)
        m.Iptr = 0x80000123
        m.A, m.B, m.C = 12, 34, 56
        m.StatusReg = ERROR_FLAG | HALT_ON_ERROR_BIT | 0x100
        m.j0break = True
        m.wword(0x80000024, 0x12345678)
        m._op_start()
        self.assertEqual((m.A, m.B, m.C), (0x80000123, 0x80000301, 0x80000010))
        self.assertEqual(m.StatusReg, ERROR_FLAG | HALT_ON_ERROR_BIT)
        self.assertTrue(m.j0break)
        self.assertEqual(m.rword(0x80000024), 0x12345678)
        self.assertEqual(m._start_trace, (12, 34, 56, 0x80000300))

    def test_rom_handoff_selects_reset_entry_and_keeps_c(self):
        m = Machine(iptr=MEM_START, wptr=0x80000300, bootfromrom=True)
        m.Iptr, m.C = 0x80000123, 99
        m._op_start()
        self.assertEqual((m.A, m.B, m.C), (0x80000123, 0x80000301, 99))
        self.assertEqual(m.Iptr, ROM_ENTRY)
        self.assertEqual(m.WdescReg, MEM_START | 1)


class StartBootstrapRtl(unittest.TestCase):
    setUpClass = classmethod(transport.Tvs2Transport.setUpClass.__func__)
    replay = transport.Tvs2Transport.replay
    def test_second_boot_inherits_start_context(self):
        first = assemble('ldc 17\nldc 34\nstart\n')[0]
        second = assemble('stl 1\nstl 2\nstl 3\nstart\n')[0]
        stream = bytes([len(first)]) + first + bytes([len(second)]) + second
        code, status, output = self.replay(stream)
        self.assertEqual(code, 0, status)
        workspace = (MEM_START + len(second) + 3) & ~3
        words = struct.unpack_from('<III', output, workspace - 0x80000000 + 4)
        self.assertEqual(words, (MEM_START + len(first),
                                 ((MEM_START + len(first) + 3) & ~3) | 1,
                                 0x80000010))


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class StartExternalResetCollision(unittest.TestCase):
    def test_external_reset_overrides_pending_start_pulse(self):
        from tests.test_event_alt import build_harness
        executable = build_harness('start_reset', ('-GINCLUDE_TEST_OPS=1',))
        # Set Error before HaltOnError so the first image can reach START.
        # Its caller context and three preserved flags are all nonzero.
        first = assemble('seterr\nsethalterr\nsetj0break\n'
                         'ldc 17\nldc 34\nldc 51\nstart\n')[0]
        probe = assemble('stl 1\nstl 2\ntestlds\nstl 3\n'
                         'testj0break\nstl 4\nstart\n')[0]
        with tempfile.TemporaryDirectory() as directory:
            initial = Path(directory) / 'original-initial.bin'
            after = Path(directory) / 'original-probe.bin'
            initial.write_bytes(first)
            after.write_bytes(probe)
            result = subprocess.run([executable, str(initial), str(after)],
                                    capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        expected_iptr = MEM_START + len(first)
        expected_wdesc = ((MEM_START + len(first) + 3) & ~3) | 1
        self.assertEqual(result.stdout.splitlines(),
                         [f'STORE 0 {expected_iptr:08x}',
                          f'STORE 1 {expected_wdesc:08x}',
                          'STORE 2 00000000', 'STORE 3 00000000',
                          'EXTERNAL_RESET_WON'])
