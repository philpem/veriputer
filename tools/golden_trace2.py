#!/usr/bin/env python3
"""golden_trace2.py - two-core golden co-simulation (Phase 4b gate).

Link-boots two golden Machines before they exchange data over a parallel link
and emits one JSONL trace per core in the exact format the two-core RTL
harness (tb/tb_soc2.cpp) produces.

Wiring: exactly the soc2.v smoke topology - core0's Link1 TX is wired to
core1's Link2 RX and vice versa, via LinkEngine.connect(peer, [1], [2]).

Co-stepping scheme (the deterministic contract):
    Round-robin: each round steps machine 0, then machine 1, skipping any
    machine already halted. A round with no machine stepped, or both halted,
    ends the run (budget caps it otherwise). One machine step == one
    committed instruction or one scheduler-idle iteration, so a machine's
    record sequence is independent of the interleaving: idle iterations emit
    no trace records. Stepping core0 first is fixed, not wall-clock.

  golden_trace2.py --bin0 c0.bin --bin1 c1.bin
                   [--entry0 0x80000070 --entry1 0x80000070]
                   [--wptr0 0x80001000 --wptr1 0x80001000]
                   [--rounds 4000]
                   --out0 c0.jsonl --out1 c1.jsonl
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from device_ids import parse_device_id, DEVICE_ID_T425_A
from soc2_boot import canonical_machine  # noqa: E402

CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')


def run_pair(m0, m1, rounds):
    """Round-robin co-step; returns the number of rounds used."""
    for r in range(rounds):
        if not m0.halted:
            m0.step()
        if not m1.halted:
            m1.step()
        if m0.halted and m1.halted:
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
    ap.add_argument('--bin1', required=True)
    ap.add_argument('--entry0', default='0x80000070')
    ap.add_argument('--entry1', default='0x80000070')
    ap.add_argument('--wptr0', default='0x80001000')
    ap.add_argument('--wptr1', default='0x80001000')
    ap.add_argument('--rounds', type=int, default=4000)
    ap.add_argument('--out0', required=True)
    ap.add_argument('--out1', required=True)
    ap.add_argument("--t800", action="store_true", help="enable additional integer instructions")
    ap.add_argument("--t805-fpu", action="store_true",
                    help="enable T805 floating-point instructions, state and CPU overlap; requires --t800")
    args = ap.parse_args()
    if args.t805_fpu and not args.t800:
        ap.error("--t805-fpu requires --t800")

    e0, w0 = int(args.entry0, 0), int(args.wptr0, 0)
    e1, w1 = int(args.entry1, 0), int(args.wptr1, 0)
    with open(args.bin0, 'rb') as file:
        payload0 = file.read()
    with open(args.bin1, 'rb') as file:
        payload1 = file.read()
    try:
        m0, _, _ = canonical_machine(payload0, e0, w0, device_id=args.device_id,
                                     t800=args.t800, fpu=args.t805_fpu)
        m1, _, _ = canonical_machine(payload1, e1, w1, device_id=args.device_id,
                                     t800=args.t800, fpu=args.t805_fpu)
    except ValueError as error:
        ap.error(str(error))
    # Bootstrap uses the independent external Link0 endpoints. The only
    # inter-core route remains the original direct Link1/Link2 connection.
    m0.engine.connect(m1.engine, [1], [2])

    used = run_pair(m0, m1, args.rounds)
    write_trace(m0, args.out0)
    write_trace(m1, args.out1)
    print(f"golden2: core0 {len(m0.trace)} recs (halted={m0.halted}), "
          f"core1 {len(m1.trace)} recs (halted={m1.halted}), rounds={used}")


if __name__ == '__main__':
    main()
