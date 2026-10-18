#!/usr/bin/env python3
"""Assemble, link-boot and optionally trace-check an integer CPU test program."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from cpu_boot import build_link_program
from boot import boot_btl
from golden import Machine
from device_ids import DEVICE_ID_T425_A
from scripts import verilator_cache
from scripts.run_sim import CACHE_MISS_PREFIX, build, diff_traces, project


def boot_machine(program, link=0, *, device_id=DEVICE_ID_T425_A,
                 include_t800_ops=False, include_t805_fpu=False,
                 analyse_from_reset=False, bootstrap_polling=False, machine=None):
    """Execute genuine link startup and return its Machine and global boundary.

    An existing Machine must be waiting after a real START handoff. Its A/B
    context and RAM survive the warm count-load. Startup never initialises the
    retained architectural FP stack; the payload must do that explicitly.
    """
    warm = machine is not None
    cpu = machine if warm else Machine(
        ram_range=(0x80000000, 0x80001000), device_id=device_id,
        include_t800_ops=include_t800_ops, include_t805_fpu=include_t805_fpu,
        analyse=analyse_from_reset, bootstrap_polling=bootstrap_polling)
    if warm and not cpu.bootstrap_waiting:
        raise ValueError('warm bootstrap requires an actual START handoff')
    if not warm:
        cpu.mem.w32(0x80000024, 0)
        cpu.mem.w32(0x80000028, 0)
    inherited = cpu.A, cpu.B
    host = boot_btl(cpu, program.stream, link=link)
    if warm:
        cpu.A, cpu.B = inherited
        cpu.bootstrap_waiting = False
    loader_seen = False
    for _ in range(100000):
        loader_seen |= cpu.Iptr == program.loader_pc
        if loader_seen and cpu.Iptr == program.entry_pc:
            break
        cpu.step()
        if cpu.halted:
            raise RuntimeError('golden link startup halted before the program')
    else:
        raise RuntimeError('golden link startup did not reach the program')
    if host.remaining():
        raise RuntimeError('golden link startup left stream bytes unread')
    return cpu, len(cpu.trace)


def golden_machine(program, steps, link=0, *, device_id=DEVICE_ID_T425_A,
                 include_t800_ops=False, analyse=False, error_in=False, event_req=False,
                 analyse_from_reset=False, boot_runs=1, include_t805_fpu=False):
    """Run full startup with the instruction-level model's atomic byte pump.

    Host byte delays and idle hardware timer ticks are not modelled. Exact
    comparisons of time-sensitive payloads need a timer-aware oracle.
    """
    if boot_runs not in (1, 2) or (boot_runs == 2 and (analyse or error_in or event_req)):
        raise ValueError('boot_runs must be 1 or 2; repeated boot requires inactive service pins')
    cpu, _ = boot_machine(program, link, device_id=device_id,
                          include_t800_ops=include_t800_ops, include_t805_fpu=include_t805_fpu,
                          analyse_from_reset=analyse_from_reset, bootstrap_polling=boot_runs == 2)
    # External controls become active after real bootstrap, before body decode.
    # The latched Analyse-reset report remains untouched by a live pin change.
    cpu.analyse = bool(analyse)
    cpu.error_in = bool(error_in)
    cpu.event_req = bool(event_req)
    if boot_runs == 1:
        cpu.run(steps)
    else:
        runs = 1
        for _ in range(steps):
            if cpu.halted:
                break
            cpu.step()
            if cpu.bootstrap_waiting:
                if runs >= boot_runs:
                    raise RuntimeError('unexpected additional START bootstrap')
                boot_machine(program, link, machine=cpu)
                runs += 1
        if runs != boot_runs or not cpu.halted:
            raise RuntimeError('repeated boot must complete both loads and halt')
    return cpu


def golden_trace(program, steps, link=0, **kwargs):
    """Return full CPU startup/body records from the atomic transport model."""
    return project(golden_machine(program, steps, link, **kwargs).trace)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--workspace', type=lambda value: int(value, 0), default=0x80001000)
    parser.add_argument('--steps', type=int, default=100)
    parser.add_argument('--max-cycles', type=int, default=100000)
    parser.add_argument('--link', type=int, choices=range(4), default=0)
    parser.add_argument('--byte-delay', type=int, default=0)
    parser.add_argument('--golden', action='store_true')
    args = parser.parse_args(argv)
    if min(args.steps, args.max_cycles) < 1 or args.byte_delay < 0:
        parser.error('steps and max-cycles must be positive; byte-delay must be nonnegative')
    program = build_link_program(args.source.read_text(), args.workspace)
    directory = args.workdir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    image = directory / 'boot.btl'
    image.write_bytes(program.stream)
    executable = build('cpu_link_boot')
    trace = directory / 'rtl.jsonl'
    process = subprocess.run([
        str(executable), '--link-stream', str(image), '--link', str(args.link),
        '--byte-delay', str(args.byte_delay),
        '--entry-visits', str(program.entry_visits), '--trace-out', str(trace),
        '--mem-out', str(directory / 'mem.json'),
        '--test-entry', hex(program.entry_pc), '--steps', str(args.steps),
        '--max-cycles', str(args.max_cycles)], cwd=directory)
    if process.returncode:
        return process.returncode
    if args.golden:
        expected = golden_trace(program, args.steps, args.link)
        actual = [json.loads(line) for line in trace.read_text().splitlines()]
        (directory / 'golden.jsonl').write_text(
            ''.join(json.dumps(record) + '\n' for record in expected))
        differences = diff_traces(project(actual), expected)
        if differences:
            print('\n'.join(differences[:10]), file=sys.stderr)
            return 1
    print('PASS: parallel link boot' + (' and full startup/program trace' if args.golden else ''))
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
