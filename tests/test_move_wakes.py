"""Move checkpoints must service high-priority event/link requests."""
import shutil
import unittest
from golden import (Machine, EVENT_WORD, NOT_PROCESS_P, MOVE_BIT,
                    READY_REQUEST, STATE_S, WAITING_P, GOTO_SNP_BIT)
from tests.test_event_alt import build_harness, run_harness


class TestMoveWakesGolden(unittest.TestCase):
    def test_pending_event_suspends_cursor(self):
        for alt in (False,True):
            m=Machine();m._update_wdesc(0x80000e01)
            m.event_pri=0;m.event_req=True
            m.event_waiting=not alt;m.event_enabled=alt
            m.wword(EVENT_WORD,0x80000d00)
            m.wword(0x80000d00+4*STATE_S,WAITING_P)
            m.A=32;m.B=0x80000600;m.C=0x80000500
            m._op_move()
            self.assertEqual(m.bm_len,32)
            self.assertTrue(m.StatusReg&MOVE_BIT)
            self.assertFalse(m.event_ack)
            self.assertTrue(m._event_consume(0))
            self.assertEqual(m.Priority,0)
            self.assertEqual(m.event_ack,not alt)

    def test_link_and_priority_mask(self):
        m=Machine();m._update_wdesc(0x80000e01)
        # An independent pending-source stub checks the checkpoint decision.
        m.engine.pending_hc=lambda pri: object() if pri==0 else None
        self.assertTrue(m._preempt_pending())
        m._update_wdesc(0x80000e00)
        self.assertFalse(m._preempt_pending())

    def test_soft_input_keeps_peer_blocked_until_copy_finishes(self):
        m=Machine(iptr=0x80000070,wptr=0x80000e00)
        m._update_wdesc(0x80000e01)
        peer=0x80000b01;chan=0x80000f00;src=0x80000500;dst=0x80000600
        m.mem.load(src,bytes(range(32)));m.mem.load(dst,bytes([255]*32))
        m.wword(chan,peer);m.wword((peer&~1)-12,src)
        m.wword(EVENT_WORD,0x80000d00);m.event_waiting=True;m.event_pri=0
        tick=m._tick_clocks
        def inject():
            tick()
            if m.mem.r8(dst+7)==7:m.event_req=True
        m._tick_clocks=inject
        m.A=32;m.B=chan;m.C=dst;m._op_in()
        self.assertEqual(m.mem.r8(dst+8),255)
        self.assertEqual(m.FptrReg[1],NOT_PROCESS_P)
        self.assertTrue(m._event_consume(0));self.assertEqual(m.Priority,0)
        m.StatusReg|=GOTO_SNP_BIT;m._start_next_process()
        self.assertEqual(bytes(m.mem.r8(dst+i) for i in range(32)),bytes(range(32)))
        self.assertEqual(m.FptrReg[1],peer&~1)


@unittest.skipUnless(shutil.which('verilator'),'verilator not installed')
class TestMoveWakesRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.exe=build_harness('event_move')

    def test_event_and_link_wake_during_copy(self):
        for link in (False,True):
            source='''
                ajw -16
                ldc high - here
                ldpi
            here:
                ldc 0x80000cfc
                stnl 0
                ldc 0x80000d00
                runp
                ldc 0x80000500
                ldc 0x80000600
                ldc 128
                move
                ldc 123
            loop: j loop
            high:
                ldc 0x80000800
                ldc CHANNEL
                ldc 1
                in
                ldc 77
                stopp
            '''.replace('CHANNEL','0x80000010' if link else '0x80000020')
            with self.subTest(link=link):
                recs=run_harness(self.exe,source,-1,-1,-1,8,int(link))
                writes=[r for r in recs if r[0]=='W' and 0x80000600<=int(r[1],16)<0x80000700]
                self.assertEqual(len(writes),128)
                actual=[]
                for w in writes:
                    lane=(int(w[3],16).bit_length()-1)
                    actual.append((int(w[2],16)>>(8*lane))&255)
                self.assertEqual(actual,list(range(128)))
                traces=[r for r in recs if r[0]=='T']
                moves=[r for r in traces if r[2]=='f' and r[3]=='4a']
                self.assertEqual(len(moves),1)
                high=next(i for i,r in enumerate(recs) if r[0]=='T' and r[4]=='0000004d')
                self.assertLess(sum(r[0]=='W' and 0x80000600<=int(r[1],16)<0x80000700 for r in recs[:high]),128)
                self.assertTrue(any(r[0]=='T' and r[4]=='0000007b' for r in recs[high:]))

    def test_soft_rendezvous_is_interrupted_and_peer_runs_after_copy(self):
        source='''
            ajw -16
            ldc 0x80000000
            ldc 0x80000f00
            stnl 0
            ldc high - hnext
            ldpi
        hnext: ldc 0x80000cfc
            stnl 0
            ldc 0x80000d00
            runp
            ldc peer - next
            ldc 0x80000b00
            startp
        next:
            ldc 0x80000a00
            ldc 0x80000f00
            ldc 128
            in
            ldc 123
            stopp
        loop: j loop
        high:
            ldc 0x80000800
            ldc 0x80000020
            ldc 1
            in
            ldc 77
            stopp
        peer:
            ldc 0x80000a00
            ldc 0x80000f00
            ldc 128
            out
            ldc 88
            stopp
        '''
        # Use the same monitored destination window as the ordinary move.
        source=source.replace('0x80000a00','0x80000600',1).replace('0x80000a00','0x80000500')
        # The harness fills the source with bytes 0..127. Ordering, byte count
        # and peer completion are independent contracts, not model agreement.
        recs=run_harness(self.exe,source,-1,-1,-1,8,0)
        high=next(i for i,r in enumerate(recs) if r[0]=='T' and r[4]=='0000004d')
        peer=next(i for i,r in enumerate(recs) if r[0]=='T' and r[4]=='00000058')
        def writes(rs):return [r for r in rs if r[0]=='W' and 0x80000600<=int(r[1],16)<0x80000700]
        self.assertLess(len(writes(recs[:high])),128)
        self.assertEqual(len(writes(recs)),128)
        actual=[]
        for w in writes(recs):
            lane=int(w[3],16).bit_length()-1
            actual.append((int(w[2],16)>>(8*lane))&255)
        self.assertEqual(actual,list(range(128)))
        # The committed interrupted IO instruction owns exactly the prefix
        # writes; its saved cursor describes the first byte still to copy.
        commit=next(i for i,r in enumerate(recs) if r[0]=='T' and r[2:4]==['f','b'])
        copied=len(writes(recs[:commit]))
        self.assertGreaterEqual(copied,8);self.assertLess(copied,128)
        journal={int(r[1],16):int(r[2],16) for r in recs[commit:high] if r[0]=='W'}
        self.assertEqual(journal[0x80000048],0x80000500+copied)
        self.assertEqual(journal[0x8000004c],0x80000600+copied)
        self.assertEqual(journal[0x80000050],128-copied)
        self.assertEqual(sum(r[0]=='T' and r[2:4]==['f','b'] for r in recs),1)
        self.assertEqual(len(writes(recs[:peer])),128)
        self.assertTrue(any(r[0]=='T' and r[4]=='0000007b' for r in recs))

    def test_timer_wake_during_copy(self):
        source="""
            ajw -16
            ldc high - here
            ldpi
        here: ldc 0x80000cfc
            stnl 0
            ldc 0x80000d00
            runp
            ldc 0x80000500
            ldc 0x80000600
            ldc 128
            move
            ldc 123
        loop: j loop
        high:
            ldtimer
            ldc 64
            add
            tin
            ldc 77
            stopp
        """
        r=run_harness(self.exe,source,-1)
        high=next(i for i,x in enumerate(r) if x[0]=='T' and x[4]=='0000004d')
        self.assertLess(sum(x[0]=='W' and 0x80000600<=int(x[1],16)<0x80000700 for x in r[:high]),128)
        self.assertEqual(sum(x[0]=='W' and 0x80000600<=int(x[1],16)<0x80000700 for x in r),128)
        self.assertEqual(sum(x[0]=='T' and x[2:4]==['f','4a'] for x in r),1)

    def test_2d_event_and_link_resume_row_cursor(self):
        exe = build_harness('event_move', ('-GINCLUDE_T800_OPS=1',), '_t800')
        for link in (False, True):
            source = '''
                ajw -16
                ldc high+0x80000070
                ldc 0x80000cfc
                stnl 0
                ldc 0x80000d00
                runp
                ldc 32
                ldc 32
                ldc 4
                move2dinit
                ldc 0x80000500
                ldc 0x80000600
                ldc 16
                move2dall
                ldc 123
            loop: j loop
            high:
                ldc 0x80000800
                ldc CHANNEL
                ldc 1
                in
                ldc 77
                stopp
            '''.replace('CHANNEL', '0x80000010' if link else '0x80000020')
            with self.subTest(link=link):
                records = run_harness(exe, source, -1, -1, -1, 8, int(link))
                writes = [r for r in records if r[0] == 'W' and
                          0x80000600 <= int(r[1], 16) < 0x80000700]
                expected = [row * 32 + col for row in range(4) for col in range(16)]
                actual = []
                for write in writes:
                    lane = int(write[3], 16).bit_length() - 1
                    actual.append((int(write[2], 16) >> (8 * lane)) & 255)
                self.assertEqual(actual, expected)
                self.assertEqual([int(w[1], 16) + int(w[3], 16).bit_length() - 1
                                  for w in writes],
                                 [0x80000600 + offset for offset in expected])
                high = next(i for i, r in enumerate(records)
                            if r[0] == 'T' and r[4] == '0000004d')
                self.assertLess(sum(r in writes for r in records[:high]), len(expected))
                moves = [r for r in records if r[0] == 'T' and r[2:4] == ['f', '5c']]
                self.assertEqual(len(moves), 1)
                self.assertTrue(any(r[0] == 'T' and r[4] == '0000007b'
                                    for r in records[high:]))

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestMove2DRealTimeWakes(unittest.TestCase):
    def test_filtered_words_resume_after_event_and_link(self):
        # Real processor clocks exercise copy checkpoints and any coupled
        # fast path. Mixed lanes discriminate the filter and saved cursor.
        for mode, algorithm in ((0, 0), (0, 1), (1, 0), (1, 1)):
            exe = build_harness('event_move',
                                ('-GINCLUDE_T800_OPS=1', '-GSELF_TICK=0',
                                 f'-GACCURATE_INSTRUCTION_TIMING={mode}',
                                 f'-GMOVE2D_ALGORITHM={algorithm}'),
                                f'_m2d_word_{mode}_algorithm{algorithm}')
            for variant in ('all', 'nonzero', 'zero'):
                for link in (False, True):
                    source = '''
                        ajw -16
                        ldc high+0x80000070
                        ldc 0x80000cfc
                        stnl 0
                        ldc 0x80000d00
                        runp
                        ldc 32
                        ldc 32
                        ldc 4
                        move2dinit
                        ldc 0x80000500
                        ldc 0x80000600
                        ldc 16
                        move2dVARIANT
                        ldc 123
                    loop: j loop
                    high:
                        ldc 0x80000800
                        ldc CHANNEL
                        ldc 1
                        in
                        ; A distinct high-priority MOVE2D overwrites private
                        ; geometry/filter state; low restoration must recover it.
                        ldc 4
                        ldc 4
                        ldc 1
                        move2dinit
                        ldc 0x80000500
                        ldc 0x80000900
                        ldc 4
                        move2dall
                        ldc 77
                        stopp
                    '''.replace('VARIANT', variant).replace(
                        'CHANNEL', '0x80000010' if link else '0x80000020')
                    with self.subTest(mode=mode, algorithm=algorithm, variant=variant, link=link):
                        records = run_harness(exe, source, -1, -1, -1, 8,
                                              int(link), -1, -1, 5)
                        writes = [r for r in records if r[0] == 'W' and
                                  0x80000600 <= int(r[1], 16) < 0x80000700]
                        expected = []
                        for row in range(4):
                            for col in range(16):
                                offset = row*32+col
                                value = 0 if col % 2 == 0 else offset
                                if (variant == 'all' or
                                    (variant == 'nonzero' and value != 0) or
                                    (variant == 'zero' and value == 0)):
                                    expected.append((0x80000600+offset, value))
                        actual = []
                        for w in writes:
                            lane = int(w[3], 16).bit_length()-1
                            actual.append((int(w[1], 16)+lane,
                                           (int(w[2], 16) >> (8*lane)) & 255))
                        self.assertEqual(actual, expected)
                        # Verify the interrupting transfer itself as well as
                        # restoration of the low-priority geometry and filter.
                        nested = []
                        for w in records:
                            if w[0] != 'W' or not 0x80000900 <= int(w[1], 16) < 0x80000904:
                                continue
                            for lane in range(4):
                                if int(w[3], 16) & (1 << lane):
                                    nested.append((int(w[1], 16)+lane,
                                                   (int(w[2], 16) >> (8*lane)) & 255))
                        self.assertEqual(nested, [(0x80000900, 0), (0x80000901, 1),
                                                  (0x80000902, 0), (0x80000903, 3)])
                        self.assertEqual(sum(r[0] == 'T' and r[2:4] == ['f', '5c'] and
                                             int(r[4], 16) == 4 for r in records), 1)
                        high = next(i for i, r in enumerate(records)
                                    if r[0] == 'T' and r[4] == '0000004d')
                        self.assertLess(sum(r in writes for r in records[:high]),
                                        len(expected))
                        opcode = {'all': '5c', 'nonzero': '5d', 'zero': '5e'}[variant]
                        self.assertEqual(sum(r[0] == 'T' and r[2:4] == ['f', opcode] and
                                             int(r[4], 16) == 16 for r in records), 1)
                        self.assertTrue(any(r[0] == 'T' and r[4] == '0000007b'
                                            for r in records[high:]))
