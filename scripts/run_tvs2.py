#!/usr/bin/env python3
"""Run external TVS2 RAM snapshots against unmasked silicon references."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import all_sources
from tools.device_ids import parse_device_id, DEVICE_ID_T425_C
from scripts.run_tvs1 import digest, first_difference

ROOT = Path(__file__).resolve().parents[1]
HALT_ERROR = {'clrhalterr0', 'clrhalterr1', 'sethalterr0', 'sethalterr1'}
PARAMETERS = {'ENABLE_OBSERVATION': 1, 'INCLUDE_T800_OPS': 1, 'INCLUDE_T805_FPU': 0, 'INCLUDE_TEST_OPS': 1,
              'INT_RAM_WORDS': 1024, 'SELF_TICK': 0, 'SYNC_TICK': 0}


def inventory(directory, reference='t425c'):
    """Expand the command file's wildcard, requiring every expected snapshot."""
    directory = Path(directory)
    if reference not in ('t425c', 't805g'):
        raise ValueError('unknown reference ' + reference)
    manifest = directory / 'two/ref' / (reference + '.cmd')
    text = manifest.read_text()
    # Refuse a command file with a different protocol rather than silently
    # applying this runner's interpretation to another suite revision.
    required = ('*_32.tbo', '128', 'testpranal0', ':RUN_HE', 'boot_32.tbo')
    if any(token not in text for token in required):
        raise ValueError('unsupported TVS2 command-file protocol')
    tbo = directory / 'two/tbo'
    if not tbo.is_dir():
        raise ValueError('missing TVS2 program directory ' + str(tbo))
    programs = sorted(tbo.glob('*_32.tbo'))
    if not programs:
        raise ValueError('no 32-bit TVS2 programs')
    refs = directory / 'two/ref' / reference.upper()
    expected = set()
    cases = []
    boot = tbo / 'boot_32.tbo'
    if not boot.is_file():
        raise ValueError('missing recovery boot program ' + str(boot))
    for program in programs:
        name = program.stem[:-3]
        if name == 'boot':
            continue
        for variant in ('0',) if name in HALT_ERROR else ('0', 'F'):
            filename = name + '_' + variant + '.out'
            expected.add(filename)
            ref = refs / filename
            cases.append({'name': name + '_' + variant, 'program_name': name,
                          'program': program, 'reference': ref, 'fill': variant,
                          'analyse_boot': name == 'testpranal0',
                          'recovery_program': boot if name in HALT_ERROR else None,
                          'output_bytes': 512})
    actual = {p.name for p in refs.glob('*.out')}
    missing, extra = sorted(expected - actual), sorted(actual - expected)
    if missing or extra:
        raise ValueError(f'reference inventory mismatch: missing={missing}; extra={extra}')
    for case in cases:
        if case['reference'].stat().st_size != 512:
            raise ValueError(case['name'] + ': reference must contain exactly 512 bytes')
    return cases


def inventory_notes(directory):
    return {'excluded_programs': ['boot_32.tbo'],
            'omitted_variants': [name + '_F' for name in sorted(HALT_ERROR)],
            'layout_discrepancy': 'Command files use two/tbo/tbo; archive programs are in two/tbo.',
            'manifest_paths': [str(Path(directory) / 'two/ref' / (r + '.cmd'))
                               for r in ('t425c', 't805g')]}


def model_sources():
    paths = [*sorted(all_sources(ROOT)), *sorted((ROOT / 'rtl/t425').glob('*.vh')),
             ROOT / 'tb/tb_tvs2.cpp', ROOT / 'scripts/rtl_sources.py',
             ROOT / 'scripts/run_tvs2.py', ROOT / 'tools/device_ids.py']
    return {str(p.relative_to(ROOT)): digest(p) for p in paths}


def model_parameters(device_id=DEVICE_ID_T425_C, include_t805_fpu=False):
    return dict(PARAMETERS, DEVICE_ID=parse_device_id(device_id),
                INCLUDE_T805_FPU=int(include_t805_fpu))


def verify_executable(executable, device_id=DEVICE_ID_T425_C, include_t805_fpu=False):
    stamp = json.loads((executable.parent / 'build-manifest.json').read_text())
    if (not isinstance(stamp, dict) or stamp.get('sources') != model_sources() or
            stamp.get('parameters') != model_parameters(device_id, include_t805_fpu) or
            stamp.get('executable_sha256') != digest(executable)):
        raise ValueError('TVS2 simulator manifest is stale; rebuild without --executable')
    return stamp


def build(directory, device_id=DEVICE_ID_T425_C, include_t805_fpu=False):
    executable = directory / 'tvs2_sim'
    if executable.is_file():
        try:
            verify_executable(executable, device_id, include_t805_fpu)
            return executable
        except (OSError, ValueError):
            pass
    directory.mkdir(parents=True, exist_ok=True)
    sources_before = model_sources()
    (directory / 'build-manifest.json').unlink(missing_ok=True)
    cmd = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
           '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top',
           '--Mdir', str(directory), '-o', 'tvs2_sim', '-CFLAGS', '-O2 -std=c++17']
    cmd += [f'-G{k}={v}' for k, v in model_parameters(device_id, include_t805_fpu).items()]
    cmd += [str(p) for p in sorted(all_sources(ROOT))]
    cmd += [str(ROOT / 'tb/tb_tvs2.cpp')]
    with (directory / 'build.log').open('w') as log:
        subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    sources_after = model_sources()
    if sources_after != sources_before:
        raise ValueError('TVS2 sources changed during build; rerun after edits finish')
    stamp = {'sources': sources_before, 'parameters': model_parameters(device_id, include_t805_fpu), 'command': cmd,
             'verilator': subprocess.check_output(['verilator', '--version'], text=True).strip(),
             'executable_sha256': digest(executable)}
    (directory / 'build-manifest.json').write_text(json.dumps(stamp, indent=2) + '\n')
    return executable


def run_case(case, executable, output_dir, timeout, run_cycles, max_cycles, clk_mhz):
    started = time.monotonic()
    directory = output_dir / case['name']
    guard_generated_paths([directory / name for name in ('actual.bin', 'run.log', 'result.json')],
                          case_inputs([case]) + executable_inputs(executable))
    directory.mkdir(parents=True, exist_ok=True)
    for name in ('actual.bin', 'run.log', 'result.json'):
        (directory / name).unlink(missing_ok=True)
    actual_path = directory / 'actual.bin'
    cmd = [str(executable), '--program', str(case['program']), '--output', str(actual_path),
           '--fill', '0' if case['fill'] == '0' else '0xffffffff',
           '--max-cycles', str(max_cycles), '--run-cycles', str(run_cycles),
           '--clk-mhz', str(clk_mhz), '--analyse-boot', str(int(case['analyse_boot']))]
    if case['recovery_program']:
        cmd += ['--recovery-program', str(case['recovery_program'])]
    result = {'case': case['name'], 'comparison': 'byte_exact_unmasked',
              'program_sha256': digest(case['program']), 'reference_sha256': digest(case['reference']),
              'recovery_program_sha256': digest(case['recovery_program']) if case['recovery_program'] else None,
              'fill': case['fill'], 'analyse_boot': case['analyse_boot'],
              'command': cmd, 'actual_path': str(actual_path), 'output_bytes_expected': 512}
    try:
        process = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        (directory / 'run.log').write_text(process.stdout + process.stderr)
        result['returncode'] = process.returncode
        try:
            result['simulation'] = json.loads(process.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pass
        actual = actual_path.read_bytes() if actual_path.exists() else b''
        expected = case['reference'].read_bytes()
        offset = first_difference(actual, expected)
        simulation = result.get('simulation', {})
        if not isinstance(simulation, dict):
            simulation = {}
        result['metadata_valid'] = (simulation.get('status') == 'ok' and
            simulation.get('program_bytes') == case['program'].stat().st_size and
            simulation.get('output_bytes') == 512 and
            simulation.get('unexpected_output_bytes') == 0 and
            simulation.get('recovery_bytes') == (case['recovery_program'].stat().st_size
                if case['recovery_program'] else 0))
        result.update(output_bytes_actual=len(actual), missing_output_bytes=max(0,512-len(actual)),
                      extra_output_bytes=max(0,len(actual)-512),
                      status='pass' if process.returncode == 0 and offset is None and result['metadata_valid'] else 'fail')
        if offset is not None:
            start = offset // 4 * 4
            result['first_mismatch'] = {'byte_offset': offset, 'word_index': offset // 4,
                'expected_word': expected[start:start+4].hex(),
                'actual_word': actual[start:start+4].hex(),
                'expected_word_le': int.from_bytes(expected[start:start+4], 'little') if start < len(expected) else None,
                'actual_word_le': int.from_bytes(actual[start:start+4], 'little') if start < len(actual) else None}
    except subprocess.TimeoutExpired as error:
        result.update(status='timeout', error=str(error))
        (directory / 'run.log').write_bytes((error.stdout or b'') + (error.stderr or b''))
    except OSError as error:
        result.update(status='error', error=str(error))
    result['seconds'] = round(time.monotonic() - started, 3)
    (directory / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def ordered_prefix(cases, selected_names):
    """Preserve hardware history through the last selected snapshot."""
    selected = set(selected_names)
    positions = [i for i, case in enumerate(cases) if case['name'] in selected]
    if not positions:
        raise ValueError('empty selected case set')
    return cases[:max(positions) + 1]


def guard_generated_paths(paths, protected_files, suite=None):
    """Reject corpus aliases, including hardlinks and symlinked output parents."""
    protected_names, protected_inodes = set(), set()
    for path in set(protected_files):
        path = Path(path)
        protected_names.add(path.resolve())
        try:
            stat = path.stat()
        except FileNotFoundError:
            # Keep lexical protection for inputs not created yet, including
            # diagnostic fake executables and their absent manifests.
            continue
        protected_inodes.add((stat.st_dev, stat.st_ino))
    generated_names, generated_inodes = set(), set()
    for path in paths:
        path = Path(path)
        resolved = path.resolve()
        if (resolved in protected_names or (suite is not None and resolved.is_relative_to(suite)) or
                resolved in generated_names):
            raise ValueError('generated paths must be distinct and outside protected corpus: ' + str(path))
        generated_names.add(resolved)
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        inode = (stat.st_dev, stat.st_ino)
        if inode in protected_inodes or inode in generated_inodes:
            raise ValueError('generated path aliases protected corpus or another output: ' + str(path))
        generated_inodes.add(inode)


def case_inputs(cases):
    return [path for case in cases
            for path in (case['program'], case['reference'], case['recovery_program']) if path]


def executable_inputs(executable):
    executable = Path(executable)
    return [executable, executable.resolve().parent / 'build-manifest.json']


def session_paths(cases, directory):
    paths = [directory / name for name in ('session-plan.tsv', 'session.log', 'results.json', 'results.md')]
    paths.extend(directory / case['name'] / name for case in cases
                 for name in ('actual.bin', 'simulation.json', 'result.json', 'run.log'))
    return paths


def run_session(cases, selected_names, executable, output_dir, timeout, run_cycles,
                max_cycles, clk_mhz, recovery_wait_cycles, protected_files=None, suite=None):
    """One persistent hardware session; references never enter its TSV plan."""
    protected = list(protected_files or []) + case_inputs(cases) + executable_inputs(executable)
    guard_generated_paths(session_paths(cases, output_dir), protected, suite)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / 'session.log').unlink(missing_ok=True)
    selected = set(selected_names)
    plan = output_dir / 'session-plan.tsv'
    rows = []
    for case in cases:
        directory = output_dir / case['name']
        directory.mkdir(parents=True, exist_ok=True)
        for name in ('actual.bin', 'simulation.json', 'result.json', 'run.log'):
            (directory / name).unlink(missing_ok=True)
        fields = [case['name'], str(case['program']), str(directory / 'actual.bin'),
                  '0' if case['fill'] == '0' else '0xffffffff', str(int(case['analyse_boot'])),
                  str(case['recovery_program']) if case['recovery_program'] else '-',
                  str(directory / 'simulation.json'), str(int(case['name'] in selected))]
        if any(any(ch in value for ch in ('\t', '\n', '\r')) for value in fields):
            raise ValueError('session paths and names must not contain control characters')
        rows.append('\t'.join(fields))
    plan.write_text('\n'.join(rows) + '\n')
    command = [str(executable), '--session-plan', str(plan), '--run-cycles', str(run_cycles),
               '--max-cycles', str(max_cycles), '--clk-mhz', str(clk_mhz),
               '--recovery-wait-cycles', str(recovery_wait_cycles)]
    wall_limit = timeout * len(cases)
    if not math.isfinite(wall_limit):
        raise ValueError('session timeout overflows a finite wall deadline')
    started = time.monotonic()
    session = {'command': command, 'plan_sha256': digest(plan), 'ordered_cases': [c['name'] for c in cases],
               'selected_cases': sorted(selected), 'preparation': []}
    try:
        process = subprocess.run(command, capture_output=True, text=True, timeout=wall_limit)
        (output_dir / 'session.log').write_text(process.stdout + process.stderr)
        session['returncode'] = process.returncode
        try:
            summary = json.loads(process.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            summary = {}
        session['simulation'] = summary if isinstance(summary, dict) else {}
    except (subprocess.TimeoutExpired, OSError) as error:
        session['error'] = str(error)
        session['returncode'] = None
        captured = (getattr(error, 'stdout', None) or b'') + (getattr(error, 'stderr', None) or b'')
        (output_dir / 'session.log').write_bytes(captured)
    summary = session.get('simulation', {})
    completed = summary.get('session_cases')
    infrastructure_valid = (isinstance(completed, int) and 0 <= completed <= len(cases) and
        summary.get('planned_cases') == len(cases) and
        ((session['returncode'] == 0 and summary.get('status') == 'ok' and completed == len(cases)) or
         (session['returncode'] == 1 and summary.get('status') == 'error')))
    results = []
    for case in cases:
        directory = output_dir / case['name']
        actual_path = directory / 'actual.bin'
        try:
            metadata = json.loads((directory / 'simulation.json').read_text())
        except (OSError, ValueError):
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        actual = actual_path.read_bytes() if actual_path.exists() else b''
        valid = (infrastructure_valid and metadata.get('case') == case['name'] and
            metadata.get('selected') == int(case['name'] in selected) and
            metadata.get('status') == 'ok' and metadata.get('program_bytes') == case['program'].stat().st_size and
            metadata.get('recovery_bytes') == (case['recovery_program'].stat().st_size if case['recovery_program'] else 0) and
            metadata.get('unexpected_output_bytes') == 0 and metadata.get('output_bytes') == 512 and len(actual) == 512)
        row = {'case': case['name'], 'simulation': metadata, 'metadata_valid': valid, 'executed': bool(metadata),
               'program_sha256': digest(case['program']), 'reference_sha256': digest(case['reference']),
               'recovery_program_sha256': digest(case['recovery_program']) if case['recovery_program'] else None,
               'fill': case['fill'], 'analyse_boot': case['analyse_boot'],
               'actual_path': str(actual_path), 'output_bytes_actual': len(actual), 'output_bytes_expected': 512}
        if case['name'] not in selected:
            row.update(status='prepared' if valid else ('preparation_failed' if metadata else 'not_executed'), comparison='not_compared')
            session['preparation'].append(row)
        else:
            expected = case['reference'].read_bytes()
            offset = first_difference(actual, expected)
            row.update(status='pass' if valid and offset is None else ('fail' if metadata else 'not_executed'), comparison='byte_exact_unmasked',
                       missing_output_bytes=max(0, 512-len(actual)), extra_output_bytes=max(0, len(actual)-512))
            if offset is not None and metadata:
                start = offset // 4 * 4
                row['first_mismatch'] = {'byte_offset': offset, 'word_index': offset // 4,
                    'expected_word': expected[start:start+4].hex(), 'actual_word': actual[start:start+4].hex(),
                    'expected_word_le': int.from_bytes(expected[start:start+4], 'little') if start < len(expected) else None,
                    'actual_word_le': int.from_bytes(actual[start:start+4], 'little') if start < len(actual) else None}
            results.append(row)
        (directory / 'result.json').write_text(json.dumps(row, indent=2) + '\n')
    session['seconds'] = round(time.monotonic() - started, 3)
    session['preparation_valid'] = all(row['metadata_valid'] for row in session['preparation'])
    return results, session


def write_matrix(report, directory):
    (directory / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = ['# TVS2 ' + report['reference'] + ' results', '',
             'Selected snapshots compare all 512 bytes exactly, without masks or exclusions.', '',
             'One ordered hardware session; preceding cases are replayed as preparation for filtered selections.', '',
             f"Device identity: {report['device_id']}; INCLUDE_T805_FPU={int(report.get('include_t805_fpu', False))}; reference selection does not change the hardware profile.", '',
             report['inventory']['layout_discrepancy'], '',
             'Excluded boot helper: boot_32.tbo. Halt-error F variants are absent by command-file design.', '',
             '| Case | Result | Bytes | First byte / word |', '|---|---|---:|---|']
    for row in report['results']:
        mismatch = row.get('first_mismatch', {})
        first = f"{mismatch['byte_offset']} / {mismatch['word_index']}" if mismatch else ''
        lines.append(f"| {row['case']} | {row['status']} | {row.get('output_bytes_actual', 0)}/512 | {first} |")
    (directory / 'results.md').write_text('\n'.join(lines) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tvs-dir', type=Path, required=True)
    parser.add_argument('--reference', choices=('t425c', 't805g'), default='t425c')
    parser.add_argument('--device-id', type=parse_device_id, default=DEVICE_ID_T425_C,
                        help='lddevid value; default T425 identity 2, independent of reference selection')
    parser.add_argument('--t805-fpu', action='store_true',
                        help='enable T805 floating-point instructions, state and CPU overlap; integer extensions already enabled')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--cases', nargs='+')
    parser.add_argument('--workers', type=int, choices=(1,2,3), default=1,
                        help='accepted for compatibility; sequential qualification uses one persistent session')
    parser.add_argument('--recovery-wait-cycles', type=int,
                        help='halt-error delay; default clk-mhz * 200000 (0.2 seconds)')
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--run-cycles', type=int, default=1000000)
    parser.add_argument('--max-cycles', type=int, default=10000000)
    parser.add_argument('--clk-mhz', type=int, default=20)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'sim/build/tvs2')
    parser.add_argument('--executable', type=Path)
    args = parser.parse_args(argv)
    feature_options = {'include_t805_fpu': True} if args.t805_fpu else {}
    if not math.isfinite(args.timeout) or min(args.timeout, args.run_cycles, args.max_cycles, args.clk_mhz) <= 0:
        parser.error('timeout, cycle limits and clock rate must be positive')
    if not 0 <= args.device_id <= 0xffffffff:
        parser.error('device-id must be an unsigned 32-bit value')
    if args.recovery_wait_cycles is None:
        args.recovery_wait_cycles = args.clk_mhz * 200000
    if args.recovery_wait_cycles <= 0:
        parser.error('recovery-wait-cycles must be positive')
    if args.run_cycles > args.max_cycles:
        parser.error('run-cycles must not exceed max-cycles')
    try:
        suite = args.tvs_dir.resolve()
        cases = inventory(suite, args.reference)
        inventory_count = len(cases)
        inventory_cases = cases
        if args.cases:
            valid = {c['name'] for c in cases} | {c['program_name'] for c in cases}
            missing = set(args.cases) - valid
            if missing:
                raise ValueError('unknown cases: ' + ', '.join(sorted(missing)))
            cases = [c for c in cases if c['name'] in args.cases or c['program_name'] in args.cases]
        if args.list:
            print(json.dumps(inventory_notes(suite), indent=2))
            for case in cases:
                print(case['name'], 512, 'analyse' if case['analyse_boot'] else '',
                      'recovery' if case['recovery_program'] else '')
            return 0
        directory = args.output_dir.resolve()
        if directory.is_relative_to(suite):
            raise ValueError('output directory must be outside the external suite')
        selected_names = [case['name'] for case in cases]
        prefix = ordered_prefix(inventory_cases, selected_names)
        # rglob does not descend directory symlinks. Explicit inventory inputs
        # still protect files reached through a symlinked corpus directory.
        protected_files = [path for path in suite.rglob('*') if path.is_file()]
        protected_files += case_inputs(inventory_cases) + [suite / 'two/ref' / (args.reference + '.cmd')]
        build_dir = ROOT / 'obj' / (f'tvs2_device_{args.device_id}' + ('_t805_fpu' if args.t805_fpu else ''))
        generated = session_paths(prefix, directory)
        if not args.executable:
            generated += [build_dir / name for name in ('build.log', 'build-manifest.json', 'tvs2_sim')]
            # Existing cache artifacts may also be hardlinks into the corpus.
            generated += [path for path in build_dir.rglob('*') if path.is_file() and path not in generated]
        protected_outputs = protected_files + (executable_inputs(args.executable) if args.executable else [])
        guard_generated_paths(generated, protected_outputs, suite)
        directory.mkdir(parents=True, exist_ok=True)
        exe = args.executable.resolve() if args.executable else build(build_dir, args.device_id, **feature_options)
        stamp = verify_executable(exe, args.device_id, **feature_options)
        report = {'suite': 'TVS2', 'reference': args.reference.upper(),
                  'revision': subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(),
                  'manifest_sha256': digest(suite / 'two/ref' / (args.reference + '.cmd')),
                  'runner_sha256': digest(Path(__file__)), 'suite_directory': str(suite),
                  'inventory': inventory_notes(suite), 'inventory_case_count': inventory_count,
                  'source_dirty': bool(subprocess.check_output(
                      ['git', 'status', '--porcelain', '--untracked-files=all', '--', 'rtl', 'tb', 'scripts'], cwd=ROOT)),
                  'coverage': 'full' if len(cases) == inventory_count else 'selected', 'selected_cases': [c['name'] for c in cases],
                  'device_id': args.device_id, 'include_t805_fpu': args.t805_fpu, 'build_manifest': stamp, 'run_cycles': args.run_cycles, 'max_cycles': args.max_cycles,
                  'clk_mhz': args.clk_mhz, 'results': []}
        report['results'], report['session'] = run_session(prefix, selected_names, exe, directory,
            args.timeout, args.run_cycles, args.max_cycles, args.clk_mhz, args.recovery_wait_cycles,
            protected_files=protected_files, suite=suite)
        report['execution_mode'] = 'ordered_tboldr_1_1_session'
        report['effective_workers'] = 1
        report['recovery_wait_cycles'] = args.recovery_wait_cycles
        write_matrix(report, directory)
        for row in report['results']:
            print(row['case'] + ': ' + row['status'], flush=True)
        return int(any(row['status'] != 'pass' for row in report['results']) or
                   not report['session']['preparation_valid'])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print('TVS2 failed: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
