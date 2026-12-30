#!/usr/bin/env python3
"""Qualify frozen T425 profiles using external TVS1 and exact ISPY maps."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import all_sources

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    'stock': dict(shift_algorithm='serial', norm_algorithm='serial',
                  bitcnt_algorithm='serial', move2d_algorithm='t425',
                  crc_algorithm='serial', mul_algorithm='serial', div_algorithm='serial'),
    'fast': dict(shift_algorithm='barrel', norm_algorithm='parallel',
                 bitcnt_algorithm='parallel', move2d_algorithm='fast',
                 crc_algorithm='parallel', mul_algorithm='dsp', div_algorithm='four-bit'),
}
EXPECTED = {
    'single': {0: ['HOST', '...', '...', '...']},
    'line': {0: ['HOST', '1:1', '...', '...'], 1: ['...', '0:1', '...', '...']},
    'ring': {0: ['HOST', '1:2', '1:1', '...'], 1: ['...', '0:2', '0:1', '...']},
    'ring3': {0: ['HOST', '1:2', '2:1', '...'],
              1: ['...', '2:2', '0:1', '...'], 2: ['...', '0:2', '1:1', '...']},
    'all': {0: ['HOST', '1:3', '1:2', '1:1'], 1: ['...', '0:3', '0:2', '0:1']},
}

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def parse_final_map(output):
    rows = {}
    for line in output.splitlines():
        if line.lstrip().startswith('#'):
            continue
        match = re.match(r'\s*(\d+)\s+(T425a-\s*\d+)\s+\S+\s+\d+\s+\[([^]]*)\]', line)
        if match:
            rows[int(match.group(1))] = {'part': re.sub(r'\s+', '', match.group(2)),
                                         'links': match.group(3).split()}
    return rows

def stop(process):
    if process is not None and process.poll() is None:
        process.kill()
        process.wait(timeout=10)

def run_one(topology, policy, delay, exe, check, directory, host_timeout, trace_limit, expected_executable_sha256=None):
    label=f'{topology}-{policy}-delay{delay}'
    dest=directory/label
    dest.mkdir()
    result={'experiment':label,'topology':topology,'timer_policy':policy,
            'tick_period':20 if policy=='external' else None,'link_delay':delay,
            'executable':str(exe),'executable_sha256':sha(exe),
            'host_timeout_seconds':host_timeout,'max_cycles':200000000,
            'expected_full':EXPECTED[topology],'complete_map':False,
            'harness_log':str(dest/'harness.log'),'check_log':str(dest/'check.log'),
            'link_trace':str(dest/'links.jsonl')}
    if expected_executable_sha256 is not None and sha(exe) != expected_executable_sha256:
        raise RuntimeError('ISPY executable changed after compilation')
    start=time.monotonic()
    check_digest=sha(check)
    harness=client=None
    with tempfile.TemporaryDirectory(prefix='ispy_timing_') as sockdir:
        sock=Path(sockdir)/'ispy.sock'
        cmd=[str(exe),'--socket',str(sock),'--entry','0x80000070','--steps','0',
             '--max-cycles','200000000','--timeout-secs','30',
             '--link-delay',str(delay),'--tick-period','20',
             '--link-trace-out',str(dest/'links.jsonl')]
        if trace_limit is not None:
            cmd+=['--max-link-events',str(trace_limit)]
        result['harness_command']=cmd
        with (dest/'harness.log').open('w') as hlog, (dest/'check.log').open('w') as clog:
            try:
                harness=subprocess.Popen(cmd,cwd=ROOT,stdout=hlog,stderr=subprocess.STDOUT)
                deadline=time.monotonic()+30
                ready=False
                while time.monotonic()<deadline:
                    lines=(dest/'harness.log').read_text(errors='replace').splitlines()
                    listen=next((line for line in lines if line.startswith('LISTEN ')),None)
                    if listen:
                        if listen.split(maxsplit=1)[1]!=str(sock):
                            raise RuntimeError('LISTEN socket does not match requested socket')
                        ready=True
                        break
                    if harness.poll() is not None:
                        raise RuntimeError('harness exited before LISTEN')
                    time.sleep(.02)
                if not ready:
                    raise RuntimeError('LISTEN readiness timeout')
                client=subprocess.Popen([str(check),'-x','-i'],cwd=ROOT,
                        env={**os.environ,'TRANSPUTER':str(sock)},stdin=subprocess.DEVNULL,
                        stdout=clog,stderr=subprocess.STDOUT)
                try:
                    client.wait(timeout=host_timeout)
                except subprocess.TimeoutExpired:
                    result['host_timeout']=True
                    stop(client)
                result['check_returncode']=client.returncode
                try:
                    harness.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    result['harness_shutdown_timeout']=True
                    stop(harness)
            except Exception as error:
                result['error']=f'{type(error).__name__}: {error}'
            finally:
                stop(client)
                stop(harness)
                result['harness_returncode']=harness.returncode if harness else None
                result.setdefault('check_returncode',client.returncode if client else None)
    output=(dest/'check.log').read_text(errors='replace')
    houtput=(dest/'harness.log').read_text(errors='replace')
    rows=parse_final_map(output)
    links={node:row['links'] for node,row in rows.items()}
    result['observed_map']=rows
    result['complete_map']=(links==EXPECTED[topology] and
        all('T425a' in row['part'] for row in rows.values()))
    result['pass']=(result['complete_map'] and result['check_returncode']==0 and
                    result['harness_returncode']==0 and not result.get('error') and
                    not result.get('host_timeout') and not result.get('harness_shutdown_timeout'))
    timing=next((line[len('TIMING '):] for line in houtput.splitlines() if line.startswith('TIMING ')),None)
    if timing:
        try:
            result['timing']=json.loads(timing)
        except ValueError:
            result['timing_parse_error']=True
    cycles=re.search(r'\((\d+) cycles,',houtput)
    result['cycles']=result.get('timing',{}).get('cycles',int(cycles.group(1)) if cycles else None)
    result['host_executable_unchanged']=(sha(check)==check_digest)
    result['pass'] &= result['host_executable_unchanged']
    result['executable_unchanged']=(sha(exe)==result['executable_sha256'])
    result['pass'] &= result['executable_unchanged']
    result['seconds']=round(time.monotonic()-start,3)
    (dest/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result

def profile_flags(name):
    flags = ['--accurate-instruction-timing', '1']
    for key, value in PROFILES[name].items():
        flags += ['--' + key.replace('_', '-'), value]
    return flags


def command(cmd, log):
    start = time.monotonic()
    with log.open('w') as output:
        process = subprocess.run(cmd, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    return process.returncode, round(time.monotonic() - start, 3)


def validate_tvs_report(tvs, expected_cases, expected_parameters, revision, sources, manifest_sha256):
    """Require complete distinct silicon cases and matching independently frozen evidence."""
    rows=tvs.get('results',[])
    names=[row.get('case') for row in rows]
    if (len(rows)!=54 or len(set(names))!=54 or set(names)!=set(expected_cases)
            or tvs.get('build_manifest',{}).get('parameters')!=expected_parameters
            or tvs.get('revision')!=revision or tvs.get('clk_mhz')!=20
            or tvs.get('manifest_sha256')!=manifest_sha256):
        return False
    actual_sources=tvs.get('source_sha256',{})
    if not actual_sources or any(sources.get(path)!=digest for path,digest in actual_sources.items()):
        return False
    # Missing expected build-source evidence is as invalid as altered evidence.
    build_sources=tvs.get('build_manifest',{}).get('sources',{})
    expected_build_sources={path:digest for path,digest in sources.items()
                           if path.startswith('rtl/') or path in
                           ('tb/tb_tvs1.cpp', 'scripts/rtl_sources.py', 'tools/device_ids.py')}
    if build_sources!=expected_build_sources:
        return False
    expected_report_sources={
        **expected_build_sources,
        'scripts/run_tvs1.py':sources['scripts/run_tvs1.py'],
        'scripts/tvs1_schemas.py':sources['scripts/tvs1_schemas.py'],
    }
    if actual_sources!=expected_report_sources:
        return False
    if sum(row.get('input_packets_tested',0) for row in rows)!=3179360:
        return False
    for row in rows:
        expected=expected_cases[row['case']]
        if (row.get('status')!='pass' or row.get('coverage')!='full'
                or row.get('input_packets_tested')!=expected['input_packets']
                or row.get('input_packets_total')!=expected['input_packets']):
            return False
        if any(row.get(key)!=expected[key] for key in
               ('program_sha256','input_sha256','reference_sha256')):
            return False
    return True


def write_report(report, directory):
    (directory/'results.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = ['# T425 release qualification', '',
             f"Scope: {report.get('scope', 'Qualification')}; acceptance: {report.get('pass', False)}.", '',
             'TVS requires full byte-exact comparison; ISPY requires exact maps and both process exits zero.',
             'ISPY CPU calibration for fast algorithms does not measure the processor clock.', '',
             '| Profile | TVS cases | TVS packets | TVS pass | Build seconds | Replay seconds |',
             '|---|---:|---:|---|---:|---:|']
    for entry in report['profiles']:
        tvs = entry.get('tvs', {})
        lines.append(f"| {entry['profile']} | {tvs.get('cases', 0)} | {tvs.get('packets', 0)} | {tvs.get('pass', False)} | {tvs.get('build_seconds', '')} | {tvs.get('run_seconds', '')} |")
    lines += ['', '| Profile | Topology | Exact map | Cycles | Wall seconds | Pass |',
              '|---|---|---|---:|---:|---|']
    for entry in report['profiles']:
        for row in sorted(entry.get('ispy', []), key=lambda x: x['topology']):
            lines.append(f"| {entry['profile']} | {row['topology']} | {row['complete_map']} | {row['cycles']} | {row['seconds']} | {row['pass']} |")
    (directory/'results.md').write_text('\n'.join(lines) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tvs-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, default=ROOT/'sim/build/release-qualification')
    parser.add_argument('--profiles', choices=tuple(PROFILES), nargs='+', default=list(PROFILES))
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=3)
    parser.add_argument('--tvs-only', action='store_true')
    parser.add_argument('--ispy-only', action='store_true')
    args = parser.parse_args()
    if args.tvs_only and args.ispy_only:
        parser.error('Choose at most one partial qualification mode')
    out = args.output_dir.resolve()
    if out.is_relative_to(args.tvs_dir.resolve()):
        parser.error('Output must remain outside external TVS')
    if (out/'results.json').exists() or any((out/name).exists() for name in args.profiles):
        parser.error('Use a fresh output directory; existing qualification results are never reused')
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    files = [*sorted(all_sources(ROOT)), *sorted((ROOT/'rtl/t425').glob('*.vh')),
             *sorted((ROOT/'tb').glob('tb_ispy*.cpp')), ROOT/'tb/tb_tvs1.cpp',
             ROOT/'tb/verilatorlink.c', ROOT/'tb/ispy_read_protocol.h',
             ROOT/'scripts/run_sim.py', ROOT/'scripts/run_tvs1.py', ROOT/'scripts/tvs1_schemas.py',
             ROOT/'scripts/rtl_sources.py', ROOT/'tools/device_ids.py', Path(__file__),
             *sorted((ROOT/'third_party/INMOS-ispy').glob('*.c')),
             *sorted((ROOT/'third_party/INMOS-ispy').glob('*.h'))]
    report = dict(revision=subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(),
                  source_sha256={str(p.relative_to(ROOT)): sha(p) for p in files},
                  source_dirty=bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=all','--','rtl','tb','scripts'], cwd=ROOT)),
                  environment=dict(platform=platform.platform(), python=platform.python_version(),
                                   cpu_count=os.cpu_count(), runner=os.environ.get('RUNNER_NAME'),
                                   actions_run_id=os.environ.get('GITHUB_RUN_ID')),
                  parameters=dict(INCLUDE_T800_OPS=1, INCLUDE_T805_FPU=0, INCLUDE_TEST_OPS=1, INT_RAM_WORDS=1024,
                                  ACCURATE_INSTRUCTION_TIMING=1, SELF_TICK=0, SYNC_TICK=0,
                                  tick_period=20, link_delay=0),
                  ispy_parameters=dict(INCLUDE_T800_OPS=0, INCLUDE_T805_FPU=0, INCLUDE_TEST_OPS=1, INT_RAM_WORDS=1024,
                                       SELF_TICK=0, SYNC_TICK=0, ACCURATE_INSTRUCTION_TIMING=1),
                  integration_exception='ISPY uses production wrappers with optional T800 integer group disabled; TVS enables it for instruction qualification.',
                  workers=args.workers, profiles=[], pass_=False)
    report['pass']=report.pop('pass_')
    report['partial']=bool(args.tvs_only or args.ispy_only)
    report['scope']='TVS only' if args.tvs_only else 'ISPY only' if args.ispy_only else 'Full TVS and ISPY'
    write_report(report,out)
    if not args.ispy_only:
        sys.path.insert(0,str(ROOT/'scripts'))
        import run_tvs1
        cases=run_tvs1.inventory(args.tvs_dir.resolve())
        suite_files={args.tvs_dir.resolve()/'one/ref/t425a.cmd'}
        for case in cases:
            suite_files.update(path for path in (case['program'],case['input'],case['reference']) if path is not None)
        report['suite_sha256']={str(path.relative_to(args.tvs_dir.resolve())):sha(path) for path in sorted(suite_files)}
        expected_cases={case['name']:dict(input_packets=case['input_packets'],
             program_sha256=sha(case['program']),input_sha256=sha(case['input']) if case['input'] else None,
             reference_sha256=sha(case['reference'])) for case in cases}
        report['expected_cases']=expected_cases
    check = out/'ispy_check'
    if not args.tvs_only:
        src=ROOT/'third_party/INMOS-ispy'
        rc, seconds = command(['gcc','-O2','-o',str(check),str(src/'check.c'),str(src/'cklib.c'),
                               str(ROOT/'tb/verilatorlink.c'),'-I'+str(src),
                               '-DDEFAULTLINK="/tmp/veriputer-ispy.sock"'], out/'build-check.log')
        report['check_build_seconds']=seconds
        if rc:
            report['error']='ISPY host build failed'
            write_report(report,out)
            return 1
        report['check_sha256']=sha(check)
    passed=True
    for profile in dict.fromkeys(args.profiles):
        destination=out/profile
        destination.mkdir(exist_ok=True)
        entry=dict(profile=profile, algorithms=PROFILES[profile], ispy=[])
        report['profiles'].append(entry)
        if not args.ispy_only:
            rc, seconds=command([sys.executable,str(ROOT/'scripts/run_tvs1.py'),
                '--tvs-dir',str(args.tvs_dir.resolve()),'--output-dir',str(destination/'tvs'),
                '--workers',str(args.workers),'--sample','0','--clk-mhz','20',
                *profile_flags(profile)],destination/'tvs.log')
            matrix=destination/'tvs/results.json'
            tvs=json.loads(matrix.read_text()) if matrix.is_file() else {}
            rows=tvs.get('results',[])
            expected_parameters=run_tvs1.model_parameters(1,**PROFILES[profile])
            provenance_ok=validate_tvs_report(tvs,expected_cases,expected_parameters,report['revision'],
                                             report['source_sha256'],report['suite_sha256']['one/ref/t425a.cmd'])
            ok=(rc==0 and provenance_ok)
            entry['tvs']=dict(pass_=ok, cases=len(rows), packets=sum(x.get('input_packets_tested',0) for x in rows),
                              build_seconds=tvs.get('build_seconds'),run_seconds=tvs.get('run_seconds'),
                              total_seconds=seconds,returncode=rc,provenance_matches=provenance_ok)
            entry['tvs']['pass']=entry['tvs'].pop('pass_')
            passed &= ok
            write_report(report,out)
        if not args.tvs_only:
            models=[]
            for topology in EXPECTED:
                cmd=[sys.executable,str(ROOT/'scripts/run_sim.py'),'--top','ispy_net',
                     '--topology',topology,'--ispy-timer','external','--build-only',*profile_flags(profile)]
                log=destination/f'build-{topology}.log'
                rc,seconds=command(cmd,log)
                if rc:
                    entry.setdefault('build_failures',[]).append(topology)
                    passed=False
                    continue
                executable=Path(log.read_text().strip().splitlines()[-1])
                if not executable.is_file():
                    raise RuntimeError('Build did not report simulator executable')
                stamp=dict(profile=profile, algorithms=PROFILES[profile], topology=topology,
                           parameters=report['ispy_parameters'], source_sha256=report['source_sha256'],
                           build_command=cmd, executable_sha256=sha(executable), build_seconds=seconds)
                (destination/f'build-{topology}.json').write_text(json.dumps(stamp,indent=2)+'\n')
                models.append((topology,executable,seconds,stamp['executable_sha256']))
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures={pool.submit(run_one,topology,'external',0,exe,check,destination,600,12000,exe_hash):seconds
                         for topology,exe,seconds,exe_hash in models}
                for future in as_completed(futures):
                    row=future.result()
                    row['build_seconds']=futures[future]
                    entry['ispy'].append(row)
                    passed &= row['pass']
                    write_report(report,out)
            passed &= len(entry['ispy'])==5
    if not args.tvs_only:
        report['host_executable_unchanged']=(sha(check)==report['check_sha256'])
        passed &= report['host_executable_unchanged']
    current_sources={str(path.relative_to(ROOT)):sha(path) for path in files}
    report['sources_unchanged']=(current_sources==report['source_sha256'])
    passed &= report['sources_unchanged']
    if not args.ispy_only:
        report['suite_unchanged']=(report['suite_sha256']=={str(path.relative_to(args.tvs_dir.resolve())):sha(path) for path in sorted(suite_files)})
        passed &= report['suite_unchanged']
    report['total_seconds']=round(time.monotonic()-started,3)
    report['pass']=bool(passed)
    report['partial']=bool(args.tvs_only or args.ispy_only)
    write_report(report,out)
    return int(not passed)


if __name__ == '__main__':
    sys.exit(main())
