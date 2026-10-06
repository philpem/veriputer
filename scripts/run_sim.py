#!/usr/bin/env python3
"""run_sim.py - build a Verilator model, run it, diff its trace against golden.

Usage:
  run_sim.py --top tb_stub --expect tests/expected_stub.jsonl
             [--mem-expect tests/expected_stub_mem.json] [--max-cycles N]

Builds obj_dir/<top>_sim via `verilator --cc --exe --build` (incremental),
runs it, and compares the JSONL instruction trace (and optional final memory
image) against the expectation files. Exit 0 on match.
"""

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build(top, extra_rtl=()):
    obj = os.path.join(ROOT, 'obj_dir')
    exe = os.path.join(obj, f'{top}_sim')
    rtl = [os.path.join(ROOT, 'rtl', f) for f in
           (['tb_stub.v'] if top == 'tb_stub' else extra_rtl)]
    cmd = ['verilator', '--cc', '--exe', '--build', '-j', '0', '-Wno-fatal',
           '--top-module', top, '-o', f'{top}_sim', '--Mdir', obj,
           *rtl, os.path.join(ROOT, 'tb', 'tb_main.cpp'),
           '-CFLAGS', '-O2 -std=c++17']
    if os.environ.get('SIM_WAVES'):
        cmd += ['--trace-fst', '-CFLAGS', '-DTRACE_FST']
    print('$', ' '.join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)
    return exe


def run(exe, workdir, max_cycles):
    trace = os.path.join(workdir, 'rtl.jsonl')
    memout = os.path.join(workdir, 'mem.json')
    fst = os.path.join(workdir, 'waves.fst') if os.environ.get('SIM_WAVES') else None
    cmd = [exe, '--trace-out', trace, '--mem-out', memout,
           '--max-cycles', str(max_cycles)]
    if fst:
        cmd += ['--fst', fst]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir)
    if r.returncode == 3:
        print('SIM TIMEOUT (DUT did not signal done)', file=sys.stderr)
        sys.exit(3)
    if r.returncode != 0:
        print(r.stdout + r.stderr, file=sys.stderr)
        sys.exit(r.returncode)
    with open(trace) as f:
        records = [json.loads(line) for line in f if line.strip()]
    with open(memout) as f:
        mem = json.load(f)
    return records, mem


def diff_traces(got, exp):
    problems = []
    if len(got) != len(exp):
        problems.append(f'record count: got {len(got)}, expected {len(exp)}')
    for i, (g, e) in enumerate(zip(got, exp)):
        for k in e:
            if g.get(k) != e[k]:
                problems.append(f'record {i} field {k}: got {g.get(k)!r}, expected {e[k]!r}')
    return problems


def diff_mem(got, exp):
    problems = []
    for k, v in exp.items():
        if got.get(k) != v:
            problems.append(f'mem[{k}]: got {got.get(k)}, expected {v}')
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--top', default='tb_stub')
    ap.add_argument('--expect', required=True)
    ap.add_argument('--mem-expect')
    ap.add_argument('--max-cycles', type=int, default=10000)
    ap.add_argument('--workdir', default=None)
    args = ap.parse_args()

    wd = args.workdir or os.path.join(ROOT, 'sim', 'build')
    os.makedirs(wd, exist_ok=True)
    exe = build(args.top)
    records, mem = run(exe, wd, args.max_cycles)

    with open(args.expect) as f:
        expected = [json.loads(line) for line in f if line.strip()]
    problems = diff_traces(records, expected)

    if args.mem_expect:
        data = args.mem_expect
        if data.lstrip().startswith('{'):        # inline JSON (tests)
            problems += diff_mem(mem, json.loads(data))
        else:
            with open(data) as f:
                problems += diff_mem(mem, json.load(f))

    if problems:
        print('TRACE DIFF FAIL:')
        for p in problems[:20]:
            print('  ' + p)
        sys.exit(1)
    print(f'PASS: {len(records)} trace records'
          + (f' + mem image ({len(mem)} words)' if args.mem_expect else ''))


if __name__ == '__main__':
    main()
