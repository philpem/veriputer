#!/usr/bin/env python3
"""Run external TVS1 boot programs and report unmasked silicon comparisons."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import all_sources
from scripts.tvs1_schemas import fp_schema, describe, validate_program
from tools.device_ids import parse_device_id, DEVICE_ID_T425_A

ROOT = Path(__file__).resolve().parents[1]
EXTENDED = {'bitcnt', 'bitrevnbits', 'bitrevword', 'crcbyte', 'crcword', 'dup', 'wsubdb'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(directory, reference="t425a"):
    """The external T425 command file defines paths and expected byte counts."""
    if reference not in ('t425a', 't805g'):
        raise ValueError(f'unknown TVS1 reference {reference!r}')
    manifest = directory / f'one/ref/{reference}.cmd'
    pattern = re.compile(r'tboldr\.exe\s+(\S+)\s+("[^"]*"|\S+)\s+(\S+)\s+(0x[0-9a-f]+)', re.I)
    cases = []
    for match in pattern.finditer(manifest.read_text()):
        program, inp, reference_path, count = match.groups()
        def resolve(name):
            return (manifest.parent / name.replace('\\', '/')).resolve()
        ref = resolve(reference_path)
        name = ref.stem
        source = None if inp == '""' else resolve(inp)
        boot = resolve(program)
        for path in (boot, ref, source):
            if path is not None and not path.is_file():
                raise ValueError(f'{name}: missing external file {path}')
        expected = int(count, 16)
        if ref.stat().st_size != expected:
            raise ValueError(f'{name}: reference size does not match manifest')
        schema = fp_schema(name, source.name) if source and (name.startswith('fp') or re.match(r'[ir](32|64)to[ir]', name)) else None
        if schema:
            validate_program(boot.read_bytes(), schema)
        packet = schema['input_bytes'] if schema else (16 if name == 'postnormsn' else 12)
        records = source.stat().st_size // packet if source else 0
        if source and (not records or source.stat().st_size % packet or expected % records):
            raise ValueError(f'{name}: invalid input/output geometry')
        if schema and expected != records * schema['output_bytes']:
            raise ValueError(f'{name}: output geometry differs from reviewed schema')
        cases.append({'schema': schema, 'reference_profile': reference,
                      'manifest_sha256': digest(manifest),
                      'schema_sha256': hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest(),
                      'inventory_sha256': {str(p): digest(p) for p in (manifest, boot, ref, source) if p},
                      'name': name, 'program': boot, 'input': source, 'reference': ref,
                      'input_packet_bytes': packet, 'input_packets': records,
                      'output_bytes': expected, 'output_bytes_per_input': expected // records if records else expected,
                      'extended': name in EXTENDED})
    if not cases or len({c['name'] for c in cases}) != len(cases):
        raise ValueError(f'{reference} manifest is empty or contains duplicate cases')
    return cases


def sample_indices(total, requested):
    if not requested or requested >= total:
        return list(range(total))
    if requested == 1:
        return [0]
    # Include endpoints and distribute samples over the complete input file.
    return sorted({i * (total - 1) // (requested - 1) for i in range(requested)})


def model_sources():
    return {str(p.relative_to(ROOT)):digest(p) for p in [*sorted(all_sources(ROOT)), *sorted((ROOT/'rtl/t425').glob('*.vh')), ROOT/'tb/tb_tvs1.cpp', ROOT/'scripts/rtl_sources.py', ROOT/'tools/device_ids.py']}


def report_sources():
    """Return every source that determines the TVS executable or result schema."""
    sources = model_sources()
    for path in (ROOT/'scripts/run_tvs1.py', ROOT/'scripts/tvs1_schemas.py'):
        sources[str(path.relative_to(ROOT))] = digest(path)
    return sources


def model_parameters(accurate_instruction_timing=0, mul_algorithm='serial', div_algorithm='serial', shift_algorithm='serial', norm_algorithm='serial', bitcnt_algorithm='serial', move2d_algorithm='t425', crc_algorithm='serial', device_id=DEVICE_ID_T425_A, include_t805_fpu=False):
    device_id = parse_device_id(device_id)
    if crc_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown CRC algorithm {crc_algorithm!r}')
    if move2d_algorithm not in ('t425', 'fast'):
        raise ValueError(f'unknown MOVE2D algorithm {move2d_algorithm!r}')
    if bitcnt_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown bit count algorithm {bitcnt_algorithm!r}')
    if norm_algorithm not in ('serial', 'parallel'):
        raise ValueError(f'unknown normalization algorithm {norm_algorithm!r}')
    if shift_algorithm not in ('serial', 'barrel'):
        raise ValueError(f'unknown shift algorithm {shift_algorithm!r}')
    if div_algorithm not in ('serial', 'two-bit', 'four-bit'):
        raise ValueError(f'unknown divide algorithm {div_algorithm!r}')
    if mul_algorithm not in ('serial', 'booth', 'dsp'):
        raise ValueError(f'unknown multiply algorithm {mul_algorithm!r}')
    if accurate_instruction_timing not in (0, 1):
        raise ValueError('accurate instruction timing must be 0 or 1')
    return {'DEVICE_ID': device_id, 'ENABLE_OBSERVATION': 1, 'INCLUDE_T800_OPS': 1, 'INCLUDE_T805_FPU': int(include_t805_fpu), 'INCLUDE_TEST_OPS': 1, 'INT_RAM_WORDS': 1024,
            'SELF_TICK': 0, 'SYNC_TICK': 0,
            'MUL_ALGORITHM': {'serial': 0, 'booth': 1, 'dsp': 2}[mul_algorithm],
            'DIV_ALGORITHM': {'serial': 0, 'two-bit': 1, 'four-bit': 2}[div_algorithm],
            'SHIFT_ALGORITHM': int(shift_algorithm == 'barrel'),
            'NORM_ALGORITHM': int(norm_algorithm == 'parallel'),
            'MOVE2D_ALGORITHM': int(move2d_algorithm == 'fast'),
            'CRC_ALGORITHM': int(crc_algorithm == 'parallel'),
            'BITCNT_ALGORITHM': int(bitcnt_algorithm == 'parallel'),
            'ACCURATE_INSTRUCTION_TIMING': accurate_instruction_timing}


def build_directory(accurate_instruction_timing=0, mul_algorithm='serial', div_algorithm='serial', shift_algorithm='serial', norm_algorithm='serial', bitcnt_algorithm='serial', move2d_algorithm='t425', crc_algorithm='serial', device_id=DEVICE_ID_T425_A, include_t805_fpu=False):
    model_parameters(accurate_instruction_timing, mul_algorithm, div_algorithm, shift_algorithm, norm_algorithm, bitcnt_algorithm, move2d_algorithm, crc_algorithm, device_id, include_t805_fpu)
    suffix = '_t805_fpu' if include_t805_fpu else ''
    suffix += '_' + mul_algorithm if mul_algorithm != 'serial' else ''
    if div_algorithm == 'two-bit':
        suffix += '_div2bit'
    elif div_algorithm == 'four-bit':
        suffix += '_div_four_bit'
    if shift_algorithm == 'barrel':
        suffix += '_barrel'
    if norm_algorithm == 'parallel':
        suffix += '_norm_parallel'
    if bitcnt_algorithm == 'parallel':
        suffix += '_bitcnt_parallel'
    if move2d_algorithm == 'fast':
        suffix += '_move2d_fast'
    if crc_algorithm == 'parallel':
        suffix += '_crc_parallel'
    if accurate_instruction_timing:
        suffix += '_accurate'
    device_id = parse_device_id(device_id)
    if device_id != DEVICE_ID_T425_A:
        suffix += f'_devid_{device_id:08x}'
    return ROOT / 'obj' / ('tvs1' + suffix)


def verify_executable(executable, accurate_instruction_timing=0, mul_algorithm='serial', div_algorithm='serial', shift_algorithm='serial', norm_algorithm='serial', bitcnt_algorithm='serial', move2d_algorithm='t425', crc_algorithm='serial', device_id=DEVICE_ID_T425_A, include_t805_fpu=False):
    stamp=json.loads((executable.parent/'build-manifest.json').read_text())
    if stamp.get('executable_sha256') != digest(executable) or stamp.get('sources') != model_sources():
        raise ValueError('simulator build manifest is stale; rebuild without --executable')
    if stamp.get('parameters') != model_parameters(accurate_instruction_timing, mul_algorithm, div_algorithm, shift_algorithm, norm_algorithm, bitcnt_algorithm, move2d_algorithm, crc_algorithm, device_id, include_t805_fpu):
        raise ValueError('simulator parameters do not match TVS1 configuration')
    return stamp


def build(executable_dir, accurate_instruction_timing=0, mul_algorithm='serial', div_algorithm='serial', shift_algorithm='serial', norm_algorithm='serial', bitcnt_algorithm='serial', move2d_algorithm='t425', crc_algorithm='serial', device_id=DEVICE_ID_T425_A, include_t805_fpu=False):
    parameters = model_parameters(accurate_instruction_timing, mul_algorithm, div_algorithm, shift_algorithm, norm_algorithm, bitcnt_algorithm, move2d_algorithm, crc_algorithm, device_id, include_t805_fpu)
    executable_dir.mkdir(parents=True, exist_ok=True)
    cmd = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
           '-I'+str(ROOT/'rtl/t425'), '--top-module', 't425_top', '-GSELF_TICK=0', '-GINCLUDE_T800_OPS=1',
           '-GENABLE_OBSERVATION=1',
           f'-GACCURATE_INSTRUCTION_TIMING={accurate_instruction_timing}',
           f'-GDEVICE_ID={parameters["DEVICE_ID"]}',
           f'-GINCLUDE_T805_FPU={parameters["INCLUDE_T805_FPU"]}',
           '-GINCLUDE_TEST_OPS=1', '-GINT_RAM_WORDS=1024', '-GSYNC_TICK=0',
           f'-GMUL_ALGORITHM={parameters["MUL_ALGORITHM"]}',
           f'-GDIV_ALGORITHM={parameters["DIV_ALGORITHM"]}',
           f'-GSHIFT_ALGORITHM={parameters["SHIFT_ALGORITHM"]}',
           f'-GNORM_ALGORITHM={parameters["NORM_ALGORITHM"]}',
           f'-GMOVE2D_ALGORITHM={parameters["MOVE2D_ALGORITHM"]}',
           f'-GCRC_ALGORITHM={parameters["CRC_ALGORITHM"]}',
           f'-GBITCNT_ALGORITHM={parameters["BITCNT_ALGORITHM"]}',
           '--Mdir', str(executable_dir), '-o', 'tvs1_sim', '-CFLAGS', '-O2 -std=c++17']
    cmd += [str(p) for p in sorted(all_sources(ROOT))]
    cmd += [str(ROOT / 'tb/tb_tvs1.cpp')]
    with (executable_dir / 'build.log').open('w') as log:
        subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    exe=executable_dir/'tvs1_sim'
    stamp={'sources':model_sources(),'parameters':parameters,
           'command':cmd,'verilator':subprocess.check_output(['verilator','--version'],text=True).strip(),
           'executable_sha256':digest(exe)}
    (executable_dir/'build-manifest.json').write_text(json.dumps(stamp,indent=2)+'\n')
    return exe


def first_difference(actual, expected):
    for offset, (got, wanted) in enumerate(zip(actual, expected)):
        if got != wanted:
            return offset
    return min(len(actual), len(expected)) if len(actual) != len(expected) else None


def words(packet):
    return [f'{int.from_bytes(packet[i:i+4], "little"):08x}' for i in range(0, len(packet), 4)]


def run_case(case, executable, output_dir, samples, timeout, clk_mhz):
    started = time.monotonic()
    for path, expected_hash in case.get('inventory_sha256', {}).items():
        if digest(Path(path)) != expected_hash:
            raise ValueError(f"{case['name']}: external file changed since inventory: {path}")
    name = case['name']
    directory = output_dir / name
    directory.mkdir(parents=True, exist_ok=True)
    # Reusing a case directory must not present an earlier failure's replay
    # as evidence for this run. Remove only files generated by this runner;
    # keep unrelated notes and never touch the external suite inputs.
    for filename in ('actual.bin', 'run.log', 'result.json', 'sample-input.bin',
                     'diagnostic.bin', 'diagnostic.jsonl', 'diagnostic.log',
                     'diagnostic-input.bin'):
        (directory / filename).unlink(missing_ok=True)
    inp = case['input'].read_bytes() if case['input'] else b''
    reference = case['reference'].read_bytes()
    indices = sample_indices(case['input_packets'], samples)
    packet = case['input_packet_bytes']
    output_packet = case['output_bytes_per_input']
    record_bytes = output_packet if case.get('schema') else 16
    sampled = bool(samples and len(indices) < case['input_packets'])
    if sampled:
        input_path = directory / 'sample-input.bin'
        input_path.write_bytes(b''.join(inp[i*packet:(i+1)*packet] for i in indices))
        expected = b''.join(reference[i*output_packet:(i+1)*output_packet] for i in indices)
    else:
        input_path = case['input']
        expected = reference
    actual_path = directory / 'actual.bin'
    count = len(indices)
    cmd = [str(executable), '--program', str(case['program']), '--output', str(actual_path),
           '--expected-bytes', str(len(expected)), '--max-cycles', str(max(2000000, count*100000)),
           '--idle-cycles', '1000000', '--clk-mhz', str(clk_mhz)]
    if input_path:
        cmd += ['--input', str(input_path)]
    result = {'case': name, 'coverage': 'sample' if sampled else 'full',
              'input_packets_requested': count, 'input_packets_tested': 0, 'input_packets_total': case['input_packets'],
              'output_records_expected': len(expected)//record_bytes if case['input'] else None,
              'output_records_tested': 0 if case['input'] else None,
              'comparison': 'byte_exact_unmasked',
              'output_bytes_expected': len(expected), 'extended_instructions': case['extended'],
              'program_sha256': digest(case['program']), 'input_sha256': digest(case['input']) if case['input'] else None,
              'reference_sha256': digest(case['reference']),
              'reference_profile': case.get('reference_profile', 't425a'),
              'manifest_sha256': case.get('manifest_sha256'), 'schema': case.get('schema'),
              'schema_sha256': case.get('schema_sha256'), 'actual_path': str(actual_path)}
    try:
        process = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        (directory / 'run.log').write_text(process.stdout + process.stderr)
        result['returncode'] = process.returncode
        try:
            result['simulation'] = json.loads(process.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pass
        actual = actual_path.read_bytes() if actual_path.exists() else b''
        result['output_bytes_actual'] = len(actual)
        result['output_records_tested'] = min(len(actual),len(expected))//record_bytes if case['input'] else None
        result['input_packets_tested'] = result.get('simulation',{}).get('input_bytes',0)//packet
        result['mismatched_output_records'] = sum(actual[i:i+record_bytes] != expected[i:i+record_bytes] for i in range(0,min(len(actual),len(expected))//record_bytes*record_bytes,record_bytes))
        result['missing_output_bytes'] = max(0,len(expected)-len(actual))
        result['extra_output_bytes'] = max(0,len(actual)-len(expected))
        result['mismatched_word_counts'] = {label:sum(actual[i:i+4] != expected[i:i+4] for i in range(lane*4,min(len(actual),len(expected))//16*16,16)) for lane,label in enumerate(('A','B','C','fourth'))} if case['input'] and not case.get('schema') else {}
        simulation = result.get('simulation',{})
        result['input_consumption_matches'] = simulation.get('input_bytes') == count*packet and simulation.get('program_bytes') == case['program'].stat().st_size
        difference = first_difference(actual, expected)
        result['status'] = ('pass' if not sampled else 'sample_pass') if process.returncode == 0 and difference is None and result['input_consumption_matches'] else 'fail'
        if difference is not None:
            result['first_difference_byte'] = difference
            group = difference // output_packet if case['input'] else 0
            original = indices[group] if group < len(indices) else None
            row_start = (difference // record_bytes) * record_bytes if case['input'] else 0
            row_end = row_start+record_bytes if case['input'] else len(expected)
            result['first_mismatch'] = {'input_index': original,
                'input_words': words(inp[original*packet:(original+1)*packet]) if original is not None else [],
                'variant': (difference % output_packet)//record_bytes if case['input'] else None,
                'expected_words': words(expected[row_start:row_end]),
                'actual_words': words(actual[row_start:row_end]),
                'fourth_word': 'workspace_W0' if name == 'postnormsn' else ('testerr_no_error' if case['input'] else 'special_ALT_output')}
            if case.get('schema'):
                schema = case['schema']
                result['first_mismatch']['fields'] = {
                    'input': describe(inp[original*packet:(original+1)*packet], schema['input_fields']) if original is not None else {},
                    'expected': describe(expected[row_start:row_end], schema['output_fields']),
                    'actual': describe(actual[row_start:row_end], schema['output_fields'])}
                result['first_mismatch'].pop('fourth_word', None)
        if result['status'] == 'fail':
            # A single packet replay provides a bounded diagnostic trace, never acceptance.
            mismatch = result.get('first_mismatch', {})
            original = mismatch.get('input_index')
            diag = [str(executable), '--program', str(case['program']), '--output', str(directory/'diagnostic.bin'),
                    '--expected-bytes', str(output_packet), '--max-cycles', '2000000',
                    '--idle-cycles', '1000000', '--clk-mhz', str(clk_mhz),
                    '--trace-out', str(directory/'diagnostic.jsonl'), '--max-trace', '4096']
            if case['input']:
                original = original if original is not None else (indices[0] if indices else 0)
                single = directory/'diagnostic-input.bin'
                single.write_bytes(inp[original*packet:(original+1)*packet])
                diag += ['--input', str(single)]
            try:
                diagnostic = subprocess.run(diag, capture_output=True, text=True, timeout=min(timeout,60))
                (directory/'diagnostic.log').write_text(diagnostic.stdout+diagnostic.stderr)
                result['diagnostic_returncode'] = diagnostic.returncode
                result['diagnostic_trace'] = str(directory/'diagnostic.jsonl')
            except (subprocess.TimeoutExpired,OSError) as error:
                result['diagnostic_error'] = str(error)
    except subprocess.TimeoutExpired:
        result['status'] = 'timeout'
    except OSError as error:
        result.update(status='error', error=str(error))
    result['seconds'] = round(time.monotonic()-started,3)
    (directory/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def write_matrix(report, directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    lines = [f"# TVS1 {report.get('reference', 'T425A')} results", '',
             f"Device identity: {report.get('device_id', DEVICE_ID_T425_A)}. Revision: `{report['revision']}`; INCLUDE_T800_OPS=1, INCLUDE_T805_FPU={int(report.get('include_t805_fpu', False))}, SELF_TICK=0, ACCURATE_INSTRUCTION_TIMING={report['accurate_instruction_timing']}, MUL_ALGORITHM={model_parameters(mul_algorithm=report.get('mul_algorithm', 'serial'))['MUL_ALGORITHM']}, DIV_ALGORITHM={model_parameters(div_algorithm=report.get('div_algorithm', 'serial'))['DIV_ALGORITHM']}, SHIFT_ALGORITHM={int(report.get('shift_algorithm', 'serial') == 'barrel')}, NORM_ALGORITHM={int(report.get('norm_algorithm', 'serial') == 'parallel')}, BITCNT_ALGORITHM={int(report.get('bitcnt_algorithm', 'serial') == 'parallel')}, MOVE2D_ALGORITHM={int(report.get('move2d_algorithm', 't425') == 'fast')}, CRC_ALGORITHM={int(report.get('crc_algorithm', 'serial') == 'parallel')}, tick every {report['clk_mhz']} clocks.",
             '', 'Comparisons are byte-exact and unmasked; the simulator checks 10,000 quiet cycles after the expected response. Sample passes do not establish full coverage.', '',
             '| Test | Coverage | Inputs consumed / total | Output records compared / expected | Result | Mismatched records | First differing input |',
             '|---|---|---:|---:|---|---:|---:|']
    for row in report['results']:
        mismatch = row.get('first_mismatch',{}).get('input_index','')
        records = row.get('output_records_tested')
        records = str(records)+'/'+str(row.get('output_records_expected',records)) if records is not None else '40-byte ALT result'
        lines.append(f"| {row['case']} | {row['coverage']} | {row['input_packets_tested']}/{row['input_packets_total']} | {records} | {row['status']} | {row.get('mismatched_output_records','')} | {mismatch} |")
    (directory/'results.md').write_text('\n'.join(lines)+'\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tvs-dir',required=True,type=Path,help='external unpacked TVS root (contains one/ref/<reference>.cmd)')
    parser.add_argument('--reference', choices=('t425a', 't805g'), default='t425a')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'sim/build/tvs1')
    parser.add_argument('--cases',nargs='+',help='case names; default all selected manifest cases')
    parser.add_argument('--sample',type=int,default=0,help='input packets per case; 0 runs every packet')
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=3)
    parser.add_argument('--timeout',type=float,default=1200,help='wall seconds per case')
    parser.add_argument('--clk-mhz',type=int,default=20,help='processor clocks per external microsecond tick')
    parser.add_argument('--executable',type=Path,help='reuse an already built TVS1 simulator')
    parser.add_argument('--mul-algorithm', choices=('serial', 'booth', 'dsp'), default='serial',
                        help='multiply datapath selector; default serial')
    parser.add_argument('--div-algorithm', choices=('serial', 'two-bit', 'four-bit'), default='serial',
                        help='divide datapath selector; default serial')
    parser.add_argument('--crc-algorithm', choices=('serial', 'parallel'), default='serial',
                        help='CRC algorithm; default serial')
    parser.add_argument('--move2d-algorithm', choices=('t425', 'fast'), default='t425',
                        help='MOVE2D transfer algorithm; default t425')
    parser.add_argument('--bitcnt-algorithm', choices=('serial', 'parallel'), default='serial',
                        help='bit count datapath selector; default serial')
    parser.add_argument('--norm-algorithm', choices=('serial', 'parallel'), default='serial',
                        help='normalization datapath selector; default serial')
    parser.add_argument('--shift-algorithm', choices=('serial', 'barrel'), default='serial',
                        help='single/long shift datapath selector; default serial')
    parser.add_argument('--accurate-instruction-timing', type=int, choices=(0, 1),
                        default=0, help='instruction timing mode; default 0')
    parser.add_argument('--device-id', type=parse_device_id, default=DEVICE_ID_T425_A,
                        help='LDDEVID identity name or unsigned 32-bit value')
    parser.add_argument('--t805-fpu', action='store_true',
                        help='enable T805 floating-point instructions, state and CPU overlap; integer extensions already enabled')
    parser.add_argument('--list',action='store_true')
    args=parser.parse_args(argv)
    feature_options = {'include_t805_fpu': True} if args.t805_fpu else {}
    if args.sample<0 or args.timeout<=0 or args.clk_mhz<=0:
        parser.error('sample must be nonnegative; timeout and clk-mhz must be positive')
    try:
        cases=inventory(args.tvs_dir.resolve(), args.reference)
        if args.cases:
            missing=set(args.cases)-{c['name'] for c in cases}
            if missing:raise ValueError('unknown cases: '+', '.join(sorted(missing)))
            cases=[c for c in cases if c['name'] in args.cases]
        if args.list:
            for c in cases:print(c['name'],c['input_packets'],c['output_bytes'])
            return 0
        directory=args.output_dir.resolve()
        if directory.is_relative_to(args.tvs_dir.resolve()):
            raise ValueError('output directory must be outside the external suite')
        directory.mkdir(parents=True,exist_ok=True)
        invocation_start=time.monotonic()
        build_start=time.monotonic()
        exe=args.executable.resolve() if args.executable else build(build_directory(args.accurate_instruction_timing, args.mul_algorithm, args.div_algorithm, args.shift_algorithm, args.norm_algorithm, args.bitcnt_algorithm, args.move2d_algorithm, args.crc_algorithm, args.device_id, **feature_options),
                                                                            args.accurate_instruction_timing, args.mul_algorithm, args.div_algorithm, args.shift_algorithm, args.norm_algorithm, args.bitcnt_algorithm, args.move2d_algorithm, args.crc_algorithm, args.device_id, **feature_options)
        build_seconds=time.monotonic()-build_start
        if not exe.is_file():raise ValueError('missing simulator executable '+str(exe))
        stamp=verify_executable(exe, args.accurate_instruction_timing, args.mul_algorithm, args.div_algorithm, args.shift_algorithm, args.norm_algorithm, args.bitcnt_algorithm, args.move2d_algorithm, args.crc_algorithm, args.device_id, **feature_options)
        report={'suite':'TVS1','reference':args.reference.upper(),'suite_directory':str(args.tvs_dir.resolve()),
                'manifest_sha256':digest(args.tvs_dir.resolve()/f'one/ref/{args.reference}.cmd'),
                'revision':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                'source_dirty':bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=all','--','rtl','tb','scripts'],cwd=ROOT)),
                'source_sha256':report_sources(),
                'device_id':args.device_id,
                'include_t805_fpu':args.t805_fpu,
                'accurate_instruction_timing':args.accurate_instruction_timing,
                'mul_algorithm':args.mul_algorithm,
                'div_algorithm':args.div_algorithm,
                'shift_algorithm':args.shift_algorithm,
                'norm_algorithm':args.norm_algorithm,
                'bitcnt_algorithm':args.bitcnt_algorithm,
                'move2d_algorithm':args.move2d_algorithm,
                'crc_algorithm':args.crc_algorithm,
                'build_seconds':round(build_seconds,3),'reused_executable':bool(args.executable),
                'build_manifest':stamp,'executable_sha256':digest(exe),'clk_mhz':args.clk_mhz,'results':[]}
        configuration = {'reference': args.reference, 'manifest_sha256': report['manifest_sha256'],
                         'parameters': stamp['parameters'], 'clk_mhz': args.clk_mhz,
                         'sample': args.sample, 'cases': [c['name'] for c in cases]}
        report['configuration_sha256'] = hashlib.sha256(
            json.dumps(configuration, sort_keys=True).encode()).hexdigest()
        run_start=time.monotonic()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures=[pool.submit(run_case,c,exe,directory,args.sample,args.timeout,args.clk_mhz) for c in cases]
            for future in as_completed(futures):
                row=future.result();report['results'].append(row)
                report['results'].sort(key=lambda r:r['case'])
                write_matrix(report,directory)
                print(f"{row['case']}: {row['status']} ({row['input_packets_tested']}/{row['input_packets_total']} inputs, {row['seconds']} s)",flush=True)
        report['run_seconds']=round(time.monotonic()-run_start,3)
        report['total_seconds']=round(time.monotonic()-invocation_start,3)
        write_matrix(report,directory)
        print('Matrix: '+str(directory/'results.md'))
        return int(any(r['status'] not in ('pass','sample_pass') for r in report['results']))
    except (OSError,ValueError,subprocess.CalledProcessError) as error:
        print('TVS1 failed: '+str(error),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
