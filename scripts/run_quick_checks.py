#!/usr/bin/env python3
"""Select PR instruction checks while keeping full TVS and ISPY as release gates."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from tests import test_sim_t425 as corpus

SMOKE = ('asm/smoke_direct.asm', 'asm/sec_alu.asm', 'asm/read_after_write.asm')
BLOCKS = {
    't425_mul.v': (('tests.test_mul_block',), ('asm/sec_alu.asm', 'asm/sec_long.asm')),
    't425_div.v': (('tests.test_div_block',), ('asm/sec_div.asm',)),
    't425_shift.v': (('tests.test_shift',), ('asm/sec_alu.asm',)),
    't425_longshift.v': (('tests.test_longshift_algorithms',), ('asm/sec_long.asm',)),
    't425_norm.v': (('tests.test_norm',), ('asm/sec_move.asm',)),
    't425_bitcnt.v': (('tests.test_bitcnt',), ('asm/sec_t800_alu.asm',)),
    't425_crc.v': (('tests.test_crc_block',), ('asm/sec_t800_alu.asm',)),
}
RUNNER_TESTS = ('tests.test_arithmetic_cli', 'tests.test_tvs1_timing',
                'tests.test_release_qualification', 'tests.test_tvs1_runner.Tvs1Runner')
TRANSPORT_TESTS = ('tests.test_verilatorlink_read_timeout.TestReadLinkTimeout',
                   'tests.test_verilatorlink_read_timeout.TestSimulatorReadProtocol')
CASES = SMOKE


def parse_changes(data):
    """Include both sides of renames/copies and retain deleted paths."""
    tokens = data.decode().rstrip('\0').split('\0') if data else []
    paths = []
    cursor = 0
    while cursor < len(tokens):
        status = tokens[cursor]
        count = 2 if status.startswith(('R', 'C')) else 1
        paths.extend(tokens[cursor + 1:cursor + 1 + count])
        cursor += count + 1
    return paths


def changed_paths(base):
    if not base or set(base) == {'0'}:
        return None
    try:
        subprocess.run(['git', 'rev-parse', '--verify', base + '^{commit}'],
                       cwd=ROOT, check=True, capture_output=True)
        data = subprocess.check_output(['git', 'diff', '--name-status', '-z',
                                        '--find-renames', base + '...HEAD'], cwd=ROOT)
        return parse_changes(data)
    except subprocess.CalledProcessError:
        return None


def plan_changes(paths):
    tests, programs, reasons = set(), set(SMOKE), []
    broad = paths is None
    if broad:
        reasons.append('No usable base revision: include the complete assembly trace corpus.')
    for path in paths or ():
        name = Path(path).name
        block = name if path.startswith('rtl/t425/') else name[3:-4] + '.v' if path.startswith('tb/tb_') and name.endswith('.cpp') else None
        if block in BLOCKS:
            selected, cases = BLOCKS[block]
            tests.update(selected)
            programs.update(cases)
            reasons.append(f'{path}: instruction block checks')
        elif path == 'rtl/t425/t425_algorithms.vh':
            for selected, cases in BLOCKS.values():
                tests.update(selected)
                programs.update(cases)
            reasons.append(f'{path}: all selectable instruction blocks')
        elif path in ('rtl/t425/mem_core.v', 'rtl/t425/t425_top.v'):
            tests.add('tests.test_memory_geometry')
            broad = True
            reasons.append(f'{path}: RAM geometry and shared trace coverage')
        elif path == 'tb/tb_memory_geometry_top.sv' or path == 'tb/tb_memory_geometry.sv':
            tests.add('tests.test_memory_geometry')
        elif path == 'scripts/check_fpga.py':
            tests.add('tests.test_memory_geometry.FpgaDepthArguments')
        elif path == '.github/workflows/ci.yml':
            tests.update(('tests.test_quick_checks', 'tests.test_memory_geometry'))
            reasons.append('CI environment change: verify selection and RAM tool prerequisites')
        elif path in ('scripts/run_quick_checks.py', 'tests/test_quick_checks.py'):
            tests.add('tests.test_quick_checks')
        elif path in ('scripts/run_sim.py', 'scripts/run_tvs1.py', 'scripts/run_release_qualification.py'):
            tests.update(RUNNER_TESTS)
        elif path in ('tb/verilatorlink.c', 'tb/ispy_read_protocol.h'):
            tests.update(TRANSPORT_TESTS)
        elif path.startswith('tests/') and name.startswith('test_') and name.endswith('.py'):
            # Full network discovery is a release gate even when its test changes.
            if 'ispy' in name or name == 'test_verilatorlink_read_timeout.py':
                tests.update(TRANSPORT_TESTS)
                broad = True
                reasons.append(f'{path}: full ISPY topology qualification remains a release gate')
            else:
                tests.add(path[:-3].replace('/', '.'))
        elif path.startswith(('tests/asm/', 'tests/sched/', 'tests/timer/', 'tests/channels/')):
            if (ROOT / path).is_file():
                programs.add(path.removeprefix('tests/'))
            else:
                broad = True
                reasons.append(f'{path}: removed trace program; broaden remaining corpus')
        elif path.startswith(('rtl/', 'tb/', 'tools/')):
            broad = True
            reasons.append(f'{path}: shared or unclassified implementation; broaden trace corpus')
    if broad:
        programs.update(str(p.relative_to(ROOT / 'tests'))
                        for group in ('asm', 'sched', 'timer', 'channels')
                        for p in (ROOT / 'tests' / group).glob('*.asm'))
    # Keep optional T800 programs together so the incremental build changes
    # configuration once instead of repeatedly rebuilding the same directory.
    def sort_key(name):
        source = (ROOT / 'tests' / name).read_text()
        marker = corpus.T800_RE.search(source)
        return bool(marker and marker.group(1) != '0'), name
    tests = {name for name in tests if not any(name != other and name.startswith(other + '.') for other in tests)}
    return dict(tests=sorted(tests), programs=sorted(programs, key=sort_key),
                broad_trace=broad, reasons=reasons)


class QuickCorpus(corpus.TestT425Golden):
    def test_corpus(self):
        for name in CASES:
            with self.subTest(assembly=name):
                self.check(str(ROOT / 'tests' / name))


def main():
    global CASES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', help='PR base SHA or push previous SHA; missing base broadens coverage')
    parser.add_argument('--smoke-only', action='store_true', help='Explicit minimal local execution probe')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'sim/build/quick-check')
    args = parser.parse_args()
    for tool in ('verilator', 'gcc', 'g++'):
        if shutil.which(tool) is None:
            raise SystemExit(f'Quick checks require {tool}; skipped checks cannot pass CI')
    paths = [] if args.smoke_only else changed_paths(args.base)
    plan = plan_changes(paths)
    CASES = plan['programs']
    print(json.dumps(plan, indent=2), flush=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    loader = unittest.defaultTestLoader
    suite = loader.loadTestsFromNames(plan['tests'])
    suite.addTests(loader.loadTestsFromTestCase(QuickCorpus))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    plan.update(seconds=round(time.monotonic() - start, 3), tests_run=result.testsRun,
                passed=result.wasSuccessful() and not result.skipped, base=args.base)
    (args.output_dir / 'results.json').write_text(json.dumps(plan, indent=2) + '\n')
    (args.output_dir / 'results.md').write_text(
        '# Targeted CI checks\n\n'
        f"Passed: {plan['passed']}. Trace programs: {len(CASES)}. Broad fallback: {plan['broad_trace']}.\n\n"
        f"Focused suites: {', '.join(plan['tests']) or 'none'}.\n\n"
        f"Elapsed check time: {plan['seconds']} s.\n")
    return int(not plan['passed'])


if __name__ == '__main__':
    sys.exit(main())
