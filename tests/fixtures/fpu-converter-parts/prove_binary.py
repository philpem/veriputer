#!/usr/bin/env python3
"""Optional Yosys positive-count helper equivalence and actual caller-bound proofs."""
import sys
sys.dont_write_bytecode = True
from common import finish, output_dir, parser, prepare, require, run, success


def main():
    p = parser(__doc__)
    p.add_argument('--yosys', default='yosys')
    args = p.parse_args()
    with output_dir(args.output_dir) as out:
        raw, result = prepare(out)
        result['proofs'] = {}
        for top in ('parts_miter', 'caller_miter', 'boundary_mutant', 'offset_mutant'):
            (out/(top+'.ys')).write_text('read_verilog -DSYNTHESIS '+top+'.v\nprep -top '+top+' -flatten\ncheck -assert\nsat -verify -prove equivalent 1 -show-inputs -show-outputs -timeout 60\n')
            proof = run([args.yosys, '-s', top+'.ys'], out, top+'.log')
            if top.endswith('miter'):
                success(proof)
                require('SUCCESS!' in proof.stdout, 'Missing completed SAT proof marker')
                result['proofs'][top] = 'PASS'
            else:
                require(proof.returncode != 0 and 'ERROR: Called with -verify and proof did fail!' in proof.stdout, 'Mutant did not produce completed SAT counterexample')
                result['proofs'][top] = 'COUNTEREXAMPLE'
        result['scope'] = 'Hardware-view full rounded64/guard/sticky equivalence for arbitrary value64 and all positive signed32 counts. Actual raw visible/shadow64/tag/op4 unpack yields exponent[-1074,972], excludesINT_MIN; first caller negation positive<=1074, second caller literal positive guard validated. No finite/normal assumption; no hardware claim for nonpositive calls or sequential/whole-converter equivalence.'
        finish(raw, result, out)


if __name__ == '__main__':
    main()
