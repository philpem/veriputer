#!/usr/bin/env python3
"""Optional exhaustive binary leaf equivalence and mutant rejection. Requires Yosys."""
from common import finish, output_dir, parser, prepare, require, run, success


def main():
    p = parser(__doc__)
    p.add_argument('--yosys', default='yosys')
    args = p.parse_args()
    with output_dir(args.output_dir) as out:
        raw, result = prepare(out)
        result['proofs'] = {}
        for name in ('dispatch', 'round'):
            for variant in ('miter', 'mutant'):
                top = name+'_'+variant
                script = ('read_verilog -DSYNTHESIS '+top+'.v\nprep -top '+top+' -flatten\ncheck -assert\nsat -verify -prove equivalent 1 -show-inputs -show-outputs -timeout 60\n')
                (out/(top+'.ys')).write_text(script)
                proof = run([args.yosys, '-s', top+'.ys'], out, top+'.log')
                if variant == 'miter':
                    success(proof)
                    require('SUCCESS!' in proof.stdout, 'Missing completed SAT proof marker')
                else:
                    require(proof.returncode != 0 and 'ERROR: Called with -verify and proof did fail!' in proof.stdout, 'Mutant was not rejected by completed SAT proof')
                result['proofs'][top] = 'PASS' if variant == 'miter' else 'COUNTEREXAMPLE'
        result['scope'] = 'All binary aligned A128/B128, signA/B, round2, signed exponentA/B15 (Dispatch); all work128, precision, mode2, sign (round). SYNTHESIS hardware view. Combinational leaves, not sequential FPU equivalence.'
        finish(raw, result, out)


if __name__ == '__main__':
    main()
