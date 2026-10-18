#!/usr/bin/env python3
"""golden_boot_trace.py - boot a program over a link into the golden model
and emit the CPU trace in the RTL harness JSONL format.

  golden_boot_trace.py --bin prog.bin --steps 40 [--entry 0x80000070]
                       [--link 0] --out golden.jsonl

The engine boot receiver loads the image (count-load, t425.pdf 3.5), then
the machine runs from MemStart as a low priority process. Boot DMA writes
are engine-side and never appear in the commit trace.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from device_ids import parse_device_id, DEVICE_ID_T425_A
from golden import Machine          # noqa: E402
from boot import boot_program, boot_btl   # noqa: E402

CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device-id", type=parse_device_id, default=DEVICE_ID_T425_A,
                    help="LDDEVID identity name or unsigned 32-bit value")
    ap.add_argument('--bin', required=False)
    ap.add_argument('--btl', required=False,
                    help='raw .btl: engine count-load + primary-bootstrap stream')
    ap.add_argument('--steps', type=int, required=True)
    ap.add_argument('--entry', default='0x80000070')
    ap.add_argument('--link', type=int, default=0)
    ap.add_argument('--out', required=True)
    ap.add_argument("--t800", action="store_true", help="enable additional integer instructions")
    ap.add_argument("--t805-fpu", action="store_true",
                    help="enable T805 floating-point instructions, state and CPU overlap; requires --t800")
    args = ap.parse_args()
    if args.t805_fpu and not args.t800:
        ap.error("--t805-fpu requires --t800")

    if not args.bin and not args.btl:
        ap.error('one of --bin or --btl is required')

    m = Machine(device_id=args.device_id, include_t800_ops=args.t800,
                 include_t805_fpu=args.t805_fpu, iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))
    # Match core_regs' cold elaboration state. Reset preserves these words;
    # bootstrap transport must not manufacture empty timer queues.
    m.mem.w32(0x80000024, 0)
    m.mem.w32(0x80000028, 0)
    if args.btl:
        with open(args.btl, 'rb') as f:
            btl = f.read()
        boot_btl(m, btl, link=args.link, mem_start=int(args.entry, 0))
        desc = f'{len(btl)}-byte .btl'
    else:
        with open(args.bin, 'rb') as f:
            program = f.read()
        boot_program(m, program, link=args.link, mem_start=int(args.entry, 0))
        desc = f'{len(program)}-byte image'
    m.run(args.steps)

    with open(args.out, 'w') as f:
        for rec in m.trace:
            out = {}
            for k in CANON:
                v = rec[k]
                out[k] = [list(w) for w in v] if k == 'writes' else v
            f.write(json.dumps(out) + '\n')
    print(f"golden: booted {desc}, {len(m.trace)} records -> {args.out}")


if __name__ == '__main__':
    main()
