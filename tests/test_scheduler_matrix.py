"""Scheduler subcase semantics and independently delimited occupancy.

All cycle observations start at accepted FINAL opcode and end at accepted FIRST
successor byte. Prefix clocks and refill variation are exported separately.
The recovered reference budgets belong to individual paths, not every opcode.
"""
from scripts.rtl_sources import all_sources

import json
from pathlib import Path
import shutil
import subprocess
import unittest

from golden import Machine, GOTO_SNP_BIT

ROOT = next(p for p in Path(__file__).resolve().parents
            if (p / 'rtl/t425/core/t425_core.v').is_file())


def accurate_budget(case):
    """Recovered Rev-C path, common context, internal RAM; never flat tables.

    docs/external/t425c.rom paths and decoded listing are cross-referenced in
    FINDINGS/PLAN. Late activation includes one target refill; early restored
    Iptr hides refill behind remaining restore/common words. Published ENDP13
    is ambiguous against recovered own-queue11/12, not a silicon measurement.
    """
    op, pri, queue = case['op'], case['priority'], case['queue']
    if op == 'STARTP':
        return 10 if case['synthetic_idle'] else 10 + pri + bool(queue)
    if op == 'RUNP':
        if pri == 0:
            return 8 + bool(queue)
        if case['target_priority'] == 0:
            return 10 if case['synthetic_idle'] else 18
        return 8 if case['synthetic_idle'] else 9 + bool(queue)
    if op == 'ENDP' and case['count'] == 1:
        return 7
    if queue:
        return (10 if op == 'STOPP' else 11) + (queue == 2)
    if pri == 0 and not case['saved_none']:
        return 18 if op == 'STOPP' else 19
    if pri == 0 and case['low_queue']:
        return (14 if op == 'STOPP' else 15) + (case['low_queue'] == 2)
    return None  # No successor: idle self-loop is not a finite opcode budget.


def native_budget(case):
    """Freeze the accelerated baseline, including observed refill alignment."""
    op, pri, queue = case['op'], case['priority'], case['queue']
    crossing = case['alignment'] == 3
    if op == 'STARTP':
        if case['synthetic_idle']:
            return 7
        return (4 if queue else 3) + (4 if queue else 2) * crossing
    if op == 'RUNP':
        if case['synthetic_idle']:
            return 5
        if pri == 1 and case['target_priority'] == 0:
            return 10
        return (2 if queue else 1) + (4 if queue else 2) * crossing
    if op == 'ENDP' and case['count'] == 1:
        return 7
    add = crossing * (1 if op == 'STOPP' else 3)
    if queue:
        return (8 if op == 'STOPP' else 11) + 2 * (queue == 2) + add
    if pri == 0 and not case['saved_none']:
        return (11 if op == 'STOPP' else 14) + add
    if pri == 0 and case['low_queue']:
        return (9 if op == 'STOPP' else 12) + 2 * (case['low_queue'] == 2) + add
    return None


def check_semantics(case):
    """Compare the opcode trace and invisible dispatcher state to golden."""
    a, b, c, descriptor, flags = case['input']
    machine = Machine(iptr=case['instruction_pc'], wptr=descriptor & ~1)
    machine._update_wdesc(descriptor)
    machine.A, machine.B, machine.C = a, b, c
    machine.StatusReg = flags
    machine.FptrReg = [pair[0] for pair in case['queues']]
    machine.BptrReg = [pair[1] for pair in case['queues']]
    for address, value in case['seed']:
        machine.mem.w32(address, value)
    if case['synthetic_idle']:
        # An idle machine cannot decode an instruction naturally. This explicit
        # helper fixture isolates Run's NotProcess descriptor branch; ordinary
        # reachable fixtures above use the complete golden instruction path.
        machine.Iptr = case['final_pc'] + 1
        machine._secondary(case['trace']['op'])
        trace = dict(pc=case['instruction_pc'], fn=15,
                     op=case['trace']['op'], A=machine.A, B=machine.B,
                     C=machine.C, Wptr=machine.Wptr, writes=machine._writes)
    else:
        trace = machine.step()
    actual = case['trace']
    expected = {key: trace[key] for key in actual}
    expected['writes'] = [list(write) for write in expected['writes']]
    if actual != expected:
        raise AssertionError((case['op'], case['input'], actual, expected))
    if machine.StatusReg & GOTO_SNP_BIT:
        machine._start_next_process()
    final = [machine.A, machine.B, machine.C, machine.WdescReg,
             machine.StatusReg]
    if case['final'] != final:
        raise AssertionError(('dispatcher', case, final))
    queues = list(map(list, zip(machine.FptrReg, machine.BptrReg)))
    if case['final_queues'] != queues:
        raise AssertionError(('queues', case, queues))
    if case['successor'] >= 0 and machine.Iptr != case['successor_pc']:
        raise AssertionError(('successor Iptr', case, machine.Iptr))


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSchedulerMatrix(unittest.TestCase):
    def test_semantics_and_measurement(self):
        build = ROOT / 'sim/build/scheduler-matrix'
        build.mkdir(parents=True, exist_ok=True)
        for accurate in (0, 1):
            with self.subTest(accurate=accurate):
                obj = build / f'obj{accurate}'
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw',
                    '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                    '-GSELF_TICK=0',
                    f'-GACCURATE_INSTRUCTION_TIMING={accurate}',
                    '--Mdir', str(obj), '-o', 'scheduler-matrix',
                    '-CFLAGS', '-std=c++17',
                ]
                command += [str(p) for p in sorted(all_sources(ROOT))]
                command += [str(ROOT / 'tb/tb_scheduler_matrix.cpp')]
                compiled = subprocess.run(command, cwd=ROOT, capture_output=True,
                                          text=True, timeout=180)
                self.assertEqual(compiled.returncode, 0,
                                 compiled.stdout + compiled.stderr)
                result = subprocess.run([str(obj / 'scheduler-matrix'), str(accurate)],
                                        cwd=ROOT, capture_output=True, text=True,
                                        timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                cases = [json.loads(line) for line in result.stdout.splitlines()]
                (build / f'results{accurate}.jsonl').write_text(result.stdout)
                self.assertEqual(len(cases), 864)
                costs = {}
                for case in cases:
                    check_semantics(case)
                    self.assertGreaterEqual(case['commit'], case['accepted'])
                    boundary = max(case['successor'], case['terminal'])
                    self.assertGreater(boundary, case['accepted'])
                    self.assertEqual(case['prefixes'],
                                     case['final_pc'] - case['instruction_pc'])
                    # Fix final opcode alignment while varying the number of
                    # preceding pfix0 bytes. Prefix execution must not leak
                    # into this occupancy interval. Flags are kept in the key
                    # so special status branches can later have their own cost.
                    key = tuple(case[field] for field in (
                        'op', 'priority', 'target_priority', 'queue',
                        'low_queue', 'count', 'saved_none', 'synthetic_idle',
                        'alignment')) + (case['input'][-1],)
                    cost = boundary - case['accepted']
                    self.assertEqual(costs.setdefault(key, cost), cost)
                    expected = (accurate_budget(case) if accurate
                                else native_budget(case))
                    if expected is not None:
                        self.assertGreaterEqual(case['successor'], 0)
                        self.assertEqual(cost, expected, str(case))


if __name__ == '__main__':
    unittest.main()
