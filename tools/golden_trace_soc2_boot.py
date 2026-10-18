#!/usr/bin/env python3
"""golden_trace_soc2_boot.py - two-core golden co-simulation of a cross-core
link bootstrap (soc2_boot gate).

core0 boots through its external Link0 endpoint, then runs a sender program that hard-outs the bootstrap byte stream
[N, code0..codeN-1] on its Link1. A custom sink stands in for the wire: it
consumes each byte, acks it (the per-byte handshake the RTL parallel link lane
uses), and once 1+N bytes have arrived feeds them to a BootReceiver on core1
(link 2 - the soc2.v cross-wire core0.Link1 <-> core1.Link2) and starts core1
at MemStart.

Emits one JSONL commit trace per core in the same format tb_soc2.cpp writes.
The received stream is compared against --bin1 (the intended core1 image), so
a PASS proves the byte stream really crossed the link, not that two unrelated
programs both ran.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from device_ids import parse_device_id, DEVICE_ID_T425_A
from golden import Machine          # noqa: E402
from boot import BootReceiver      # noqa: E402
from soc2_boot import canonical_machine

CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')


class BootSink:
    """Golden-side wire end for core0's Link1 TX (the peer of the out channel).

    The TX HardChan calls rx_byte() with each byte and then clears its own
    ready flag (waiting for the per-byte acknowledgement). The ack is therefore
    delivered on the *next* engine pump via engine.host.pump(), exactly
    mirroring the RTL lane where the receiving end acks the byte it consumed.
    """

    def __init__(self, tx, core1, mem_start, link, expected):
        self.tx = tx
        self.core1 = core1
        self.mem_start = mem_start
        self.link = link
        self.expected = bytes(expected)
        self.stream = bytearray()
        self.pending_ack = False
        self.receiver = BootReceiver(core1, mem_start=mem_start)
        self.done = False
        self.mismatch = None

    def rx_byte(self, b):
        self.stream.append(b & 0xFF)
        self.pending_ack = True
        if not self.done:
            n = self.stream[0]
            if len(self.stream) == 1 + n:
                payload = bytes(self.stream[1:])
                self.receiver.control(self.link, n, payload)
                self.receiver.apply()
                self.done = True
                if bytes(self.stream) != self.expected:
                    self.mismatch = (bytes(self.stream), self.expected)

    def pump(self):
        if not self.pending_ack:
            return False
        self.tx.got_ack()
        self.pending_ack = False
        return True


def run_pair(m0, m1, sink, rounds):
    """Round-robin co-step. core1 is held until the sink has booted it (the
    golden analogue of the RTL boot_hold), then both run. Stepping core0 first
    is fixed, not wall-clock; each machine's record sequence is independent of
    the interleaving (idle iterations emit no records)."""
    for r in range(rounds):
        if not m0.halted:
            m0.step()
        if sink.done and not m1.halted:
            m1.step()
        if m0.halted and sink.done and m1.halted:
            return r + 1
    return rounds


def write_trace(m, path):
    with open(path, 'w') as f:
        for rec in m.trace:
            out = {}
            for k in CANON:
                v = rec[k]
                out[k] = [list(w) for w in v] if k == 'writes' else v
            f.write(json.dumps(out) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device-id", type=parse_device_id, default=DEVICE_ID_T425_A,
                    help="LDDEVID identity name or unsigned 32-bit value")
    ap.add_argument('--bin0', required=True)
    ap.add_argument('--bin1', required=True,
                    help='intended core1 image (the expected bootstrap payload)')
    ap.add_argument('--entry0', default='0x80000070')
    ap.add_argument('--wptr0', default='0x80001000')
    ap.add_argument('--mem-start', default='0x80000070')
    ap.add_argument('--link', type=int, default=2)
    ap.add_argument('--rounds', type=int, default=4000)
    ap.add_argument('--out0', required=True)
    ap.add_argument('--out1', required=True)
    ap.add_argument('--stream-out', default=None)
    ap.add_argument("--t800", action="store_true", help="enable additional integer instructions")
    ap.add_argument("--t805-fpu", action="store_true",
                    help="enable T805 floating-point instructions, state and CPU overlap; requires --t800")
    args = ap.parse_args()
    if args.t805_fpu and not args.t800:
        ap.error("--t805-fpu requires --t800")

    e0, w0 = int(args.entry0, 0), int(args.wptr0, 0)
    mem_start = int(args.mem_start, 0)

    if mem_start != 0x80000070 or args.link != 2:
        ap.error('soc2 downstream boot uses MemStart and the fixed Link2 receiver')
    with open(args.bin0, 'rb') as file:
        payload0 = file.read()
    try:
        m0, _, _ = canonical_machine(payload0, e0, w0, device_id=args.device_id,
                                     t800=args.t800, fpu=args.t805_fpu)
    except ValueError as error:
        ap.error(str(error))
    m1 = Machine(device_id=args.device_id, include_t800_ops=args.t800,
                 include_t805_fpu=args.t805_fpu, iptr=0, wptr=0,
                 ram_range=(0x80000000, 0x80001000))
    # Match untouched cold RAM. The raw count-loaded program is responsible
    # for every location it needs; no host timer-head initialisation occurs.
    m1.mem.w32(0x80000024, 0)
    m1.mem.w32(0x80000028, 0)
    with open(args.bin1, 'rb') as file:
        code = file.read()
    if not 2 <= len(code) <= 255:
        ap.error('downstream raw primary must contain 2..255 bytes')
    expected = bytes([len(code)]) + code

    sink = BootSink(m0.engine.chans[1], m1, mem_start, args.link, expected)
    m0.engine.chans[1].peer = sink     # core0 Link1 TX -> sink
    m0.engine.host = sink              # per-byte ack on the next pump

    used = run_pair(m0, m1, sink, args.rounds)
    write_trace(m0, args.out0)
    write_trace(m1, args.out1)

    if args.stream_out:
        with open(args.stream_out, 'w') as f:
            json.dump({'stream': list(sink.stream),
                       'expected': list(expected),
                       'done': sink.done}, f)

    if not sink.done:
        print(f"golden2boot FAIL: only {len(sink.stream)} of {len(expected)} "
              f"bootstrap bytes arrived", file=sys.stderr)
        sys.exit(1)
    if sink.mismatch is not None:
        got, exp = sink.mismatch
        print(f"golden2boot FAIL: received stream != intended image\n"
              f"  got: {got.hex()}\n  exp: {exp.hex()}", file=sys.stderr)
        sys.exit(1)

    print(f"golden2boot: core0 {len(m0.trace)} recs (halted={m0.halted}), "
          f"core1 {len(m1.trace)} recs (halted={m1.halted}), rounds={used}, "
          f"boot {len(sink.stream)} bytes")


if __name__ == '__main__':
    main()
