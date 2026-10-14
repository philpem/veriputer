"""Original MOVE witnesses for copied bytes and measured T425C scratch tails.

TVS2 dumps destroyed B/C after MOVE. These compatibility outcomes do not
extend the documented result contract; payload correctness is independent.
"""
import unittest

from golden import Machine, MOVE_BIT


class TestTvs2MoveGolden(unittest.TestCase):
    def test_word_boundaries_and_payload(self):
        # Literal source/destination offsets, counts and pointer advances.
        cases = ((0, 0, 0, 0, 0), (0, 0, 4, 0, 0),
                 (0, 0, 5, 4, 4), (0, 3, 2, 0, 4),
                 (3, 0, 2, 4, 0), (1, 3, 6, 4, 8),
                 (2, 2, 8, 8, 8), (3, 1, 9, 8, 8),
                 (0, 0, 17, 16, 16))
        for so, do, count, source_advance, dest_advance in cases:
            with self.subTest(source_offset=so, dest_offset=do, count=count):
                m = Machine()
                src, dst = 0x80000200 + so, 0x80000300 + do
                for i in range(24):
                    m.mem.w8(src + i, 0x20 + i)
                for i in range(-1, 25):
                    m.mem.w8(dst + i, 0xa5)
                m.A, m.B, m.C = count, dst, src
                m._op_move()
                self.assertEqual((m.A, m.B, m.C),
                                 (count, dst + dest_advance, src + source_advance))
                self.assertEqual([m.mem.r8(dst + i) for i in range(count)],
                                 list(range(0x20, 0x20 + count)))
                self.assertEqual((m.mem.r8(dst - 1), m.mem.r8(dst + count)),
                                 (0xa5, 0xa5))
                self.assertFalse(m.StatusReg & MOVE_BIT)

    def test_suspended_copy_defers_tails_until_resume(self):
        m = Machine()
        m.A, m.B, m.C = 5, 0x80000300, 0x80000200
        m._preempt_pending = lambda: True
        m._op_move()
        self.assertEqual((m.A, m.B, m.C), (5, 0x80000300, 0x80000200))
        self.assertEqual(m.bm_len, 5)
        m._preempt_pending = lambda: False
        m._block_move_run()
        self.assertEqual((m.A, m.B, m.C), (5, 0x80000304, 0x80000204))


if __name__ == '__main__':
    unittest.main()
