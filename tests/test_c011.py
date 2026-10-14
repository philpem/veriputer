"""Phase 5 gate: IMS C011/C012 link adaptor conformance.

Builds the cycle-level Verilator harness (tb/tb_c011.cpp) against the C011
front-end RTL (rtl/adapters/c011_mode1.v / c011_mode2.v) and diffs it against the
independent Python oracle (tools/c011.py) cycle-for-cycle, then runs a
Mode 1 <-> Mode 2 round trip over a real Phase 4c bit-serial engine
(tb/c011_pair.v). Behaviours are traced to c011.pdf:

  * Mode 1 input handshake (section 5.1): IValid -> DATA frame ->
    acknowledge -> IAck -> IValid low -> IAck low;
  * Mode 1 output handshake (section 5.2): DATA in -> QValid -> QAck ->
    acknowledge out -> QValid low;
  * Mode 2 register file (section 6.4, table 6.1): read/write of the input
    data, output data and both status registers, including the Invalid
    selectors;
  * data-present / output-ready flag transitions (sections 6.4.2/6.4.4);
  * InputInt / OutputInt assertion and masking (sections 6.5/6.6);
  * Reset state (section 3.5);
  * interoperability: a byte sent by a Mode 1 adaptor is delivered by a
    Mode 2 adaptor and vice versa (tb/c011_pair.v).
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from c011 import C011Mode1, C011Mode2  # noqa: E402

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None


def verilator_available():
    return shutil.which('verilator') is not None


# ----------------------------------------------------------------------
# harness plumbing
# ----------------------------------------------------------------------
_build_cache = {}


def build(top):
    if top not in _build_cache:
        _build_cache[top] = run_sim.build(top)
    return _build_cache[top]


def run_replay(exe, rows, wd, name):
    stim = os.path.join(wd, name + '.stim')
    out = os.path.join(wd, name + '.out')
    with open(stim, 'w') as f:
        for row in rows:
            f.write(' '.join(str(x) for x in row) + '\n')
    r = subprocess.run([exe, '--stim', stim, '--out', out],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f'{name}: harness rc={r.returncode}: {r.stderr}')
    with open(out) as f:
        return [list(map(int, line.split())) for line in f if line.strip()]


def diff_mode1(rtl, name):
    g = C011Mode1()
    for i, r in enumerate(rtl):
        go = g.step(r[1], r[2], r[3], r[4], r[5], r[6])
        got = (r[7], r[8], r[9], r[10], r[11], r[12])
        exp = (go['iack'], go['q_d'], go['qvalid'],
               go['tx_d'], go['tx_valid'], go['rx_ack'])
        if got != exp:
            raise AssertionError(f'{name}: cycle {i} RTL{got} != golden{exp}')


def diff_mode2(rtl, name):
    g = C011Mode2()
    for i, r in enumerate(rtl):
        go = g.step(r[1], r[2], r[3], r[4], r[5], r[6], r[7])
        got = (r[8], r[9], r[10], r[11], r[12], r[13], r[14])
        exp = (go['d_o'], go['d_oe'], go['input_int'], go['output_int'],
               go['tx_d'], go['tx_valid'], go['rx_ack'])
        if got != exp:
            raise AssertionError(f'{name}: cycle {i} RTL{got} != golden{exp}')


# mode 1 stimulus row: (ivalid, id, qack, ltack, lrv, lrd)
M1_IDLE = (0, 0, 0, 0, 0, 0)


def m1(n, row=None):
    return [row or M1_IDLE] * n


# mode 2 stimulus row: (di, rs, rnotw, csn, ltack, lrv, lrd)
M2_IDLE = (0, 0, 1, 1, 0, 0, 0)


def m2(n, row=None):
    return [row or M2_IDLE] * n


def bus_write(rows, rs, val):
    """Append a Mode 2 register write (selects latched on notCS falling,
    data written on notCS rising)."""
    rows += [(val & 0xFF, rs & 3, 0, 1, 0, 0, 0)]
    rows += [(val & 0xFF, rs & 3, 0, 0, 0, 0, 0)]
    rows += [(val & 0xFF, rs & 3, 0, 1, 0, 0, 0)]
    rows += [M2_IDLE]


def bus_read(rows, rs):
    """Append a Mode 2 register read; return the index of the row whose
    dumped d_o/d_oe carries the value (the second notCS-low cycle)."""
    rows += [(0, rs & 3, 1, 1, 0, 0, 0)]
    rows += [(0, rs & 3, 1, 0, 0, 0, 0)]      # notCS low: selects latch
    idx = len(rows)
    rows += [(0, rs & 3, 1, 0, 0, 0, 0)]      # notCS low: bus drives here
    rows += [(0, rs & 3, 1, 1, 0, 0, 0)]
    rows += [M2_IDLE]
    return idx


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestC011Mode1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wd = os.path.join(ROOT, 'sim', 'build', 'c011')
        os.makedirs(cls.wd, exist_ok=True)
        cls.m1exe = build('c011_mode1')

    def test_input_handshake(self):
        rows = m1(2) + m1(6, (1, 0xA5, 0, 0, 0, 0))
        rows += [(1, 0xA5, 0, 1, 0, 0)]        # link acknowledge returns
        rows += m1(4, (1, 0xA5, 0, 0, 0, 0))
        rows += m1(4, (0, 0xA5, 0, 0, 0, 0))   # IValid drops
        rows += m1(2)
        rtl = run_replay(self.m1exe, rows, self.wd, 'm1_in')
        diff_mode1(rtl, 'm1 input handshake')
        # the transmitted byte was 0xA5 on the link lane
        self.assertIn(0xA5, [r[10] for r in rtl if r[11]],
                      'no DATA byte 0xA5 offered to the link')
        # IAck rose only after the acknowledge, and dropped with IValid
        self.assertIn(1, [r[7] for r in rtl], 'IAck never went high')
        self.assertEqual(rtl[-1][7], 0, 'IAck did not drop after IValid low')

    def test_output_back_to_back_while_qack_high(self):
        # H1: a second DATA byte arriving while QAck is still high (the
        # peripheral has not released it after the first byte) must not be
        # lost. The output buffer is overwritten (c011.pdf section 5.2,
        # table 5.2 note 4; figure 5.2 shows back-to-back packets), so the
        # byte must be presented and acknowledged.
        rows = m1(2)
        rows += m1(6, (0, 0, 0, 0, 1, 0x11))   # first byte delivered
        rows += m1(1, (0, 0, 1, 0, 1, 0x11))   # QAck: first byte read
        # QAck stays high for >20 link bit times; the lane drops then a
        # second byte arrives while QAck is still high.
        rows += m1(24, (0, 0, 1, 0, 0, 0x00))  # QAck high, link idle
        rows += m1(2, (0, 0, 1, 0, 1, 0x22))   # second byte, QAck high
        rows += m1(2, (0, 0, 1, 0, 1, 0x22))   # QAck still high
        rows += m1(2, (0, 0, 0, 0, 0, 0x00))   # QAck released
        rows += m1(2)
        rtl = run_replay(self.m1exe, rows, self.wd, 'm1_back2back')
        diff_mode1(rtl, 'm1 output back-to-back')
        # the second byte was presented on Q0-7 with QValid high...
        self.assertIn(0x22, [r[8] for r in rtl if r[9]],
                      'second byte 0x22 was dropped (never presented)')
        # ...and acknowledged exactly once per delivered byte.
        acks = [r[12] for r in rtl].count(1)
        self.assertEqual(acks, 2,
                         'expected one link acknowledge per delivered byte')

    def test_output_handshake(self):
        rows = m1(2)
        rows += m1(6, (0, 0, 0, 0, 1, 0x3C))   # link delivers a byte
        rows += m1(1, (0, 0, 0, 0, 1, 0x3C))
        rows += m1(2, (0, 0, 1, 0, 1, 0x3C))   # QAck asserted
        rows += m1(2, (0, 0, 1, 0, 0, 0x3C))   # QAck still high, link idle
        rows += m1(2, (0, 0, 0, 0, 0, 0x3C))   # QAck released
        rows += m1(2)
        rtl = run_replay(self.m1exe, rows, self.wd, 'm1_out')
        diff_mode1(rtl, 'm1 output handshake')
        self.assertIn(0x3C, [r[8] for r in rtl if r[9]],
                      'Q0-7 never carried 0x3C with QValid high')
        self.assertIn(1, [r[12] for r in rtl],
                      'no acknowledge pulse to the link on QAck')
        self.assertEqual(rtl[-1][9], 0, 'QValid did not drop')


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestC011Mode2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wd = os.path.join(ROOT, 'sim', 'build', 'c011')
        os.makedirs(cls.wd, exist_ok=True)
        cls.m2exe = build('c011_mode2')

    def test_reset_state(self):
        rows = m2(6)
        rtl = run_replay(self.m2exe, rows, self.wd, 'm2_reset')
        diff_mode2(rtl, 'm2 reset')
        self.assertEqual(rtl[0][11], 0, 'OutputInt high after reset')
        self.assertEqual(rtl[0][10], 0, 'InputInt high after reset')
        self.assertEqual(rtl[0][9], 0, 'D0-7 not high-Z after reset')
        # output status: output-ready set high by Reset
        idx = bus_read(rows, 3)
        rtl = run_replay(self.m2exe, rows, self.wd, 'm2_reset_read')
        diff_mode2(rtl, 'm2 reset read')
        self.assertEqual(rtl[idx][9], 1, 'output status not read')
        self.assertEqual(rtl[idx][8] & 1, 1, 'output-ready not set by Reset')

    def test_register_read_write(self):
        rows = m2(2)
        bus_write(rows, 2, 0x02)               # input status: int-enable=1
        rd_in = bus_read(rows, 2)
        bus_write(rows, 3, 0x03)               # output status: ready=0?, ie=1
        rd_out = bus_read(rows, 3)
        rd_invalid = bus_read(rows, 1)         # Invalid read -> high-Z
        rows += m2(2)
        rtl = run_replay(self.m2exe, rows, self.wd, 'm2_regs')
        diff_mode2(rtl, 'm2 register r/w')
        self.assertEqual(rtl[rd_in][8] & 0x02, 0x02,
                         'input interrupt-enable did not read back')
        self.assertEqual(rtl[rd_in][8] & 0x01, 0,
                         'data-present set with no byte received')
        self.assertEqual(rtl[rd_out][8] & 0x02, 0x02,
                         'output interrupt-enable did not read back')
        self.assertEqual(rtl[rd_out][8] & 0x01, 1,
                         'output-ready should stay set (write wrote bit0=0)')
        self.assertEqual(rtl[rd_invalid][9], 0,
                         'Invalid register read drove the bus')

    def test_input_path_and_interrupt(self):
        rows = m2(2)
        bus_write(rows, 2, 0x02)               # enable InputInt
        rows += m2(8, (0, 0, 1, 1, 0, 1, 0x5A))  # link delivers 0x5A
        idx = bus_read(rows, 0)                # read data reg: clears + acks
        rd_status = bus_read(rows, 2)          # data-present must now be clear
        rows += m2(2)
        rtl = run_replay(self.m2exe, rows, self.wd, 'm2_input')
        diff_mode2(rtl, 'm2 input path')
        self.assertIn(1, [r[10] for r in rtl],
                      'InputInt never asserted with data-present + enable')
        self.assertEqual(rtl[idx][8], 0x5A, 'input data register wrong')
        self.assertIn(1, [r[14] for r in rtl],
                      'no acknowledge pulse when reading the data register')
        self.assertEqual(rtl[rd_status][8] & 1, 0,
                         'data-present not cleared by the read')

    def test_output_path_and_interrupt(self):
        rows = m2(2)
        bus_write(rows, 3, 0x02)               # enable OutputInt
        bus_write(rows, 1, 0xC3)               # write the data register
        rows += m2(4, (0, 0, 1, 1, 0, 0, 0))
        # return the link acknowledge (frame sent + ack received)
        rows += [(0, 0, 1, 1, 1, 0, 0)]
        rows += m2(4, (0, 0, 1, 1, 0, 0, 0))
        rd_out = bus_read(rows, 3)
        rows += m2(2)
        rtl = run_replay(self.m2exe, rows, self.wd, 'm2_output')
        diff_mode2(rtl, 'm2 output path')
        self.assertIn(0xC3, [r[12] for r in rtl if r[13]],
                      'output data never offered to the link as 0xC3')
        self.assertEqual(rtl[rd_out][8] & 1, 1,
                         'output-ready not restored after the acknowledge')
        self.assertIn(1, [r[11] for r in rtl],
                      'OutputInt never asserted')


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestC011RoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wd = os.path.join(ROOT, 'sim', 'build', 'c011')
        os.makedirs(cls.wd, exist_ok=True)
        cls.pairexe = build('c011_pair')

    def test_mode1_to_mode2_and_back(self):
        out = os.path.join(self.wd, 'pair.json')
        r = subprocess.run([self.pairexe, '--out', out],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out) as f:
            res = json.load(f)
        # A -> B
        self.assertEqual(res['sent_a'], 0xA5)
        self.assertEqual(res['b_read'], 0xA5,
                         'Mode 1 byte did not arrive at the Mode 2 adaptor')
        self.assertEqual(res['data_present_seen'], 1)
        self.assertEqual(res['input_int_seen'], 1,
                         'InputInt did not assert on the received byte')
        self.assertEqual(res['iint_low_after_read'], 1,
                         'InputInt did not clear after the read')
        self.assertEqual(res['iack'], 1,
                         'Mode 1 IAck did not complete over the wire')
        # B -> A
        self.assertEqual(res['sent_b'], 0x3C)
        self.assertEqual(res['qvalid'], 1)
        self.assertEqual(res['q_d'], 0x3C,
                         'Mode 2 byte did not arrive at the Mode 1 adaptor')
        self.assertEqual(res['qvalid_low'], 1)
        self.assertEqual(res['out_ready_before'], 1)
        self.assertEqual(res['out_ready_after'], 1,
                         'output-ready not restored after the round trip')
        self.assertEqual(res['output_int_after'], 1)


if __name__ == '__main__':
    unittest.main()
