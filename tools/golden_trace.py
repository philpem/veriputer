#!/usr/bin/env python3
"""golden_trace.py - run the golden model over a binary image, emit the trace
in the exact JSONL format the RTL harness produces (canonical keys only).

  golden_trace.py --bin prog.bin --steps 80 [--entry 0x80000000]
                  [--wptr 0x80001000] --out golden.jsonl
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from device_ids import parse_device_id, DEVICE_ID_T425_A
from golden import Machine  # noqa: E402

CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device-id", type=parse_device_id, default=DEVICE_ID_T425_A,
                    help="LDDEVID identity name or unsigned 32-bit value")
    ap.add_argument('--bin', required=True)
    ap.add_argument('--steps', type=int, required=True)
    ap.add_argument('--entry', default='0x80000000')
    ap.add_argument('--wptr', default='0x80001000')
    ap.add_argument('--loopback', action='store_true',
                    help='wire the link engine out lanes back to its in lanes')
    ap.add_argument('--t800', action='store_true',
                    help='enable the ACWG additional (T800) instructions '
                         '(INCLUDE_T800_OPS)')
    ap.add_argument('--t805-fpu', action='store_true',
                    help='enable partial T805 FPU bring-up (requires --t800)')
    ap.add_argument('--analyse', action='store_true',
                    help='hold the Analyse input high (Phase 7)')
    ap.add_argument('--errorin', action='store_true',
                    help='hold the ErrorIn input high (Phase 7)')
    ap.add_argument('--eventreq', action='store_true',
                    help='hold the EventReq input high (Phase 7c)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--fp-trace-out', help='separate version 1 FP state JSONL')
    args = ap.parse_args()
    if args.t805_fpu and not args.t800:
        ap.error('--t805-fpu requires --t800')

    m = Machine(device_id=args.device_id, iptr=int(args.entry, 0), wptr=int(args.wptr, 0),
                ram_range=(0x80000000, 0x80001000),
                include_t800_ops=args.t800,
                include_t805_fpu=args.t805_fpu,
                analyse=args.analyse, error_in=args.errorin,
                event_req=args.eventreq)
    if args.loopback:
        m.engine.loopback()
    with open(args.bin, 'rb') as f:
        m.mem.load(int(args.entry, 0), f.read())
    m.run(args.steps)

    with open(args.out, 'w') as f:
        for rec in m.trace:
            out = {}
            for k in CANON:
                v = rec[k]
                out[k] = [list(w) for w in v] if k == 'writes' else v
            f.write(json.dumps(out) + '\n')
    if args.fp_trace_out:
        with open(args.fp_trace_out, 'w') as f:
            for rec in m.fp_trace:
                f.write(json.dumps(rec) + '\n')
    print(f"golden: {len(m.trace)} records -> {args.out}")


if __name__ == '__main__':
    main()
