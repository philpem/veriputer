"""T425C observed register tails; these do not enlarge the ISA live-stack domain.

Original small programs reproduce the distinguishing TVS2 situations without
shipping the downloaded suite. Literal expected tails come from T425C/T805G
sb*, stnl*, altwt0 and timerenable* snapshots. T414 pseudo-code leaves STNL B
and SB B/C unchanged and reads ALTWT state into A; measured T425C differs.
"""
import unittest
from golden import Machine, READY_P, STATE_S
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl, run_sim

WPTR = 0x80001000


class TestTvs2RegisterTailsGolden(unittest.TestCase):
    def test_stnl_duplicates_live_third_register_into_discarded_tail(self):
        m = Machine(wptr=WPTR)
        m.A, m.B, m.C = WPTR + 16, 0x100f0e0d, 0x0c0b0a09
        blob, _ = assemble('stnl 0\n')
        m.mem.load(m.Iptr, blob)
        m.step()
        self.assertEqual(m.rword(WPTR + 16), 0x100f0e0d)
        self.assertEqual((m.A, m.B, m.C), (0x0c0b0a09,) * 3)

    def test_sb_preserves_live_value_and_records_address_tail(self):
        for lane in range(4):
            m = Machine(wptr=WPTR)
            m.wword(WPTR + 16, 0x11223344)
            m.A, m.B, m.C = WPTR + 16 + lane, 0x1234, 0x0c0b0a09
            m._op_sb()
            expected = (0x11223344 & ~(255 << (lane * 8))) | (0x34 << (lane * 8))
            self.assertEqual(m.rword(WPTR + 16), expected)
            self.assertEqual((m.A, m.B, m.C), (0x0c0b0a09, WPTR + 16 + lane, 0))

    def test_altwt_ready_path_preserves_registers(self):
        m = Machine(wptr=WPTR)
        m.wword(WPTR + 4 * STATE_S, READY_P)
        m.A, m.B, m.C = 0xaa, 0xbb, 0xcc
        m._op_altwt()
        self.assertEqual((m.A, m.B, m.C), (0xaa, 0xbb, 0xcc))
        self.assertEqual(m.rword(WPTR), 0xffffffff)

    def test_j0_flag_raw_status_readback(self):
        m = Machine()
        m._op_setj0break()
        m._op_testlds()
        self.assertEqual(m.A, 0x7f800000)
        m._op_clrj0break()
        m._op_testlds()
        self.assertEqual(m.A, 0)

    def test_timerenable_follows_stnl_tail_without_further_stack_effect(self):
        for enable in ('_op_timerenableh', '_op_timerenablel'):
            m = Machine(wptr=WPTR)
            m.A, m.B, m.C = 0x0c0b0a09, 0x0c0b0a09, 0x0c0b0a09
            getattr(m, enable)()
            self.assertEqual((m.A, m.B, m.C), (0x0c0b0a09,) * 3)


class TestTvs2RegisterTailsRtl(BaseCoreRtl):
    BOOT_LINK = True
    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('cpu_link_boot', tag='_tvs2_tail_edges')

    def test_stnl_register_tail_and_store(self):
        records = self.run_source('ajw -16\nldc 0x0c0b0a09\nldc 0x100f0e0d\nldlp 8\nstnl 0\nldlp 8\nldnl 0\nstopp\n', 8)
        self.assertEqual(tuple(records[4][r] for r in ('A', 'B', 'C')), (0x0c0b0a09,) * 3)
        self.assertEqual(records[6]['A'], 0x100f0e0d)

    def test_sb_register_tail_and_byte_lanes(self):
        for lane in range(4):
            source = f'ajw -16\nldc 0x0c0b0a09\nldc 0x1234\nldlp 8\nadc {lane}\nsb\nstopp\n'
            records = self.run_source(source, 7)
            old_address = records[4]['A']
            self.assertEqual(tuple(records[5][r] for r in ('A', 'B', 'C')),
                             (0x0c0b0a09, old_address, 0))

    def test_altwt_ready_path(self):
        records = self.run_source('ajw -16\nldc 0x80000003\nstl -3\nldc 0xcc\nldc 0xbb\nldc 0xaa\naltwt\nstopp\n', 8)
        self.assertEqual(tuple(records[6][r] for r in ('A', 'B', 'C')), (0xaa, 0xbb, 0xcc))

    def test_j0_flag_raw_status_readback(self):
        records = self.run_source('setj0break\ntestlds\nclrj0break\ntestlds\nstopp\n', 5)
        self.assertEqual(records[1]['A'], 0x7f800000)
        self.assertEqual(records[3]['A'], 0)

    def test_xword_observed_noncanonical_bound(self):
        records = self.run_source('ldc 0x76543210\nldc 0x100f0e0d\nldc 0x0c0b0a09\nxword\nstopp\n', 5)
        self.assertEqual(tuple(records[3][r] for r in ('A', 'B', 'C')),
                         (0xf7efefef, 0x76543210, 0x76543210))
