"""Phase 4c gate: link_serial bit-level protocol conformance.

Builds the bit-level Verilator harness (tb/tb_link_serial.cpp) against
rtl/t425/links/link_serial.v and diffs it against the Python golden model
(tools/serial_link.py) cycle-for-cycle at bit resolution. Covers:

  * framing round-trip: DATA frames on ser_in -> bytes delivered to the
    engine (with auto-ack backpressure and an ACK frame emitted); bytes on
    the parallel TX side -> correct DATA frames on ser_out (with an injected
    ACK completing the byte);
  * pin loopback: two serializers cross-wired, both directions;
  * a scripted hostile peer: missing stop bit, spurious start glitch, wrong
    marker, an ACK where data was expected -- each must be rejected without a
    spurious byte and must resync in time to accept a following valid frame;
  * an oversample / bit-rate sweep (including 40 MHz / 10 Mbit/s = CLKS 4 and
    the 100 MHz / 10 Mbit/s 10x-oversampled case).

The bit-level golden is the oracle for the single-serializer scenarios; the
loopback scenario is checked for byte identity and completion.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from serial_link import LinkSerial, data_frame_bits, ack_frame_bits  # noqa: E402

try:
    import run_sim  # noqa: E402
except Exception:  # pragma: no cover
    run_sim = None


def verilator_available():
    import shutil
    return shutil.which('verilator') is not None


# (CLKS_PER_BIT, OVERSAMPLE). OVERSAMPLE=1 is the degenerate single-sample
# receiver (accepted per FINDINGS F10; requires CLKS_PER_BIT >= 4 for BASE0).
SWEEP = [(4, 4), (4, 2), (4, 1), (6, 3), (12, 3), (8, 4), (8, 8), (8, 1),
         (10, 10), (16, 8), (16, 16), (40, 8)]
LOOPBACK_SWEEP = [(4, 4), (4, 1), (6, 3), (12, 3), (8, 8), (8, 1),
                  (10, 10), (40, 8)]

# Include odd periods and wider sample spacing in the adjacent-frame checks.
ADJACENT_SWEEP = SWEEP + [(5, 5), (9, 3), (12, 4), (12, 6), (15, 3)]

_build_cache = {}


def build(top, c, o):
    key = (top, c, o)
    if key not in _build_cache:
        _build_cache[key] = run_sim.build(
            top, [f'-GCLKS_PER_BIT={c}', f'-GOVERSAMPLE={o}'], tag=f'_c{c}o{o}')
    return _build_cache[key]


def idle(n):
    return [(0, 0, 0, 0)] * n


def frame_rows(bits, c):
    rows = []
    for b in bits:
        rows += [(b, 0, 0, 0)] * c
    return rows


def run_replay(exe, rows, workdir, name, auto_ack=True, registered_tx=False):
    stim = os.path.join(workdir, name + '.stim')
    out = os.path.join(workdir, name + '.out')
    with open(stim, 'w') as f:
        for si, tv, td, ra in rows:
            f.write(f'{si} {tv} {td} {ra}\n')
    r = subprocess.run([exe, '--mode', 'replay', '--stim', stim,
                        '--out', out] + (['--auto-ack'] if auto_ack else []) +
                       (['--registered-tx'] if registered_tx else []),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f'{name}: harness rc={r.returncode}: {r.stderr}')
    with open(out) as f:
        return [list(map(int, line.split())) for line in f if line.strip()]


def diff_golden(rtl, c, o, name):
    # Replay the inputs as actually applied by the harness (the auto-ack
    # column row[8] is an output-driven stimulus, so it is read back from the
    # RTL trace rather than taken from `rows`).
    g = LinkSerial(c, o)
    for i, row in enumerate(rtl):
        go = g.step(row[1], row[3], row[4], row[8])
        if (row[2], row[5], row[6], row[7]) != (go['so'], go['ta'],
                                                go['rv'], go['rd']):
            raise AssertionError(
                f'{name}: cycle {i} RTL(so={row[2]} ta={row[5]} rv={row[6]} '
                f'rd={row[7]}) != golden(so={go["so"]} ta={go["ta"]} '
                f'rv={go["rv"]} rd={go["rd"]})')


def delivered(rtl):
    return [row[7] for row in rtl if row[6]]


def tx_ack_cycles(rtl):
    return [i for i, row in enumerate(rtl) if row[5]]


def decode_ser_frames(rtl, c):
    """Decode the ser_out bit stream into (type, value) frames at the wire
    bit period. Assumes the stream starts idle-low and frames are aligned to
    bit periods (the RTL's own contract)."""
    bits = [row[2] for row in rtl]
    frames = []
    i = 0
    n = len(bits)
    while i < n:
        # find a start bit (high for at least one bit period, but the exact
        # alignment is the RTL's; scan for the rising edge then sample at
        # bit centres using the known period)
        if bits[i] == 0:
            i += 1
            continue
        # i is the first cycle of a start bit region; assume centre at i+c//2
        start = i
        # align: move to the centre of the start bit using c//2 + 2 latency
        centre = start + c // 2
        def sample(k):
            return bits[centre + k * c] if 0 <= centre + k * c < n else 0
        marker = sample(1)
        length = 11 if marker else 3
        if start + length * c > n:
            raise AssertionError('truncated outgoing serial frame')
        for k in range(length):
            period = bits[start + k * c:start + (k + 1) * c]
            if period != [sample(k)] * c:
                raise AssertionError('outgoing bit period is not constant')
        if sample(length - 1) != 0:
            raise AssertionError('outgoing stop bit is not low')
        if marker == 1:
            val = 0
            for k in range(8):
                val |= sample(2 + k) << k
            frames.append(('data', val))
            i = start + 11 * c
        else:
            frames.append(('ack', None))
            i = start + 3 * c
    return frames


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestLinkSerial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wd = os.path.join(ROOT, 'sim', 'build', 'link_serial')
        os.makedirs(cls.wd, exist_ok=True)

    def test_adjacent_data_and_ack(self):
        # Each input token includes its complete low stop bit, but there is no
        # extra idle interval between tokens. DATA and ACK share one wire in
        # full duplex, so either order is legal while our DATA awaits its ACK.
        for c, o in ADJACENT_SWEEP:
            exe = build('link_serial_dut', c, o)
            for phase in range(c):
                for byte in (0x00, 0x55, 0x80, 0xFF):
                    for data_first in (True, False):
                        with self.subTest(c=c, o=o, phase=phase, byte=byte,
                                          data_first=data_first):
                            data, ack = data_frame_bits(byte), ack_frame_bits()
                            bits = data + ack if data_first else ack + data
                            incoming = (idle(16 * c + phase) + frame_rows(bits, c)
                                        + idle(4 * c))
                            # Keep the incoming byte pending across the peer's
                            # ACK; consume it only after both tokens complete.
                            rows = [(si, int(i == 0), 0x42, 0)
                                    for i, (si, _, _, _) in enumerate(incoming)]
                            consume = len(rows)
                            rows += [(0, 0, 0, 1)] + idle(8 * c)
                            name = f'adjacent_{c}_{o}_{phase}_{byte}_{int(data_first)}'
                            rtl = run_replay(exe, rows, self.wd, name, auto_ack=False)
                            self.assertEqual([r[7] for r in rtl if r[6] and r[8]],
                                             [byte], 'receive exactly one byte')
                            acks = tx_ack_cycles(rtl)
                            self.assertEqual(len(acks), 1, 'retire our DATA once')
                            self.assertLess(acks[0], consume,
                                            'peer ACK must pass a pending RX byte')
                            self.assertEqual(decode_ser_frames(rtl, c),
                                             [('data', 0x42), ('ack', None)])
                            self.assertEqual(rtl[-1][6], 0)
                            diff_golden(rtl, c, o, name)

    def test_majority_rejects_single_cycle_data_glitches(self):
        for c, o in ADJACENT_SWEEP:
            if o < 3:
                continue
            exe = build('link_serial_dut', c, o)
            for byte in (0x00, 0xFF):
                rows = idle(3) + frame_rows(data_frame_bits(byte), c) + idle(8 * c)
                # Invert the centre clock of every payload bit. The two
                # surrounding samples must outvote each isolated disturbance.
                for bit in range(8):
                    index = 3 + (2 + bit) * c + c // 2
                    si, tv, td, ra = rows[index]
                    rows[index] = (1 - si, tv, td, ra)
                name = f'majority_noise_{c}_{o}_{byte}'
                rtl = run_replay(exe, rows, self.wd, name)
                self.assertEqual(delivered(rtl), [byte], name)
                diff_golden(rtl, c, o, name)

    def test_pending_rx_allows_tx_ack(self):
        for c, o in SWEEP:
            exe = build('link_serial_dut', c, o)
            # Opposite DATA remains unconsumed while our ACK arrives.
            incoming = (idle(4) + frame_rows(data_frame_bits(0x96), c) +
                        idle(8 * c) + frame_rows(ack_frame_bits(), c) +
                        idle(30 * c))
            rows = [(si, int(i == 0), 0x53, 0)
                    for i, (si, _, _, _) in enumerate(incoming)]
            rtl = run_replay(exe, rows, self.wd, f'retire_pending_{c}_{o}',
                             auto_ack=False)
            self.assertEqual(len(tx_ack_cycles(rtl)), 1)
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x53)])
            offered = [r for r in rtl if r[6]]
            self.assertTrue(offered)
            self.assertTrue(all(r[7] == 0x96 for r in offered))
            self.assertEqual(rtl[-1][6], 1)
            diff_golden(rtl, c, o, 'pending RX ACK')

    def test_idle_ack_cannot_credit_future_tx(self):
        for c, o in SWEEP:
            exe = build('link_serial_dut', c, o)
            prefix = idle(4) + frame_rows(ack_frame_bits(), c) + idle(4 * c)
            rows = prefix + [(0, 1, 0x62, 0)] * (24 * c)
            rtl = run_replay(exe, rows, self.wd, f'idle_ack_{c}_{o}')
            self.assertEqual(tx_ack_cycles(rtl), [])
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x62)])
            diff_golden(rtl, c, o, 'idle ACK')

    def test_ack_token_ownership_and_overlap(self):
        for c, o in SWEEP:
            exe = build('link_serial_dut', c, o)
            # ACK begins idle; TX is captured only after its start reaches
            # the synchronizer. Token completion must not credit this TX.
            prefix = idle(4) + frame_rows(ack_frame_bits(), c)
            rows = [(si, int(i >= 4 + c + 4), 0x71, 0)
                    for i, (si, _, _, _) in enumerate(prefix + idle(24 * c))]
            rtl = run_replay(exe, rows, self.wd, f'straddle_ack_{c}_{o}')
            self.assertEqual(tx_ack_cycles(rtl), [])
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x71)])
            diff_golden(rtl, c, o, 'straddling idle ACK')
            # Real T425 peers may ACK before the DATA stop bit is sent.
            incoming = idle(5 * c) + frame_rows(ack_frame_bits(), c) + idle(30 * c)
            rtl = run_replay(exe, [(si, int(i == 0), 0x71, 0)
                                    for i, (si, _, _, _) in enumerate(incoming)],
                             self.wd, f'overlap_ack_{c}_{o}')
            self.assertEqual(len(tx_ack_cycles(rtl)), 1)
            self.assertGreater(tx_ack_cycles(rtl)[0], 11 * c)
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x71)])
            diff_golden(rtl, c, o, 'overlapped ACK')

    def test_pending_rx_overrun_and_consumption(self):
        for c, o in SWEEP:
            exe = build('link_serial_dut', c, o)
            incoming = (idle(4) + frame_rows(data_frame_bits(0x96), c) +
                        idle(4 * c) + frame_rows(data_frame_bits(0x33), c) +
                        idle(4 * c) + frame_rows(ack_frame_bits(), c) + idle(4 * c))
            rows = [(si, int(i == 0), 0x53, 0)
                    for i, (si, _, _, _) in enumerate(incoming)]
            rows += [(0, 0, 0, 1)] + idle(20 * c)
            rtl = run_replay(exe, rows, self.wd, f'overrun_consume_{c}_{o}',
                             auto_ack=False)
            self.assertEqual([r[7] for r in rtl if r[6] and r[8]], [0x96])
            self.assertEqual(len(tx_ack_cycles(rtl)), 1)
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x53), ('ack', None)])
            self.assertEqual(rtl[-1][6], 0)
            diff_golden(rtl, c, o, 'RX overrun and consumption')

    def test_registered_retirement_exact_frame_count(self):
        for c, o in SWEEP:
            exe = build('link_serial_dut', c, o)
            incoming = idle(16 * c) + frame_rows(ack_frame_bits(), c) + idle(30 * c)
            rows = [(si, 1, 0x53, 0) for si, _, _, _ in incoming]
            rtl = run_replay(exe, rows, self.wd, f'retire_exact_{c}_{o}',
                             registered_tx=True)
            self.assertEqual(len(tx_ack_cycles(rtl)), 1)
            self.assertEqual(decode_ser_frames(rtl, c), [('data', 0x53)])
            diff_golden(rtl, c, o, 'registered retirement')

    def test_rx_roundtrip_and_ack(self):
        for (c, o) in SWEEP:
            exe = build('link_serial_dut', c, o)
            for byte in (0x00, 0xA5, 0x3C, 0xFF):
                rows = idle(3) + frame_rows(data_frame_bits(byte), c) + idle(4 * c + 8)
                rtl = run_replay(exe, rows, self.wd, f'rx_c{c}o{o}_{byte}')
                diff_golden(rtl, c, o, f'rx c={c} o={o} byte={byte}')
                self.assertEqual(delivered(rtl), [byte],
                                 f'RX c={c} o={o} byte={byte}')

    def test_tx_framing_and_backpressure(self):
        for (c, o) in SWEEP:
            exe = build('link_serial_dut', c, o)
            for byte in (0x5A, 0xC3):
                n = 16 * c + 120
                si = [0] * n
                tv = [0] * n
                td = [0] * n
                ra = [0] * n
                for i in range(2, n):
                    tv[i] = 1
                    td[i] = byte
                # inject an ACK frame after the data frame would have finished
                p = 2 + 11 * c + 4
                for b in ack_frame_bits():
                    for k in range(c):
                        if p < n:
                            si[p] = b
                        p += 1
                rows = list(zip(si, tv, td, ra))
                rtl = run_replay(exe, rows, self.wd, f'tx_c{c}o{o}_{byte}',
                                 registered_tx=True)
                diff_golden(rtl, c, o, f'tx c={c} o={o} byte={byte}')
                frames = decode_ser_frames(rtl, c)
                datas = [v for (t, v) in frames if t == 'data']
                self.assertEqual(datas, [byte],
                              f'TX c={c} o={o}: no data frame for {byte:#x} '
                              f'(frames={frames})')
                self.assertEqual(len(tx_ack_cycles(rtl)), 1,
                                        f'TX c={c} o={o}: no par_tx_ack')

    def _hostile_case(self, name, bad_rows, c, o, valid_byte=0x69):
        exe = build('link_serial_dut', c, o)
        rows = idle(2) + bad_rows + idle(4 * c) + \
            frame_rows(data_frame_bits(valid_byte), c) + idle(4 * c + 8)
        rtl = run_replay(exe, rows, self.wd, f'{name}_c{c}o{o}')
        diff_golden(rtl, c, o, f'{name} c={c} o={o}')
        got = delivered(rtl)
        self.assertEqual(got, [valid_byte],
                         f'{name} c={c} o={o}: expected only the valid byte, '
                         f'got {got}')

    def test_hostile_missing_stop(self):
        for (c, o) in SWEEP:
            bad = data_frame_bits(0xAA)[:-1] + [1]   # stop bit forced high
            self._hostile_case('badstop', frame_rows(bad, c), c, o)

    def test_hostile_spurious_start_glitch(self):
        for (c, o) in SWEEP:
            # a short high glitch while idle must not be taken as a start bit
            bad = [(1, 0, 0, 0)] + idle(6)
            self._hostile_case('glitch', bad, c, o)

    def test_hostile_wrong_marker(self):
        for (c, o) in SWEEP:
            # A DATA frame whose marker bit is flipped to 0 is interpreted as
            # an ACK of length 3 and must not be delivered as data. Use an
            # all-zeros payload so the corrupt tail is idle-like (the protocol
            # has no delimiter that could reject an arbitrary tail).
            bad = data_frame_bits(0x00)
            bad = [bad[0], 0] + bad[2:]
            self._hostile_case('marker', frame_rows(bad, c), c, o)

    def test_hostile_ack_not_data(self):
        for (c, o) in SWEEP:
            self._hostile_case('ackonly', frame_rows(ack_frame_bits(), c), c, o)

    def test_loopback(self):
        for (c, o) in LOOPBACK_SWEEP:
            exe = build('link_serial_pair', c, o)
            out = os.path.join(self.wd, f'lb_c{c}o{o}.json')
            trace = out + ".trace"
            abytes = [1, 2, 3, 165, 255, 0]
            bbytes = [16, 32, 48, 7]
            r = subprocess.run(
                [exe, '--mode', 'loopback',
                 '--abytes', ','.join(map(str, abytes)),
                 '--bbytes', ','.join(map(str, bbytes)),
                 '--out', out, '--trace', trace, '--max-cycles', '40000'],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            import json
            with open(out) as f:
                res = json.load(f)
            with open(trace) as f:
                wire_rows = [list(map(int, line.split())) for line in f
                             if not line.startswith('#')]
            for col, payload, ack_count in ((13, abytes, len(bbytes)),
                                             (14, bbytes, len(abytes))):
                frames = decode_ser_frames([[0, 0, row[col]] for row in wire_rows], c)
                self.assertEqual([v for t, v in frames if t == 'data'], payload)
                self.assertEqual(sum(t == 'ack' for t, _ in frames), ack_count)
            self.assertEqual(res['b_rx'], abytes,
                             f'loopback c={c} o={o}: A->B payload')
            self.assertEqual(res['a_rx'], bbytes,
                             f'loopback c={c} o={o}: B->A payload')
            self.assertEqual(res['a_acks'], len(abytes),
                             f'loopback c={c} o={o}: A acks')
            self.assertEqual(res['b_acks'], len(bbytes),
                             f'loopback c={c} o={o}: B acks')


if __name__ == '__main__':
    unittest.main()
