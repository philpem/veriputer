#!/usr/bin/env python3
"""Manually check the FPU helpers' four-state compatibility with Icarus.

Uses the current RTL modules directly. Static legacy mathematical expressions
supply independent X/Z references; synthesis-preprocessed current modules
provide negative controls with the simulation fallbacks excluded. This is a
directed regression, not exhaustive four-state equivalence or whole-FPU proof.
"""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODULES = ('t805_fp_convert', 't805_fp_arith')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iverilog', default='iverilog', help='Icarus compiler executable')
    parser.add_argument('--vvp', default='vvp', help='Icarus runtime executable')
    parser.add_argument('--timeout', type=int, default=60,
                        help='timeout in seconds for each tool invocation (default: 60)')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    compiler = shutil.which(args.iverilog)
    runtime = shutil.which(args.vvp)
    if not compiler or not runtime:
        parser.error('this optional manual check requires both iverilog and vvp on PATH')
    sources = [ROOT / 'rtl/t805/fpu' / (name + '.v') for name in MODULES]
    checked_files = [*sources, HERE / 'reference.vh', HERE / 'tb.v']
    before = {path: digest(path) for path in checked_files}
    # TemporaryDirectory honours TMPDIR; no generated sources or executables
    # are written to the repository, and no persistent tool installation occurs.
    with tempfile.TemporaryDirectory(prefix='fp-helper-xz-') as temporary:
        build = Path(temporary)
        negative_sources = []
        for module, source in zip(MODULES, sources):
            negative = build / (module + '_unguarded.v')
            subprocess.run([compiler, '-g2005', '-E', '-DSYNTHESIS',
                            '-o', str(negative), str(source)],
                           check=True, timeout=args.timeout)
            text, count = re.subn(r'\bmodule\s+' + re.escape(module) + r'\b',
                                  'module ' + module + '_unguarded', negative.read_text())
            if count != 1:
                raise RuntimeError(f'expected one module declaration in {source}, got {count}')
            if module == 't805_fp_convert':
                text = re.sub(r'\bt805_fp_convert_datapath\b',
                              't805_fp_convert_datapath_unguarded', text)
            if module == 't805_fp_arith':
                text = re.sub(r'\bt805_fp_multiply_tile\b',
                              't805_fp_multiply_tile_unguarded', text)
            negative.write_text(text)
            negative_sources.append(negative)
        executable = build / 'check.vvp'
        subprocess.run([compiler, '-g2005', '-s', 'fp_helper_four_state',
                        '-I', str(HERE), '-o', str(executable),
                        str(HERE / 'tb.v'), *map(str, sources),
                        *map(str, negative_sources)], check=True, timeout=args.timeout)
        result = subprocess.run([runtime, str(executable)],
                                capture_output=True, text=True, timeout=args.timeout)
        if result.returncode:
            raise RuntimeError('four-state fixture failed:\n' + result.stdout + result.stderr)
        for helper in ('range', 'jam', 'leading128', 'leading64'):
            match = re.search(r'four-state ' + helper +
                              r' PASS vectors=(\d+) unguarded_mismatches=(\d+)', result.stdout)
            if not match or not all(int(value) > 0 for value in match.groups()):
                raise RuntimeError(f'missing non-vacuous {helper} completion: {result.stdout}')
        if before != {path: digest(path) for path in checked_files}:
            raise RuntimeError('RTL or fixture inputs changed during the check')
        print(result.stdout, end='')
    for path in sources:
        print(f'checked {path.relative_to(ROOT)} sha256={before[path]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
