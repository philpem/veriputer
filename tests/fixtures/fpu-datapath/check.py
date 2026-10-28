#!/usr/bin/env python3
"""Optional directed four-state leaf regression. Requires Icarus Verilog/vvp."""
import re
from common import HERE, finish, output_dir, parser, prepare, require, run, success


def main():
    p = parser(__doc__)
    p.add_argument('--iverilog', default='iverilog')
    p.add_argument('--vvp', default='vvp')
    args = p.parse_args()
    with output_dir(args.output_dir) as out:
        raw, result = prepare(out)
        # Preprocess the actual helper without its simulation guard for the
        # negative control; the positive module retains its actual fallback.
        success(run([args.iverilog, '-g2005', '-E', '-DSYNTHESIS', '-o', 'round_hardware.v', 'round_miter.v'], out, 'preprocess.log'))
        hardware = (out/'round_hardware.v').read_text()
        require('round_increment_simulation' not in hardware, 'Simulation helper leaked into hardware view')
        (out/'round_unguarded.v').write_text(hardware.replace('module round_miter', 'module round_unguarded'))
        result['checks'] = {}
        for name in ('dispatch', 'round'):
            files = [name+'_miter.v', name+'_mutant.v']
            if name == 'round':
                files.append('round_unguarded.v')
            success(run([args.iverilog, '-g2005', '-s', name+'_four_state', '-o', name+'.out', *files, HERE/(name+'_tb.v')], out, name+'-compile.log'))
            simulation = run([args.vvp, name+'.out'], out, name+'-simulation.log')
            success(simulation)
            prefix = 'Dispatch' if name == 'dispatch' else 'round'
            match = re.search(prefix + r' four-state PASS vectors=(\d+) binary=(\d+) unknown=(\d+) (?:mutation_mismatches|mutant)=(\d+)(?: unguarded=(\d+))?', simulation.stdout)
            require(match is not None, 'Missing simulation completion marker')
            counts = [int(x) for x in match.groups() if x is not None]
            require(all(x > 0 for x in counts) and counts[0] == counts[1]+counts[2], 'Vacuous/inconsistent simulation counts')
            result['checks'][name] = dict(zip(['vectors', 'binary', 'unknown', 'mutant_mismatches', 'unguarded_mismatches'], counts))
        result['scope'] = 'Directed case-equality X/Z checks of selected combinational leaves; not exhaustive four-state or sequential FPU equivalence.'
        finish(raw, result, out)


if __name__ == '__main__':
    main()
