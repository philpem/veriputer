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
from golden import Machine          # noqa: E402
from boot import boot_program       # noqa: E402

CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', required=True)
    ap.add_argument('--steps', type=int, required=True)
    ap.add_argument('--entry', default='0x80000070')
    ap.add_argument('--link', type=int, default=0)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    m = Machine(iptr=0, wptr=0, ram_range=(0x80000000, 0x80001000))
    with open(args.bin, 'rb') as f:
        program = f.read()
    boot_program(m, program, link=args.link, mem_start=int(args.entry, 0))
    m.run(args.steps)

    with open(args.out, 'w') as f:
        for rec in m.trace:
            out = {}
            for k in CANON:
                v = rec[k]
                out[k] = [list(w) for w in v] if k == 'writes' else v
            f.write(json.dumps(out) + '\n')
    print(f"golden: booted {len(program)} bytes, {len(m.trace)} records -> {args.out}")


if __name__ == '__main__':
    main()
