#!/usr/bin/env python3
"""run_sim.py - build a Verilator model, run it, diff its trace against an
expectation file (stub mode) or a golden-model run (t425 mode).

Stub mode (Phase 1 gate):
  run_sim.py --top tb_stub --expect tests/expected_stub.jsonl
             [--mem-expect tests/expected_stub_mem.json]

t425 mode (Phase 2a gate; golden model is the oracle):
  run_sim.py --top t425_top --prog prog.bin --steps 80 --golden
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import sources_for
from scripts import verilator_cache
from tools.device_ids import parse_device_id, DEVICE_ID_T425_A

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')
CACHE_MISS_PREFIX = 'T425_CACHE_MISS_V1 '

# ispy_net topology name -> (TOPOLOGY code, NODES), matching rtl/simulation/ispy_net.v.
TOPO_NET = {
    'single': (0, 1),
    'line':   (1, 2),
    'ring':   (2, 2),
    'ring3':  (3, 3),
    'all':    (4, 2),
}


DIV_ALGORITHMS = {'serial': 0, 'two-bit': 1, 'four-bit': 2}


def publish_executable(executable, destination):
    """Keep named harness paths while atomically selecting a validated build.

    Only the immutable executable is shared. Legacy callers still own their
    named model path and must serialise builds that select that same path.
    Runtime images, sockets and traces stay in the caller's run directory.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.executable-', dir=destination.parent) as directory:
        link = Path(directory) / 'sim'
        # Relative links survive the different mount paths used by Docker and
        # host tools sharing this workspace.
        link.symlink_to(os.path.relpath(Path(executable).resolve(), destination.parent.resolve()))
        os.replace(link, destination)


def build(top, genvars=None, tag='', shift_algorithm='serial', crc_algorithm='serial',
          accurate_instruction_timing=0, mul_algorithm='serial', div_algorithm='serial', norm_algorithm='serial', bitcnt_algorithm='serial', move2d_algorithm='t425', device_id=DEVICE_ID_T425_A, include_t805_fpu=False):
    device_id = parse_device_id(device_id)
    genvars = list(genvars or [])
    # The named FPU selector owns both the elaboration value and cache tag.
    # Accepting a second value in raw genvars could compile a different model
    # into that cache, so require callers to use the named argument.
    if any(value.startswith('-GINCLUDE_T805_FPU=') for value in genvars):
        raise ValueError('use include_t805_fpu instead of raw INCLUDE_T805_FPU genvars')
    integer_gates = [value for value in genvars if value.startswith('-GINCLUDE_T800_OPS=')]
    include_t800_ops = bool(integer_gates and integer_gates[-1] == '-GINCLUDE_T800_OPS=1')
    if include_t805_fpu and not include_t800_ops:
        raise ValueError("INCLUDE_T805_FPU requires INCLUDE_T800_OPS=1")
    if move2d_algorithm not in ('t425', 'fast'):
        raise ValueError(f'unknown MOVE2D algorithm {move2d_algorithm!r}')
    if bitcnt_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown bit count algorithm {bitcnt_algorithm!r}')
    if norm_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown normalization algorithm {norm_algorithm!r}')
    if shift_algorithm not in ('serial', 'barrel'):
        raise ValueError(f'unknown shift algorithm {shift_algorithm!r}')
    if crc_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown CRC algorithm {crc_algorithm!r}')
    if div_algorithm not in ('serial', 'two-bit', 'four-bit'):
        raise ValueError(f'unknown divide algorithm {div_algorithm!r}')
    if mul_algorithm not in ('serial', 'booth', 'dsp'):
        raise ValueError(f'unknown multiply algorithm {mul_algorithm!r}')
    if accurate_instruction_timing not in (0, 1):
        raise ValueError('accurate instruction timing must be 0 or 1')
    algorithm_tops = ('t425_top', 'ispy', 'ispy2', 'ispy_net', 'boot',
                      'timer', 'soc2', 'soc2_boot', 'boot_serial', 'rom_boot', 'cpu_link_boot')
    if top in algorithm_tops:
        genvars = list(genvars or []) + [f'-GDEVICE_ID={device_id}',
            f'-GINCLUDE_T805_FPU={int(include_t805_fpu)}',
            f'-GMOVE2D_ALGORITHM={int(move2d_algorithm == "fast")}',
            f'-GBITCNT_ALGORITHM={int(bitcnt_algorithm == "parallel")}',
            f'-GNORM_ALGORITHM={int(norm_algorithm == "parallel")}',
            f'-GSHIFT_ALGORITHM={int(shift_algorithm == "barrel")}',
            f'-GCRC_ALGORITHM={int(crc_algorithm == "parallel")}',
            f'-GMUL_ALGORITHM={dict(serial=0, booth=1, dsp=2)[mul_algorithm]}',
            f'-GDIV_ALGORITHM={DIV_ALGORITHMS[div_algorithm]}',
            f'-GACCURATE_INSTRUCTION_TIMING={accurate_instruction_timing}']
    elif (include_t805_fpu or shift_algorithm != 'serial' or crc_algorithm != 'serial' or
          mul_algorithm != 'serial' or div_algorithm != 'serial' or norm_algorithm != 'serial' or bitcnt_algorithm != 'serial' or
          move2d_algorithm != 't425' or accurate_instruction_timing != 0 or device_id != DEVICE_ID_T425_A):
        raise SystemExit(f'processor algorithm/timing selectors are unavailable for {top}')
    if include_t800_ops:
        tag += '_t800'
    if include_t805_fpu:
        tag += '_t805_fpu'
    if shift_algorithm == 'barrel':
        tag += '_barrel'
    if crc_algorithm == 'parallel':
        tag += '_crc_parallel'
    if mul_algorithm != 'serial':
        tag += '_' + mul_algorithm
    if div_algorithm == 'two-bit':
        tag += '_div2bit'
    elif div_algorithm == 'four-bit':
        tag += '_div_four_bit'
    if norm_algorithm == 'parallel':
        tag += '_norm_parallel'
    if bitcnt_algorithm == 'parallel':
        tag += '_bitcnt_parallel'
    if move2d_algorithm == 'fast':
        tag += '_move2d_fast'
    if accurate_instruction_timing:
        tag += '_accurate'
    if device_id != DEVICE_ID_T425_A:
        tag += f'_devid_{device_id:08x}'
    obj = os.path.join(ROOT, 'obj', f'{top}{tag}')
    exe_name = f'{top}_sim'
    cflags = '-O2 -std=c++17'
    modname = top
    if top == 'tb_stub':
        rtl = [os.path.join(ROOT, 'rtl', 'simulation', 'tb_stub.v')]
        main = os.path.join(ROOT, 'tb', 'tb_main.cpp')
    elif top == 'ispy':
        # Phase 7f: the Unix-socket host-link transport. Same RTL as t425_top
        # (the core's Link0 parallel lane), harness tb/tb_ispy.cpp. Fixed
        # object dir/executable name so the transport test can spawn it.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_ispy.cpp')
        modname = 't425_top'
        obj = os.path.join(ROOT, 'obj', 't425_top_ispy' + tag)
        exe_name = 'ispy_sim'
        # The harness drives tick_i (an N-MHz real-time tick, or the core's own
        # tmr_step_o fed back for the fast mode), so disable the top's self-tick.
        genvars = list(genvars or []) + ['-GSELF_TICK=0']
    elif top == 'ispy2':
        # Phase 7f step 2: routed two-node network. rtl/simulation/ispy2.v wraps two
        # t425_top (node0.Link0 -> host socket, node0.Link1 <-> node1.Link1);
        # harness tb/tb_ispy2.cpp is the socket host + node0 Link0 lane driver.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_ispy2.cpp')
        modname = 'ispy2'
        obj = os.path.join(ROOT, 'obj', 'ispy2' + tag)
        exe_name = 'ispy2_sim'
    elif top == 'ispy_net':
        # Parameterised 1..3-node network. rtl/simulation/ispy_net.v selects the
        # topology via -GTOPOLOGY/-GNODES; harness tb/tb_ispy_net.cpp is the
        # socket host + node0 Link0 lane driver. Each topology builds into a
        # distinct obj/ispy_net_<name> directory via the tag below.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_ispy_net.cpp')
        modname = 'ispy_net'
        nodes = 2  # ispy_net's default; explicit topology builds override it.
        for parameter in genvars or ():
            if parameter.startswith('-GNODES='):
                nodes = int(parameter.split('=', 1)[1], 0)
        if nodes not in (1, 2, 3):
            raise ValueError('ISPY network observation requires 1..3 nodes')
        cflags += f' -DISPY_NODES={nodes}'
    elif top in ('rom_boot', 'cpu_link_boot'):
        # Reusable ROM harness; scripts/run_rom.py owns image construction
        # and startup/body accounting. The CPU loader stays tied off.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_cpu_boot.cpp')
        modname = 'cpu_boot'
        if top == 'cpu_link_boot':
            genvars += ['-GBOOT_FROM_ROM=0']
    elif top == 't425_top':
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_t425.cpp')
    elif top == 'boot':
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_boot.cpp')
        modname = 't425_top'
    elif top == 'timer':
        # Phase 7 rate check: the same t425_top RTL, but SELF_TICK=0 so an
        # external tick_i (pulsed by tb/tb_timer.cpp) drives the timer clocks.
        # Prints a TIMER line for tests/test_timer_rate.py to assert on.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_timer.cpp')
        modname = 't425_top'
        obj = os.path.join(ROOT, 'obj', 't425_top_timer' + tag)
        exe_name = 'timer_sim'
        genvars = list(genvars or []) + ['-GSELF_TICK=0']
    elif top == 'soc2':
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_soc2.cpp')
    elif top == 'soc2_boot':
        # same two-core SoC RTL; the harness (tb_soc2.cpp --boot-core1) boots
        # core1 from core0's Link1 via the engine boot receiver.
        rtl = list(map(str, sources_for(top, ROOT)))
        main = os.path.join(ROOT, 'tb', 'tb_soc2.cpp')
        modname = 'soc2'
    elif top == 'boot_serial':
        rtl = list(map(str, sources_for(top, ROOT)))
        rtl.append(os.path.join(ROOT, 'tb', 'tb_boot_serial.v'))
        main = os.path.join(ROOT, 'tb', 'tb_boot_serial.cpp')
        modname = 'tb_boot_serial'
    elif top == 'mem_arb':
        rtl = [os.path.join(ROOT, 'rtl', 't425', 'memory', 'mem_arb.v'),
               os.path.join(ROOT, 'tb', 'tb_mem_arb.v')]
        main = os.path.join(ROOT, 'tb', 'tb_mem_arb.cpp')
        modname = 'tb_mem_arb'
    elif top == 'link_serial_dut':
        rtl = [os.path.join(ROOT, 'rtl', 't425', 'links', 'link_serial.v'),
               os.path.join(ROOT, 'tb', 'link_serial_dut.v')]
        main = os.path.join(ROOT, 'tb', 'tb_link_serial.cpp')
    elif top == 'link_serial_pair':
        rtl = [os.path.join(ROOT, 'rtl', 't425', 'links', 'link_serial.v'),
               os.path.join(ROOT, 'tb', 'link_serial_pair.v')]
        main = os.path.join(ROOT, 'tb', 'tb_link_serial.cpp')
        cflags += ' -DLS_TOP_PAIR'
    elif top == 'c011_mode1':
        rtl = [os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode1.v')]
        main = os.path.join(ROOT, 'tb', 'tb_c011.cpp')
        cflags += ' -DC011_MODE1'
    elif top == 'c011_mode2':
        rtl = [os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode2.v')]
        main = os.path.join(ROOT, 'tb', 'tb_c011.cpp')
        cflags += ' -DC011_MODE2'
    elif top == 'c012_parallel':
        rtl = [os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode2.v'),
               os.path.join(ROOT, 'rtl', 'adapters', 'c012_parallel.v')]
        main = os.path.join(ROOT, 'tb', 'tb_c012_parallel.cpp')
    elif top == 'c012_parallel_boot':
        rtl = list(map(str, sources_for('t425_top', ROOT)))
        rtl += [os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode2.v'),
                os.path.join(ROOT, 'rtl', 'adapters', 'c012_parallel.v'),
                os.path.join(ROOT, 'tb', 'c012_parallel_boot.v')]
        main = os.path.join(ROOT, 'tb', 'tb_c012_parallel_boot.cpp')
    elif top == 'c011_pair':
        rtl = [os.path.join(ROOT, 'rtl', 't425', 'links', 'link_serial.v'),
               os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode1.v'),
               os.path.join(ROOT, 'rtl', 'adapters', 'c011_mode2.v'),
               os.path.join(ROOT, 'rtl', 'adapters', 'c011_serial.v'),
               os.path.join(ROOT, 'tb', 'c011_pair.v')]
        main = os.path.join(ROOT, 'tb', 'tb_c011_pair.cpp')
    else:
        raise SystemExit(f'unknown top {top}')
    cmd = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
           '-I' + os.path.join(ROOT, 'rtl', 't425'),
           '--top-module', modname, '-o', exe_name, '--Mdir', obj,
           *(genvars or []), *rtl, main, '-CFLAGS', cflags]
    if top in ('ispy', 'ispy2', 'ispy_net'):
        # Observe existing reserved-register writes in simulation without adding
        # hardware ports or publishing unrelated implementation state.
        cmd += [os.path.join(ROOT, 'tb', 'ispy_observation.vlt')]
    if os.environ.get('SIM_WAVES'):
        cmd += ['--trace-fst', '-CFLAGS', '-DTRACE_FST']
    # Preserve the named path consumed by transport and command-line callers.
    # The cache owns compilation outputs; generated makefiles are not reused.
    os.makedirs(os.path.dirname(obj), exist_ok=True)
    print('$', ' '.join(cmd))
    executable = verilator_cache.build_model(cmd, root=Path(ROOT), timeout=None)
    destination = os.path.join(obj, exe_name)
    publish_executable(executable, destination)
    return destination


def run(top, exe, wd, extra):
    trace = os.path.join(wd, 'rtl.jsonl')
    memout = os.path.join(wd, 'mem.json')
    cmd = [exe, '--trace-out', trace, '--mem-out', memout, *extra]
    if os.environ.get('SIM_WAVES'):
        cmd += ['--fst', os.path.join(wd, 'waves.fst')]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=wd)
    if r.returncode == 3:
        print('SIM TIMEOUT (DUT did not finish)', file=sys.stderr)
        sys.exit(3)
    if r.returncode == 5:
        print('CORE FATAL ERROR (see stderr)', file=sys.stderr)
        sys.exit(5)
    if r.returncode != 0:
        print(r.stdout + r.stderr, file=sys.stderr)
        sys.exit(r.returncode)
    with open(trace) as f:
        records = [json.loads(line) for line in f if line.strip()]
    mem = {}
    if os.path.exists(memout):
        with open(memout) as f:
            mem = json.load(f)
    return records, mem


def run_two(exe, wd, extra):
    """Two-core run: returns (records0, mem0, records1, mem1)."""
    t0 = os.path.join(wd, 'rtl0.jsonl')
    t1 = os.path.join(wd, 'rtl1.jsonl')
    m0 = os.path.join(wd, 'mem0.json')
    m1 = os.path.join(wd, 'mem1.json')
    cmd = [exe, '--trace-out', t0, '--trace-out2', t1,
           '--mem-out', m0, '--mem-out2', m1, *extra]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=wd)
    if r.returncode == 3:
        print('SIM TIMEOUT (cores did not finish)', file=sys.stderr)
        sys.exit(3)
    if r.returncode == 5:
        print('CORE FATAL ERROR (see stderr)', file=sys.stderr)
        sys.exit(5)
    if r.returncode != 0:
        print(r.stdout + r.stderr, file=sys.stderr)
        sys.exit(r.returncode)

    def load(path):
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]
    def loadmem(path):
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
        return {}
    return load(t0), loadmem(m0), load(t1), loadmem(m1)


def project(records):
    return [{k: ([list(w) for w in r[k]] if k == 'writes' else r[k])
             for k in CANON if k in r} for r in records]


def diff_traces(got, exp):
    problems = []
    if len(got) != len(exp):
        problems.append(f'record count: got {len(got)}, expected {len(exp)}')
    for i, (g, e) in enumerate(zip(got, exp)):
        for k in e:
            if g.get(k) != e[k]:
                problems.append(f'record {i} field {k}: got {g.get(k)!r}, expected {e[k]!r}')
    return problems


def diff_fp_traces(got, exp):
    """Compare the complete version 1 state stream without field projection."""
    keys = {'version', 'commit', 'pc', 'op', 'wdesc', 'stack', 'rounding', 'error'}
    problems = []
    for label, records in (('RTL', got), ('golden', exp)):
        previous = -1
        for index, record in enumerate(records):
            valid = (isinstance(record, dict) and set(record) == keys)
            if valid:
                valid = (type(record['version']) is int and record['version'] == 1
                         and type(record['commit']) is int
                         and record['commit'] > previous
                         and all(type(record[key]) is int
                                 and 0 <= record[key] <= 0xffffffff
                                 for key in ('pc', 'op', 'wdesc'))
                         and record['rounding'] in
                         ('nearest', 'zero', 'positive', 'negative')
                         and type(record['error']) is bool
                         and isinstance(record['stack'], list)
                         and len(record['stack']) == 3)
            if valid:
                for value in record['stack']:
                    if not (isinstance(value, dict)
                            and set(value) == {'bits', 'precision'}
                            and type(value['precision']) is int
                            and value['precision'] in (32, 64)
                            and type(value['bits']) is int
                            and 0 <= value['bits'] < (1 << value['precision'])):
                        valid = False
                        break
            if not valid:
                problems.append(f'{label} FP record {index}: invalid version 1 state')
            else:
                previous = record['commit']
    if len(got) != len(exp):
        problems.append(f'FP record count: got {len(got)}, expected {len(exp)}')
    for index, (actual, expected) in enumerate(zip(got, exp)):
        if actual != expected:
            problems.append(f'FP record {index}: got {actual!r}, expected {expected!r}')
    return problems


def compare_fp_files(actual_path, expected_path):
    """Missing or malformed observations fail even if CPU traces agree."""
    try:
        with open(actual_path) as source:
            actual = [json.loads(line) for line in source if line.strip()]
        with open(expected_path) as source:
            expected = [json.loads(line) for line in source if line.strip()]
    except (OSError, ValueError) as exc:
        return [f'FP observation unavailable: {exc}']
    return diff_fp_traces(actual, expected)


def diff_mem(got, exp):
    problems = []
    for k, v in exp.items():
        if got.get(k) != v:
            problems.append(f'mem[{k}]: got {got.get(k)}, expected {v}')
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device-id', type=parse_device_id, default=DEVICE_ID_T425_A,
                    help='LDDEVID identity name or unsigned 32-bit value')
    ap.add_argument('--top', default='tb_stub')
    ap.add_argument('--expect')                       # stub mode
    ap.add_argument('--mem-expect')
    # t425 mode
    ap.add_argument('--cpu-boot', choices=('legacy', 'link'), default='legacy',
                    help='CPU image entry path; link boots through the parallel lane')
    ap.add_argument('--boot-runs', type=int, choices=(1, 2), default=1,
                    help='repeat the real link stream once after START (requires final halt)')
    ap.add_argument('--relocatable-payload', action='store_true',
                    help='acknowledge raw cold-Analyse body may be relocated after software setup')
    ap.add_argument('--prog')
    ap.add_argument('--raw-prog')
    ap.add_argument('--steps', type=int, default=80)
    # timer mode: reference-cycle count and external tick period (1 tick in N)
    ap.add_argument('--cycles', type=int, default=4000)
    ap.add_argument('--tick-period', type=int, default=20)
    ap.add_argument('--sync-tick', action='store_true',
                    help='build t425_top with SYNC_TICK=1 (timer mode)')
    ap.add_argument('--entry', default='0x80000000')
    ap.add_argument('--wptr', default='0x80001000')
    ap.add_argument('--golden', action='store_true')
    ap.add_argument('--loopback', action='store_true')
    ap.add_argument('--t800', action='store_true',
                    help='build/run with INCLUDE_T800_OPS=1 (ACWG T800 ops)')
    ap.add_argument('--t805-fpu', action='store_true',
                    help='enable T805 floating-point instructions, state and CPU overlap; requires --t800')
    ap.add_argument('--analyse', action='store_true',
                    help='hold the Analyse input high (Phase 7)')
    ap.add_argument('--errorin', action='store_true',
                    help='hold the ErrorIn input high (Phase 7)')
    ap.add_argument('--eventreq', action='store_true',
                    help='hold the EventReq input high (Phase 7c)')
    ap.add_argument('--eventreq-delay', type=int, default=None,
                    help='hold EventReq low for the first N run cycles, then '
                         'high (Phase 7c pin test); implies the eventreq path')
    ap.add_argument('--prog2')          # soc2: second core's image
    ap.add_argument('--entry2', default='0x80000070')
    ap.add_argument('--wptr2', default='0x80001000')
    ap.add_argument('--poke', action='append', default=[])   # boot: addr:word
    ap.add_argument('--peek', action='append', default=[])   # boot: addr
    ap.add_argument('--peek-out')                            # boot: reply JSON
    ap.add_argument('--link', default='0')                   # boot: link index
    ap.add_argument('--race-win', default=None)              # boot: winner link
    ap.add_argument('--race-lose', default=None)             # boot: loser link
    ap.add_argument('--race-byte', default='0x5a')           # boot: loser control
    ap.add_argument('--race-out', default=None)              # boot: race JSON
    ap.add_argument('--workdir', default=None)
    ap.add_argument('--build-only', action='store_true',
                    help='build the model, print the executable path and exit')
    ap.add_argument('--topology', default='line',
                    choices=sorted(TOPO_NET),
                    help='ispy_net network topology (ispy_net build)')
    timer_group = ap.add_mutually_exclusive_group()
    timer_group.add_argument('--ispy-timer', choices=('external', 'virtual'),
                             help='ispy_net timer source; default external elapsed-clock ticks')
    timer_group.add_argument('--ispy-external-tick', dest='ispy_timer',
                             action='store_const', const='external',
                             help='legacy alias for --ispy-timer external')
    ap.add_argument('--move2d-algorithm', choices=('t425', 'fast'), default='t425',
                    help='MOVE2D transfer algorithm; default t425')
    ap.add_argument('--bitcnt-algorithm', choices=('serial', 'parallel'), default='serial',
                        help='bit count datapath selector; default serial')
    ap.add_argument('--norm-algorithm', choices=('serial', 'parallel'), default='serial',
                    help='normalization datapath selector; default serial')
    ap.add_argument('--shift-algorithm', choices=('serial', 'barrel'), default='serial',
                    help='select counted serial or fast barrel SHL/SHR hardware')
    ap.add_argument('--crc-algorithm', choices=('serial', 'parallel'), default='serial',
                    help='select counted serial or fast parallel CRC hardware')
    ap.add_argument('--mul-algorithm', choices=('serial', 'booth', 'dsp'), default='serial',
                    help='select shift-add, radix-4 Booth, or inferred DSP multiply hardware')
    ap.add_argument('--div-algorithm', choices=('serial', 'two-bit', 'four-bit'), default='serial',
                    help='select counted one-bit, two-bit or four-bit non-restoring divide hardware')
    ap.add_argument('--accurate-instruction-timing', type=int, choices=(0, 1),
                    default=0, help='select instruction timing mode; default 0')
    args = ap.parse_args()
    if args.cpu_boot == 'link':
        allowed = {'--cpu-boot', '--top', '--prog', '--steps', '--golden',
                   '--entry', '--wptr', '--workdir', '--mem-expect', '--device-id',
                   '--t800', '--link', '--shift-algorithm', '--norm-algorithm',
                   '--bitcnt-algorithm', '--move2d-algorithm', '--crc-algorithm',
                   '--mul-algorithm', '--div-algorithm', '--accurate-instruction-timing',
                   '--analyse', '--errorin', '--eventreq', '--relocatable-payload', '--boot-runs', '--t805-fpu'}
        unsupported = sorted({token.split('=', 1)[0] for token in sys.argv[1:]
                              if token.startswith('--') and token.split('=', 1)[0] not in allowed})
        if unsupported:
            ap.error('--cpu-boot link does not support ' + ', '.join(unsupported))
        if args.top != 't425_top' or not (args.prog and args.golden):
            ap.error('--cpu-boot link requires --top t425_top, --prog and --golden')
        try:
            valid_entry = int(args.entry, 0) in (0x80000070, 0x80000080)
            valid_link = int(args.link, 0) in range(4)
            valid_workspace = int(args.wptr, 0)
        except ValueError:
            ap.error('link boot entry, workspace and link must be integers')
        if not valid_entry or not valid_link or args.steps < 1:
            ap.error('link boot needs entry 0x80000070 or 0x80000080, link 0..3 and positive steps')
        if args.boot_runs == 2 and (args.analyse or args.errorin or args.eventreq or int(args.entry, 0) != 0x80000070):
            ap.error('repeated boot requires MemStart and inactive service pins')
        if args.t805_fpu and (args.analyse or args.errorin or args.eventreq or int(args.entry, 0) != 0x80000070 or valid_workspace != 0x80001000):
            ap.error('FP link boot requires MemStart, workspace 0x80001000 and inactive service pins')
        if args.analyse and not args.relocatable_payload:
            ap.error('--cpu-boot link --analyse requires --relocatable-payload')
        if args.relocatable_payload and not args.analyse:
            ap.error('--relocatable-payload is only valid for cold Analyse link boot')
        if os.environ.get('SIM_WAVES'):
            ap.error('--cpu-boot link does not support SIM_WAVES')
    if args.boot_runs != 1 and args.cpu_boot != 'link':
        ap.error('--boot-runs requires --cpu-boot link')
    if args.relocatable_payload and args.cpu_boot != 'link':
        ap.error('--relocatable-payload requires --cpu-boot link --analyse')
    if args.t805_fpu and not args.t800:
        ap.error("--t805-fpu requires --t800")
    if args.ispy_timer is not None and args.top != 'ispy_net':
        ap.error('--ispy-timer is available for --top ispy_net')
    if args.top == 'ispy_net' and args.tick_period <= 0:
        ap.error('--tick-period requires a positive integer')

    def build_model(top, genvars=None, tag=''):
        genvars = list(genvars or [])
        if args.t800:
            genvars.append('-GINCLUDE_T800_OPS=1')
        return build(top, genvars=genvars or None, tag=tag,
                     include_t805_fpu=args.t805_fpu,
                     shift_algorithm=args.shift_algorithm,
                     norm_algorithm=args.norm_algorithm,
                     bitcnt_algorithm=args.bitcnt_algorithm,
                     move2d_algorithm=args.move2d_algorithm,
                     crc_algorithm=args.crc_algorithm,
                     mul_algorithm=args.mul_algorithm,
                     div_algorithm=args.div_algorithm,
                     accurate_instruction_timing=args.accurate_instruction_timing,
                     device_id=args.device_id)

    wd = args.workdir or os.path.join(ROOT, 'sim', 'build')
    if args.cpu_boot == 'link':
        wd = os.path.abspath(wd)
    os.makedirs(wd, exist_ok=True)

    if args.top == 'ispy_net':
        # Parameterised network: build one model per topology into its own
        # obj_dir. The test harness spawns the printed executable itself.
        code, nodes = TOPO_NET[args.topology]
        genvars = [f'-GTOPOLOGY={code}', f'-GNODES={nodes}']
        timer_policy = args.ispy_timer or 'external'
        genvars.append(f'-GSELF_TICK={int(timer_policy == "virtual")}')
        timer_tag = '_external_tick' if timer_policy == 'external' else '_virtual_tick'
        exe = build_model('ispy_net', genvars=genvars,
                          tag='_' + args.topology + timer_tag)
        print(exe)
        return

    if args.build_only:
        exe = build_model(args.top)
        print(exe)
        return

    if args.top == 'timer':
        # Build (once) and run the rate-check harness; it prints a TIMER line
        # that tests/test_timer_rate.py asserts on.
        if not args.prog:
            raise SystemExit('timer mode needs --prog')
        gv = ['-GSYNC_TICK=1'] if args.sync_tick else None
        exe = build_model('timer', genvars=gv, tag=('_sync' if args.sync_tick else ''))
        extra = ['--prog', os.path.abspath(args.prog),
                 '--mem-base', args.entry, '--entry', args.entry,
                 '--cycles', str(args.cycles),
                 '--tick-period', str(args.tick_period)]
        r = subprocess.run([exe, *extra], capture_output=True, text=True, cwd=ROOT)
        sys.stdout.write(r.stdout)
        if r.returncode != 0:
            sys.stderr.write(r.stderr)
            sys.exit(r.returncode)
        return

    if args.top == 'soc2':
        # Two-core mode: one image per core, cross-wired Link1<->Link2 in
        # soc2.v; both per-core traces diffed against the two-core golden.
        if not (args.prog and args.prog2 and args.golden):
            raise SystemExit('soc2 mode needs --prog, --prog2 and --golden')
        g0 = os.path.join(wd, 'golden0.jsonl')
        g1 = os.path.join(wd, 'golden1.jsonl')
        gtrace = [sys.executable, os.path.join(ROOT, 'tools', 'golden_trace2.py'),
                  '--bin0', args.prog, '--bin1', args.prog2,
                  '--entry0', args.entry, '--entry1', args.entry2,
                  '--wptr0', args.wptr, '--wptr1', args.wptr2,
                  '--rounds', str(args.steps), '--out0', g0, '--out1', g1]
        gtrace += ['--device-id', str(args.device_id)] + (['--t800'] if args.t800 else []) + (['--t805-fpu'] if args.t805_fpu else [])
        subprocess.run(gtrace, check=True, cwd=ROOT)
        from cpu_boot import build_link_image_at_entry
        streams = []
        for index, (program, entry, workspace) in enumerate((
                (args.prog, args.entry, args.wptr),
                (args.prog2, args.entry2, args.wptr2))):
            image = build_link_image_at_entry(Path(program).read_bytes(),
                                              int(entry, 0), int(workspace, 0))
            stream = os.path.join(wd, f'cpu{index}-link.bin')
            Path(stream).write_bytes(image.stream)
            streams.append(stream)
        extra = ['--link-stream', streams[0], '--link-stream2', streams[1],
                 '--entry0', args.entry, '--wptr0', args.wptr,
                 '--entry1', args.entry2, '--wptr1', args.wptr2,
                 '--max-instructions', str(args.steps),
                 '--max-cycles', str(args.steps * 80 + 200000 +
                                     sum(os.path.getsize(p) for p in streams) * 80)]
        exe = build_model(args.top)
        r0, _mem0, r1, _mem1 = run_two(exe, wd, extra)
        with open(g0) as f:
            e0 = [json.loads(line) for line in f if line.strip()]
        with open(g1) as f:
            e1 = [json.loads(line) for line in f if line.strip()]
        problems = []
        problems += [f'core0: {p}' for p in diff_traces(project(r0), project(e0))]
        problems += [f'core1: {p}' for p in diff_traces(project(r1), project(e1))]
        if problems:
            print('TRACE DIFF FAIL:')
            for p in problems[:20]:
                print('  ' + p)
            sys.exit(1)
        print(f'PASS: core0 {len(r0)} records, core1 {len(r1)} records')
        return

    if args.top == 'soc2_boot':
        # Cross-core link boot: link-booted core0 sends core1's bootstrap
        # byte stream over the soc2 Link1<->Link2 cross-wire; core1's engine
        # boot receiver loads and starts it. Per-core traces diff against the
        # two-core golden co-simulation, which also proves the exact byte
        # stream crossed the link (see golden_trace_soc2_boot.py).
        if not (args.prog and args.prog2 and args.golden):
            raise SystemExit('soc2_boot mode needs --prog, --prog2 and --golden')
        g0 = os.path.join(wd, 'golden0.jsonl')
        g1 = os.path.join(wd, 'golden1.jsonl')
        stream_out = os.path.join(wd, 'boot_stream.json')
        gtrace = [sys.executable,
                  os.path.join(ROOT, 'tools', 'golden_trace_soc2_boot.py'),
                  '--bin0', args.prog, '--bin1', args.prog2,
                  '--entry0', args.entry, '--wptr0', args.wptr,
                  '--rounds', str(args.steps),
                  '--out0', g0, '--out1', g1,
                  '--stream-out', stream_out]
        gtrace += ['--device-id', str(args.device_id)] + (['--t800'] if args.t800 else []) + (['--t805-fpu'] if args.t805_fpu else [])
        subprocess.run(gtrace, check=True, cwd=ROOT)
        from cpu_boot import build_link_image_at_entry
        image = build_link_image_at_entry(Path(args.prog).read_bytes(),
                                          int(args.entry, 0), int(args.wptr, 0))
        stream = os.path.join(wd, 'cpu0-link.bin')
        Path(stream).write_bytes(image.stream)
        extra = ['--link-stream', stream,
                 '--entry0', args.entry, '--wptr0', args.wptr,
                 '--boot-core1', '--max-instructions', str(args.steps),
                 '--max-cycles', str(args.steps * 80 + 200000 + len(image.stream) * 80)]
        exe = build_model(args.top)
        r0, _mem0, r1, _mem1 = run_two(exe, wd, extra)
        with open(g0) as f:
            e0 = [json.loads(line) for line in f if line.strip()]
        with open(g1) as f:
            e1 = [json.loads(line) for line in f if line.strip()]
        problems = []
        problems += [f'core0: {p}' for p in diff_traces(project(r0), project(e0))]
        problems += [f'core1: {p}' for p in diff_traces(project(r1), project(e1))]
        if problems:
            print('TRACE DIFF FAIL:')
            for p in problems[:20]:
                print('  ' + p)
            sys.exit(1)
        print(f'PASS: core0 {len(r0)} records, core1 {len(r1)} records')
        return

    if args.top == 'boot_serial':
        # Top-level serial boot: the host peer speaks the real Inmos bit-serial
        # protocol through a link_serial cross-wired to physical Link0 of the
        # real t425_top. Same control-byte protocol and same golden oracle as
        # the parallel `boot` mode; only the transport differs.
        psize = os.path.getsize(args.prog) if args.prog else 0
        rsize = os.path.getsize(args.raw_prog) if args.raw_prog else 0
        maxcyc = max(200000, psize * 200 + rsize * 400 + args.steps * 40 + 40000)
        extra = ['--entry', args.entry, '--max-cycles', str(maxcyc)]
        if args.prog:
            extra += ['--boot-prog', args.prog, '--steps', str(args.steps)]
        if args.raw_prog:
            extra += ['--raw-prog', args.raw_prog, '--steps', str(args.steps)]
        for p in args.poke:
            extra += ['--poke', p]
        for p in args.peek:
            extra += ['--peek', p]
        if args.peek_out:
            extra += ['--peek-out', args.peek_out]
        expect_path = None
        if args.golden:
            if not (args.prog or args.raw_prog):
                raise SystemExit('boot_serial --golden needs --prog or --raw-prog')
            expect_path = os.path.join(wd, 'golden.jsonl')
            gtrace = [sys.executable,
                      os.path.join(ROOT, 'tools', 'golden_boot_trace.py'),
                      '--steps', str(args.steps),
                      '--entry', args.entry, '--link', args.link,
                      '--out', expect_path]
            if args.raw_prog:
                gtrace += ['--btl', args.raw_prog]
            else:
                gtrace += ['--bin', args.prog]
            gtrace += ['--device-id', str(args.device_id)] + (['--t800'] if args.t800 else []) + (['--t805-fpu'] if args.t805_fpu else [])
            subprocess.run(gtrace, check=True, cwd=ROOT)
        exe = build_model(args.top)
        records, mem = run(args.top, exe, wd, extra)
        if not args.golden:
            print(f'PASS: serial boot host sequence ({len(records)} trace records)')
            return
        with open(expect_path) as f:
            expected = [json.loads(line) for line in f if line.strip()]
        problems = diff_traces(project(records), project(expected))
        if problems:
            print('TRACE DIFF FAIL:')
            for p in problems[:20]:
                print('  ' + p)
            sys.exit(1)
        print(f'PASS: serial boot trace {len(records)} records')
        return

    if args.top == 'boot':
        # Boot-from-link: the host peer drives the link; the image (if any)
        # is sent via the link, not loaded through the RAM port.
        extra = ['--entry', args.entry, '--link', args.link,
                 '--max-cycles', str(args.steps * 40 + 4000)]
        if args.prog:
            extra += ['--boot-prog', args.prog, '--steps', str(args.steps)]
        for p in args.poke:
            extra += ['--poke', p]
        for p in args.peek:
            extra += ['--peek', p]
        if args.peek_out:
            extra += ['--peek-out', args.peek_out]
        if args.race_win is not None:
            race_out = args.race_out or os.path.join(wd, 'race.json')
            extra += ['--race-win', args.race_win, '--race-lose', args.race_lose,
                      '--race-byte', args.race_byte, '--race-out', race_out]
        expect_path = None
        if args.golden:
            if not args.prog:
                raise SystemExit('boot --golden needs --prog')
            expect_path = os.path.join(wd, 'golden.jsonl')
            gtrace = [sys.executable,
                      os.path.join(ROOT, 'tools', 'golden_boot_trace.py'),
                      '--bin', args.prog, '--steps', str(args.steps),
                      '--entry', args.entry, '--link', args.link,
                      '--out', expect_path]
            gtrace += ['--device-id', str(args.device_id)] + (['--t800'] if args.t800 else []) + (['--t805-fpu'] if args.t805_fpu else [])
            subprocess.run(gtrace, check=True, cwd=ROOT)
        exe = build_model(args.top)
        records, mem = run(args.top, exe, wd, extra)
        if not args.golden:
            print(f'PASS: boot host sequence ({len(records)} trace records)')
            return
        with open(expect_path) as f:
            expected = [json.loads(line) for line in f if line.strip()]
        problems = diff_traces(project(records), project(expected))
        if problems:
            print('TRACE DIFF FAIL:')
            for p in problems[:20]:
                print('  ' + p)
            sys.exit(1)
        print(f'PASS: boot trace {len(records)} records')
        return

    if args.top == 't425_top' and args.cpu_boot == 'link':
        # Preserve already assembled bytes and code addresses. Startup records
        # remain part of both streams; common trace/memory checks run below.
        from scripts.run_link import golden_trace
        from cpu_boot import (build_link_image_at_entry, build_analyse_link_image,
                              link_loader_exit_pc)
        if args.analyse:
            if int(args.entry, 0) != 0x80000070 or args.errorin or args.eventreq:
                ap.error('cold Analyse link mode requires MemStart and no other service pins')
            program = build_analyse_link_image(Path(args.prog).read_bytes(), int(args.wptr, 0),
                                               relocatable=args.relocatable_payload)
        else:
            program = build_link_image_at_entry(Path(args.prog).read_bytes(),
                                                int(args.entry, 0), int(args.wptr, 0))
        stream_path = os.path.abspath(os.path.join(wd, 'boot.btl'))
        Path(stream_path).write_bytes(program.stream)
        expect_path = os.path.join(wd, 'golden.jsonl')
        if args.t805_fpu:
            from scripts.run_link import golden_machine
            machine = golden_machine(program, args.steps, int(args.link, 0),
                                     device_id=args.device_id, include_t800_ops=True,
                                     include_t805_fpu=True, boot_runs=args.boot_runs)
            expected = project(machine.trace)
            Path(os.path.join(wd, 'golden_fp.jsonl')).write_text(
                ''.join(json.dumps(row) + '\n' for row in machine.fp_trace))
        else:
            expected = golden_trace(program, args.steps, int(args.link, 0),
                                device_id=args.device_id, include_t800_ops=args.t800,
                                analyse=args.analyse, error_in=args.errorin, event_req=args.eventreq,
                                analyse_from_reset=args.analyse, **({'boot_runs': args.boot_runs} if args.boot_runs != 1 else {}))
        Path(expect_path).write_text(''.join(json.dumps(record) + '\n' for record in expected))
        if args.t805_fpu:
            fp_path = os.path.join(wd, 'rtl_fp.jsonl')
            Path(fp_path).unlink(missing_ok=True)
            extra = ['--link-stream', stream_path, '--boot-link', str(int(args.link, 0)),
                     '--max-instructions', str(args.steps), '--max-cycles', '200000',
                     '--fp-trace-out', fp_path, '--boot-runs', str(args.boot_runs)]
            exe = build_model('t425_top')
            records, mem = run('t425_top', exe, wd, extra)
        else:
            exe = build_model('cpu_link_boot')
            extra = ['--link-stream', stream_path, '--link', str(int(args.link, 0)),
                     '--entry-visits', '1', '--test-entry', hex(program.entry_pc),
                     '--analyse', str(int(args.analyse)), '--errorin', str(int(args.errorin)),
                     '--eventreq', str(int(args.eventreq)),
                     '--steps', str(args.steps),
                     '--max-cycles', str(max(200000, len(program.stream) * 100 + args.steps * 1000))]
            if args.boot_runs != 1:
                extra += ['--boot-runs', str(args.boot_runs)]
            if args.analyse:
                extra += ['--analyse-at-reset', '1']
            else:
                extra += ['--boot-exit-pc', hex(link_loader_exit_pc(program))]
            records, mem = run('cpu_link_boot', exe, wd, extra)
    elif args.top == 't425_top':
        if not (args.prog and args.golden):
            raise SystemExit('t425 mode needs --prog and --golden')
        expect_path = os.path.join(wd, 'golden.jsonl')
        gtrace = [sys.executable, os.path.join(ROOT, 'tools', 'golden_trace.py'),
                  '--bin', args.prog, '--steps', str(args.steps),
                  '--entry', args.entry, '--wptr', args.wptr, '--out', expect_path]
        if args.loopback:
            gtrace.append('--loopback')
        if args.analyse:
            gtrace.append('--analyse')
        if args.errorin:
            gtrace.append('--errorin')
        if args.eventreq:
            gtrace.append('--eventreq')
        gtrace += ['--device-id', str(args.device_id)] + (['--t800'] if args.t800 else []) + (['--t805-fpu'] if args.t805_fpu else [])
        if args.t805_fpu:
            golden_fp_path = os.path.join(wd, 'golden_fp.jsonl')
            if os.path.exists(golden_fp_path):
                os.unlink(golden_fp_path)
            gtrace += ['--fp-trace-out', golden_fp_path]
        subprocess.run(gtrace, check=True, cwd=ROOT)
        extra = ['--mem-load', args.prog, '--mem-base', args.entry,
                 '--max-instructions', str(args.steps),
                 '--max-cycles', str(args.steps * 40 + 400)]  # scheduler ops are multi-cycle
        if args.loopback:
            extra.append('--loopback')
        if args.analyse:
            extra.append('--analyse')
        if args.errorin:
            extra.append('--errorin')
        if args.eventreq:
            extra.append('--eventreq')
        if args.eventreq_delay is not None:
            extra += ['--eventreq-delay', str(args.eventreq_delay)]
        if args.t805_fpu:
            fp_path = os.path.join(wd, 'rtl_fp.jsonl')
            # A stale stream must never satisfy a run that omitted output.
            if os.path.exists(fp_path):
                os.unlink(fp_path)
            extra += ['--fp-trace-out', fp_path]
        exe = build_model(args.top)
        records, mem = run(args.top, exe, wd, extra)
    else:
        expect_path = args.expect
        exe = build_model(args.top)
        records, mem = run(args.top, exe, wd, [])

    with open(expect_path) as f:
        expected = [json.loads(line) for line in f if line.strip()]
    problems = diff_traces(project(records), project(expected))
    if args.top == 't425_top' and args.t805_fpu and args.golden:
        problems += compare_fp_files(os.path.join(wd, 'rtl_fp.jsonl'),
                                     os.path.join(wd, 'golden_fp.jsonl'))

    if args.mem_expect:
        data = args.mem_expect
        if data.lstrip().startswith('{'):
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


def cli():
    """Carry a typed cache miss across the CLI boundary without masking errors."""
    try:
        return main()
    except verilator_cache.CacheMiss as missing:
        print(CACHE_MISS_PREFIX + json.dumps({'key': missing.key, 'root': missing.root}),
              file=sys.stderr, flush=True)
        return 75


if __name__ == '__main__':
    sys.exit(cli())
