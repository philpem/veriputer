"""Phase 7c gate: hardware event channel (hc 8) in the golden model.

t425.pdf section 6: an `in` on the event channel word (#80000020) parks the
process and raises EventWaiting; EventReq high wakes it (clears the word,
raises EventAck, drops EventWaiting); EventAck follows EventReq low. `enbc`
on the event channel does NOT raise EventWaiting.

Golden-only unit tests; the RTL trace-equivalence gate is the asm corpus
tests/asm/sec_event.asm, and the pin-level handshake is tests/test_event_pins.py.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from golden import (Machine, NOT_PROCESS_P, READY_P, GOTO_SNP_BIT,  # noqa: E402
                    IPTR_S, STATE_S, EVENT_WORD, EVENT_CHAN)

M32 = 0xFFFFFFFF
SEC_IN = 0x07       # secondary opcode: in
SEC_ENBC = 0x48     # secondary opcode: enbc


def parked(event_req=True, priority=1):
    """A low-priority process parked on the event channel (EventWaiting)."""
    m = Machine(event_req=event_req)
    m.Priority = priority
    m.Wptr = 0x80000E00
    m.WdescReg = m.Wptr | priority
    m.A, m.B, m.C = 0, EVENT_WORD, 0
    m.Iptr = 0x80000110
    m._secondary(SEC_IN)
    return m


class TestEventPark(unittest.TestCase):
    def test_park_sets_waiting_and_stores_word(self):
        m = parked()
        self.assertTrue(m.event_waiting)
        self.assertFalse(m.event_ack)
        self.assertEqual(m.rword(EVENT_WORD), m.WdescReg)
        self.assertEqual(m.rword(m.Wptr + 4 * IPTR_S), 0x80000110)
        self.assertTrue(m.StatusReg & GOTO_SNP_BIT)
        # the event park is the hard-channel shape: no Pointer.s write
        self.assertEqual(m.event_pri, 1)

    def test_wake_clears_word_and_acks(self):
        m = parked()
        m.Wptr = NOT_PROCESS_P      # scheduler has gone idle
        self.assertTrue(m._event_consume(1))
        self.assertTrue(m.event_ack)
        self.assertFalse(m.event_waiting)
        self.assertEqual(m.rword(EVENT_WORD), NOT_PROCESS_P)
        self.assertEqual(m.Wptr, 0x80000E00)    # Run() took it directly
        self.assertEqual(m.Priority, 1)

    def test_no_wake_without_event_req(self):
        m = parked(event_req=False)
        m.Wptr = NOT_PROCESS_P
        self.assertFalse(m._event_consume(1))
        self.assertFalse(m.event_ack)
        self.assertTrue(m.event_waiting)

    def test_ack_follows_req_low(self):
        m = parked()
        m.Wptr = NOT_PROCESS_P
        m._event_consume(1)
        self.assertTrue(m.event_ack)
        m.event_req = False
        m._service_event_level()
        self.assertFalse(m.event_ack)
        self.assertTrue(m.event_req_seen_low)   # re-armed for the next edge

    def test_wrong_priority_slot_does_not_wake(self):
        m = parked(priority=1)      # parked process is LOW
        m.Wptr = NOT_PROCESS_P
        self.assertFalse(m._event_consume(0))   # hi slot must not take it
        self.assertTrue(m.event_waiting)


class TestEventEnbc(unittest.TestCase):
    def test_enbc_does_not_raise_event_waiting(self):
        m = Machine(event_req=True)
        m.Priority = 1
        m.Wptr = 0x80000E00
        m.WdescReg = m.Wptr | 1
        m.wword(EVENT_WORD, NOT_PROCESS_P)
        m.A = 1                 # guard enabled (A != FALSE)
        m.B = EVENT_WORD        # channel
        m._secondary(SEC_ENBC)
        self.assertFalse(m.event_waiting)
        self.assertFalse(m.event_ack)
        # An asserted event reports a ready guard without claiming the word.
        self.assertEqual(m.rword(EVENT_WORD), NOT_PROCESS_P)
        self.assertEqual(m.rword(m.Wptr + 4 * STATE_S), READY_P)


if __name__ == '__main__':
    unittest.main()
