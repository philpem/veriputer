#!/usr/bin/env python3
"""Assemble, ROM-boot and optionally trace-check an integer CPU test program."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from cpu_boot import ROM_BASE, build_rom_program
from golden import Machine
from scripts import verilator_cache
from scripts.run_sim import CACHE_MISS_PREFIX, build, diff_traces, project


def golden_trace(program, steps):
    """Execute the same image from reset, retaining the complete startup."""
    cpu = Machine(bootfromrom=True)
    cpu.mem.load(ROM_BASE, program.image)
    # core_regs is zero-initialised at elaboration, independently of CPU
    # reset. Match that power-on state, rather than Machine's convenience
    # constructor default of empty timer queues. Startup must write them.
    cpu.mem.w32(0x80000024, 0)
    cpu.mem.w32(0x80000028, 0)
    cpu.reset()
    for _ in range(128):
        if cpu.Iptr == program.entry_pc:
            break
        cpu.step()
    else:
        raise RuntimeError('golden ROM startup did not reach the program')
    cpu.run(steps)
    return project(cpu.trace)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--workspace', type=lambda value: int(value, 0), default=0x80001000)
    parser.add_argument('--steps', type=int, default=100)
    parser.add_argument('--max-cycles', type=int, default=100000)
    parser.add_argument('--read-latency', type=int, default=2)
    parser.add_argument('--golden', action='store_true')
    args = parser.parse_args(argv)
    if min(args.steps, args.max_cycles, args.read_latency) < 1:
        parser.error('steps, max-cycles and read-latency must be positive')
    program = build_rom_program(args.source.read_text(), args.workspace)
    directory = args.workdir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    image = directory / 'rom.bin'
    image.write_bytes(program.image)
    if args.read_latency == 2:
        executable = build('rom_boot')
    else:
        executable = build('rom_boot', genvars=[f'-GREAD_LATENCY={args.read_latency}'],
                           tag=f'_latency{args.read_latency}')
    trace = directory / 'rtl.jsonl'
    process = subprocess.run([
        str(executable), '--rom', str(image), '--trace-out', str(trace),
        '--mem-out', str(directory / 'mem.json'),
        '--test-entry', hex(program.entry_pc), '--steps', str(args.steps),
        '--max-cycles', str(args.max_cycles)], cwd=directory)
    if process.returncode:
        return process.returncode
    if args.golden:
        expected = golden_trace(program, args.steps)
        actual = [json.loads(line) for line in trace.read_text().splitlines()]
        (directory / 'golden.jsonl').write_text(
            ''.join(json.dumps(record) + '\n' for record in expected))
        differences = diff_traces(project(actual), expected)
        if differences:
            print('\n'.join(differences[:10]), file=sys.stderr)
            return 1
    print('PASS: ROM boot' + (' and full startup/program trace' if args.golden else ''))
    return 0


def cli(argv=None):
    """Carry typed build-cache misses across the subprocess boundary."""
    try:
        return main(argv)
    except verilator_cache.CacheMiss as missing:
        print(CACHE_MISS_PREFIX + json.dumps({'key': missing.key, 'root': missing.root}),
              file=sys.stderr, flush=True)
        return 75


if __name__ == '__main__':
    sys.exit(cli())
