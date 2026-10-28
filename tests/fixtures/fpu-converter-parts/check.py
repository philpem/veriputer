#!/usr/bin/env python3
"""Optional converter-part directed X/Z and simulation-only invalid-call checks."""
import re
import sys
sys.dont_write_bytecode = True
from common import HERE, finish, output_dir, parser, prepare, require, run, success


def main():
    p = parser(__doc__)
    p.add_argument('--iverilog', default='iverilog')
    p.add_argument('--vvp', default='vvp')
    args = p.parse_args()
    with output_dir(args.output_dir) as out:
        raw, result = prepare(out)
        success(run([args.iverilog, '-g2005', '-E', '-DSYNTHESIS', '-o', 'parts_hardware.v', 'parts_miter.v'], out, 'preprocess.log'))
        hardware = (out/'parts_hardware.v').read_text()
        require('right_shift_parts_simulation' not in hardware, 'Simulation helper leaked into hardware')
        (out/'parts_unguarded.v').write_text(hardware.replace('module parts_miter', 'module parts_unguarded'))
        success(run([args.iverilog, '-g2005', '-s', 'four_state_tb', '-o', 'parts.out', 'parts_miter.v', 'boundary_mutant.v', 'offset_mutant.v', 'parts_unguarded.v', HERE/'tb.v'], out, 'compile.log'))
        simulation = run([args.vvp, 'parts.out'], out, 'simulation.log')
        success(simulation)
        match = re.search(r'converter parts XZ PASS vectors=(\d+) positive_binary=(\d+) nonpositive_sim=(\d+) unknown=(\d+) boundary=(\d+) offset=(\d+) unguarded=(\d+)', simulation.stdout)
        require(match is not None, 'Missing simulation completion marker')
        counts = list(map(int, match.groups()))
        require(all(v > 0 for v in counts) and counts[0] == sum(counts[1:4]), 'Vacuous/inconsistent directed checks')
        result['checks'] = dict(zip(['vectors', 'positive_binary', 'nonpositive_sim_only', 'unknown', 'boundary_mutant', 'offset_mutant', 'unguarded'], counts))
        result['scope'] = 'Directed case-equality checks including X/Z and nonpositive private calls through simulation fallback. Not exhaustive X/Z; no hardware equivalence claim for nonpositive counts.'
        finish(raw, result, out)


if __name__ == '__main__':
    main()
