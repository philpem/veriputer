"""Phase 7c gate: hardware event channel pin behaviour (RTL).

Drives the real t425_top with tests/pins/event_pins.asm (parks on the event
channel, then spins) and checks the EventReq/EventAck/EventWaiting handshake
at the pin level (t425.pdf section 6, figure 6.1):

  * EventReq low: an `in` on the event channel raises EventWaiting and NOT
    EventAck;
  * EventReq high: EventAck goes high and EventWaiting low;
  * EventReq low again: EventAck goes low.

The harness records a JSONL line whenever either pin changes
(tb_t425.cpp --pins-out). The program boots through the real parallel link.
Event stimulus uses the
first body retirement as its epoch; the hardware clocks keep running through
startup. Full startup and body traces remain available with the pin trace.
"""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None

from tpasm import assemble
from cpu_boot import build_link_image
from scripts.run_link import golden_trace

DELAY = 100     # Body-relative cycles: EventReq low until DELAY, then high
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
        artifact_root = Path(ROOT) / 'sim/build/cpu-boot-traces'
        artifact_root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='event-pins-', dir=artifact_root))
        print(f'event pin boot artifacts: {directory}', file=sys.stderr)
        body, _ = assemble(
            (Path(ROOT) / 'tests/pins/event_pins.asm').read_text())
        program = build_link_image(body)
        stream = directory / 'boot.btl'
        stream.write_bytes(program.stream)
        (directory / 'payload.bin').write_bytes(body)
        pins, trace = directory / 'pins.jsonl', directory / 'trace.jsonl'
        command = [self._exe, '--link-stream', str(stream),
                   '--max-cycles', '200000', '--max-instructions', '1000',
                   '--eventreq-from-entry', '--eventreq-delay', str(DELAY),
                   '--eventreq-drop', str(DROP), '--pins-out', str(pins),
                   '--trace-out', str(trace)]
        (directory / 'command.json').write_text(json.dumps(command) + '\n')
        r = subprocess.run(command, capture_output=True, text=True, cwd=ROOT)
        (directory / 'run.log').write_text(r.stdout + r.stderr)
        self.assertIn(r.returncode, (0, 3),
                      f'unexpected exit {r.returncode}:\n{r.stdout}\n{r.stderr}')
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        startup = golden_trace(program, 0)
        (directory / 'golden-startup.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in startup))
        self.assertEqual(run_sim.diff_traces(run_sim.project(records[:len(startup)]), startup), [])
        self.assertGreater(len(records), len(startup))
        self.assertEqual(records[len(startup)]['pc'], program.entry_pc)
        self.assertTrue(any(row['fn'] == 15 and row['op'] == 7
                            for row in records[len(startup):]), 'body never executed Event IN')
        return [json.loads(line) for line in pins.read_text().splitlines() if line.strip()]

    def test_link_event_stimulus_requires_explicit_ordered_entry_epoch(self):
        for options in (
                ['--link-stream', 'unused', '--eventreq'],
                ['--eventreq-from-entry', '--eventreq-delay', '100'],
                ['--link-stream', 'unused', '--eventreq-from-entry',
                 '--eventreq-delay', '400', '--eventreq-drop', '100']):
            with self.subTest(options=options):
                result = subprocess.run([self._exe, *options], cwd=ROOT,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_handshake(self):
        recs = self.run_pins()
        self.assertTrue(recs, 'no pin transitions recorded')

        # EventWaiting rises (and EventAck stays low) while EventReq is low
        waits = [r for r in recs if r['waiting'] == 1 and r['ack'] == 0]
        self.assertTrue(waits, 'EventWaiting was never raised by the event in')
        park_cycle = waits[0]['body_cycle']
        self.assertGreaterEqual(park_cycle, 0, 'EventWaiting must come from the booted body')
        self.assertLess(park_cycle, DELAY,
                        'the park should precede the EventReq rise')

        self.assertGreater(waits[0]['cycle'], park_cycle, 'startup physical cycles must be retained')

        # EventAck rises and EventWaiting drops once EventReq is high
        acks = [r for r in recs if r['ack'] == 1 and r['waiting'] == 0]
        self.assertTrue(acks, 'EventAck was never raised by EventReq')
        ack_cycle = acks[0]['body_cycle']
        self.assertGreaterEqual(ack_cycle, DELAY,
                                'EventAck must not rise before EventReq')
        self.assertLess(ack_cycle, DROP,
                        'the wake should precede the EventReq drop')

        # EventAck drops again when EventReq goes low
        dropped = [r for r in recs
                   if r['body_cycle'] >= DROP and r['ack'] == 0 and r['waiting'] == 0]
        self.assertTrue(dropped, 'EventAck did not follow EventReq low')

        # never assert EventAck while EventWaiting (they are mutually exclusive
        # in this plain-in handshake)
        for r in recs:
            self.assertFalse(r['ack'] == 1 and r['waiting'] == 1,
                             f"ack and waiting both high at cycle {r['cycle']}")


if __name__ == '__main__':
    unittest.main()
