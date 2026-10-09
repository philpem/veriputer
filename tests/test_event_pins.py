"""Phase 7c gate: hardware event channel pin behaviour (RTL).

Drives the real t425_top with tests/pins/event_pins.asm (parks on the event
channel, then spins) and checks the EventReq/EventAck/EventWaiting handshake
at the pin level (t425.pdf section 6, figure 6.1):

  * EventReq low: an `in` on the event channel raises EventWaiting and NOT
    EventAck;
  * EventReq high: EventAck goes high and EventWaiting low;
  * EventReq low again: EventAck goes low.

The harness records a JSONL line whenever either pin changes
(tb_t425.cpp --pins-out). The DUT never halts (the program spins), so the run
ends on --max-cycles with exit code 3; that is expected here.
"""

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None

ENTRY = '0x80000070'
DELAY = 100     # EventReq low for the first DELAY cycles, then high
DROP = 400      # EventReq low again from DROP (after the wake)


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


@unittest.skipUnless(verilator_available() and run_sim is not None,
                     'verilator not installed')
class TestEventPins(unittest.TestCase):
    _exe = None

    @classmethod
    def setUpClass(cls):
        cls._exe = run_sim.build('t425_top')

    def run_pins(self):
        bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(bindir, exist_ok=True)
        bin_path = os.path.join(bindir, 'event_pins.bin')
        subprocess.run(
            [sys.executable, os.path.join(ROOT, 'tools', 'tpasm.py'),
             os.path.join(ROOT, 'tests', 'pins', 'event_pins.asm'),
             '-o', bin_path],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': os.path.join(ROOT, 'tools')})
        pins = os.path.join(bindir, 'event_pins_pins.jsonl')
        r = subprocess.run(
            [self._exe, '--mem-load', bin_path, '--mem-base', ENTRY,
             '--max-cycles', str(DROP + 200),
             '--eventreq-delay', str(DELAY), '--eventreq-drop', str(DROP),
             '--pins-out', pins],
            capture_output=True, text=True, cwd=ROOT)
        # the spinning program never halts: exit 3 (timeout) is expected
        self.assertIn(r.returncode, (0, 3),
                      f'unexpected exit {r.returncode}:\n{r.stdout}\n{r.stderr}')
        with open(pins) as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_handshake(self):
        recs = self.run_pins()
        self.assertTrue(recs, 'no pin transitions recorded')

        # EventWaiting rises (and EventAck stays low) while EventReq is low
        waits = [r for r in recs if r['waiting'] == 1 and r['ack'] == 0]
        self.assertTrue(waits, 'EventWaiting was never raised by the event in')
        park_cycle = waits[0]['cycle']
        self.assertLess(park_cycle, DELAY,
                        'the park should precede the EventReq rise')

        # EventAck rises and EventWaiting drops once EventReq is high
        acks = [r for r in recs if r['ack'] == 1 and r['waiting'] == 0]
        self.assertTrue(acks, 'EventAck was never raised by EventReq')
        ack_cycle = acks[0]['cycle']
        self.assertGreaterEqual(ack_cycle, DELAY,
                                'EventAck must not rise before EventReq')
        self.assertLess(ack_cycle, DROP,
                        'the wake should precede the EventReq drop')

        # EventAck drops again when EventReq goes low
        dropped = [r for r in recs
                   if r['cycle'] >= DROP and r['ack'] == 0 and r['waiting'] == 0]
        self.assertTrue(dropped, 'EventAck did not follow EventReq low')

        # never assert EventAck while EventWaiting (they are mutually exclusive
        # in this plain-in handshake)
        for r in recs:
            self.assertFalse(r['ack'] == 1 and r['waiting'] == 1,
                             f"ack and waiting both high at cycle {r['cycle']}")


if __name__ == '__main__':
    unittest.main()
