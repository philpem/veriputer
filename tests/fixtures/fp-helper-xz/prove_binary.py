#!/usr/bin/env python3
"""Manually prove the current FPU helpers' binary equivalence with Yosys.

Extracts the actual RTL helpers and independent legacy references. The range
proof covers every significand64/exponent32/sign bit with sign position31or63;
the jam proof covers every value128 and signed15-bit shift. These are two-state
combinational helper proofs, not X/Z, caller, lifecycle or whole-FPU proofs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SIGNATURES = {
    'outside_integer': ('', 'input[63:0]sig;inputintegerexp2;'
                        'inputnegative;inputintegersign_position;'),
    'reference_range': ('', 'input[63:0]sig;inputintegerexp2;'
                        'inputnegative;inputintegersign_position;'),
    'shift_jam': ('[127:0]', 'input[127:0]value;inputsigned[14:0]amount;'),
    'reference_jam': ('[127:0]', 'input[127:0]value;inputsigned[14:0]amount;'),
}


def extract_function(text, name):
    """Extract one supported function, rejecting duplicates/signature drift."""
    # Mask comments without changing offsets, so a comment mentioning a
    # Verilog keyword cannot silently change which source bytes are proved.
    masked = re.sub(r'/\*.*?\*/|//[^\n]*',
                    lambda match: re.sub(r'[^\n]', ' ', match[0]), text, flags=re.S)
    starts = list(re.finditer(r'\bfunction\s+(?:\[[^]\n]+\]\s*)?' +
                             re.escape(name) + r'\s*;', masked))
    if len(starts) != 1:
        raise ValueError(f'expected exactly one {name} function, got {len(starts)}')
    start = starts[0]
    end = re.search(r'\bendfunction\b', masked[start.end():])
    if end is None:
        raise ValueError(f'missing endfunction for {name}')
    finish = start.end() + end.end()
    body = masked[start.end():finish]
    if re.search(r'\bfunction\b', body):
        raise ValueError(f'unexpected nested function while extracting {name}')
    normalize = lambda value: re.sub(r'\s+', '', value)
    width, inputs = SIGNATURES[name]
    if normalize(start[0]) != 'function' + width + name + ';':
        raise ValueError(f'unsupported return signature for {name}')
    if normalize(''.join(re.findall(r'\binput\b[^;]+;', body))) != inputs:
        raise ValueError(f'unsupported input signature for {name}')
    return text[start.start():finish]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--yosys', default='yosys', help='Yosys executable')
    parser.add_argument('--timeout', type=int, default=60,
                        help='SAT timeout in seconds per helper (default: 60)')
    parser.add_argument('--verbose', action='store_true', help='print successful Yosys logs')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    yosys = shutil.which(args.yosys)
    if not yosys:
        parser.error('this optional manual proof requires yosys on PATH')
    sources = [ROOT / 'rtl/t805/fpu/t805_fp_convert.v',
               ROOT / 'rtl/t805/fpu/t805_fp_arith.v', HERE / 'reference.vh']
    captured = {path: path.read_bytes() for path in sources}
    text = {path: content.decode() for path, content in captured.items()}
    checks = (
        ('range', sources[0], 'outside_integer', 'reference_range',
         'input [63:0] sig, input signed [31:0] exp2, input negative, input wide',
         'sig, exp2, negative, wide ? 63 : 31'),
        ('jam', sources[1], 'shift_jam', 'reference_jam',
         'input [127:0] value, input signed [14:0] amount', 'value, amount'),
    )
    version = subprocess.run([yosys, '-V'], check=True, capture_output=True,
                             text=True, timeout=10).stdout.strip()
    print(version)
    # TemporaryDirectory honours TMPDIR and removes generated HDL and logs.
    with tempfile.TemporaryDirectory(prefix='fp-helper-binary-') as temporary:
        build = Path(temporary)
        for name, source, actual, reference, inputs, arguments in checks:
            top = 'fp_' + name + '_binary'
            miter = build / (name + '.v')
            miter.write_text('`default_nettype none\nmodule ' + top + '(' + inputs +
                             ', output equivalent);\n' +
                             extract_function(text[source], actual) + '\n' +
                             extract_function(text[sources[2]], reference) + '\n' +
                             'assign equivalent = (' + actual + '(' + arguments + ') == ' +
                             reference + '(' + arguments + '));\nendmodule\n')
            script = build / (name + '.ys')
            script.write_text('read_verilog -DSYNTHESIS ' + json.dumps(str(miter)) + '\n' +
                              'prep -top ' + top + ' -flatten\ncheck -assert\n' +
                              'sat -verify -prove equivalent 1 -show-inputs -show-outputs '
                              '-timeout ' + str(args.timeout) + '\n')
            result = subprocess.run([yosys, '-Q', '-T', '-s', str(script)],
                                    capture_output=True, text=True, timeout=args.timeout + 30)
            output = result.stdout + result.stderr
            if result.returncode or 'SAT proof finished - no model found: SUCCESS!' not in output:
                raise RuntimeError(f'{name} binary proof failed:\n{output}')
            if args.verbose:
                print(output, end='')
            print(f'binary {name} PASS (all helper inputs within stated binary domain)')
        if any(path.read_bytes() != captured[path] for path in sources):
            raise RuntimeError('RTL or reference inputs changed during the proof')
    for path, content in captured.items():
        print(f'checked {path.relative_to(ROOT)} sha256={hashlib.sha256(content).hexdigest()}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
