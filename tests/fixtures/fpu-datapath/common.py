"""Actual-source extraction for optional, combinational FPU leaf checks."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / 'rtl/t805/fpu/t805_fp_arith.v'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def clean(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/', lambda m: ' ' * len(m[0]), text, flags=re.S)


def tokens(text):
    return re.sub(r'\s+', '', clean(text))


def one(pattern, text):
    found = list(re.finditer(pattern, text, re.S))
    require(len(found) == 1, 'Expected exactly one source match: ' + pattern)
    return found[0]


def extract(source):
    text = clean(source)
    decl = one(r'reg\s+\[127:0\]\s+dispatch_left\s*,\s*dispatch_right\s*;\s*reg\s+dispatch_subtract\s*;\s*wire\s+\[127:0\]\s+dispatch_result\s*=.*?;', text)[0]
    selection = one(r'if\s*\(sign_a_q\s*==\s*sign_b_q\)\s*begin\s*dispatch_left\s*=.*?(?=trial_remainder\s*=)', text)[0]
    arm = one(r'Dispatch\s*:\s*begin\s*state_q\s*<=\s*Pack\s*;\s*sign_q\s*<=\s*sign_a_q\s*\^\s*sign_b_q\s*;\s*case\s*\(op_q\)\s*0,\s*1\s*:\s*begin(.*?)\n\s*end\s*\n\s*2\s*:\s*begin', text)[1]
    writes = re.findall(r'\b(\w+)\s*<=', arm)
    require(sorted(writes) == sorted(['exp_q'] + ['work_q'] * 3 + ['sign_q'] * 3), 'Dispatch destinations changed')
    require(len(re.findall(r'work_q\s*<=\s*dispatch_result\s*;', arm)) == 3, 'Dispatch result binding changed')
    require(not re.search(r'\b(?:work_q|sign_q|exp_q)\s*(?:\[|=(?!=))', arm), 'Unexpected partial/blocking destination')
    for old, new in [('work_q', 'new_work'), ('sign_q', 'new_sign'), ('exp_q', 'new_exp')]:
        arm = re.sub(r'\b' + old + r'\b', new, arm)
        arm = re.sub(r'\b' + new + r'\s*<=', new + ' =', arm)
    # Validate the real caller, rather than proving a detached helper alone.
    binding = 'round_shift=double_q?3:32;rounded_sig=work_q>>round_shift;increment=round_increment(work_q,double_q,round_q,sign_q);rounded_sig=rounded_sig+{127\'d0,increment};'
    require(tokens(text).count(binding) == 1, 'Round precision/shift/caller binding changed')
    require(len(re.findall(r'\bround_increment\s*\(', text)) == 1, 'Extra round helper caller')
    funcs = []
    for name in ('round_increment_simulation', 'round_increment'):
        f = one(r'\bfunction\s+' + name + r'\s*;.*?\bendfunction\b', text)[0]
        signature = 'input[127:0]value;inputis_double;input[1:0]mode;inputnegative;'
        require(signature in tokens(f), 'Round helper signature changed')
        funcs.append(f)
    require('`ifndef SYNTHESIS' in funcs[1] and 'round_increment_simulation(value,is_double,mode,negative)' in tokens(funcs[1]), 'Missing round simulation guard')
    alignment = "aligned_a={72'd0,sig_a_q,3'd0};aligned_b={72'd0,sig_b_q,3'd0};if(exp_a_q<exp_b_q)aligned_a=shift_jam(aligned_a,exp_b_q-exp_a_q);elsealigned_b=shift_jam(aligned_b,exp_a_q-exp_b_q);"
    require(tokens(text).count(alignment) == 1, 'Dispatch alignment/caller binding changed')
    # Port declarations establish the signed widths used in this leaf proof.
    for pattern in (r'reg\s+\[127:0\]\s+aligned_a\s*,\s*aligned_b\s*,\s*rounded_sig\s*;', r'reg\s+signed\s*\[14:0\]\s*exp_a_q\s*,\s*exp_b_q\s*,\s*exp_q\s*;', r'reg\s+\[127:0\]\s*work_q\s*,\s*product_q\s*,\s*multiplicand_q\s*;', r'reg\s+\[1:0\]\s*round_q\s*;', r'reg\s+sign_a_q\s*,\s*sign_b_q\s*,\s*sign_q\s*;', r'reg\s+double_q\s*;'):
        one(pattern, text)
    ports = 'input wire [127:0] aligned_a,aligned_b,input wire sign_a_q,sign_b_q,input wire [1:0] round_q,input wire signed [14:0] exp_a_q,exp_b_q'
    d = ('`default_nettype none\nmodule dispatch_miter(' + ports + ',output wire equivalent);\n' + decl + '\nalways @* begin\n' + selection + '\nend\nreg [127:0] old_work,new_work;\nreg old_sign,new_sign;\nreg signed [14:0] old_exp,new_exp;\nalways @* begin\n' + (HERE/'dispatch_reference.vh').read_text() + '\nend\nalways @* begin\n' + arm + '\nend\nassign equivalent=(old_work==new_work)&&(old_sign==new_sign)&&(old_exp==new_exp);\nendmodule\n')
    legacy = re.sub(r'\bincrement\b', 'old_increment', (HERE/'round_reference.vh').read_text())
    r = ('`default_nettype none\nmodule round_miter(input wire [127:0] work_q,input wire double_q,input wire [1:0] round_q,input wire sign_q,output wire equivalent);\n`ifndef SYNTHESIS\n' + funcs[0] + '\n`endif\n' + funcs[1] + '\ninteger round_shift;\nreg [127:0] round_mask,discarded,rounded_sig;\nreg old_increment;\nalways @* begin\nround_shift=double_q?3:32;\n' + legacy + '\nend\nwire new_increment=round_increment(work_q,double_q,round_q,sign_q);\nassign equivalent=(old_increment==new_increment);\nendmodule\n')
    return d, r


def self_checks(source):
    mutations = [source.replace('round_increment(work_q, double_q, round_q, sign_q)', 'round_increment(aligned_a, double_q, round_q, sign_q)'), source.replace('round_shift = double_q ? 3 : 32;', 'round_shift = double_q ? 3 : 31;'), source.replace('work_q <= dispatch_result;', "work_q <= 128'd0;", 1), source + '\nfunction round_increment; endfunction\n', source.replace('reg [127:0] aligned_a, aligned_b, rounded_sig;', 'reg signed [127:0] aligned_a, aligned_b, rounded_sig;')]
    for changed in mutations:
        require(changed != source, 'Parser negative anchor absent')
        try:
            extract(changed)
        except ValueError:
            continue
        raise ValueError('Parser/source-binding negative control accepted')
    return len(mutations)


def prepare(out):
    raw = SOURCE.read_bytes()
    source = raw.decode()
    dispatch, rounding = extract(source)
    controls = self_checks(source)
    for name, body, anchor, replacement in [('dispatch', dispatch, "+ {127'd0, dispatch_subtract}", "+ 128'd0"), ('round', rounding, 'retained_odd = is_double ? value[3] : value[32];', 'retained_odd = is_double ? value[3] : value[31];')]:
        require(body.count(anchor) == 1, 'Mutation anchor changed: ' + name)
        (out/(name+'_miter.v')).write_text(body)
        (out/(name+'_mutant.v')).write_text(body.replace(anchor, replacement).replace('module '+name+'_miter', 'module '+name+'_mutant'))
    return raw, {'source': str(SOURCE.relative_to(ROOT)), 'source_sha256': hashlib.sha256(raw).hexdigest(), 'parser_negative_controls': controls, 'reference_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.glob('*_reference.vh')}}


def run(args, out, log):
    p = subprocess.run([str(a) for a in args], cwd=out, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    (out/log).write_text(p.stdout)
    return p


def success(p):
    require(p.returncode == 0, p.stdout[-6000:])


def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--output-dir', type=Path, help='Fresh artifact directory outside the repository; otherwise use TMPDIR')
    return p


@contextlib.contextmanager
def output_dir(requested):
    if requested is None:
        with tempfile.TemporaryDirectory(prefix='fpu-datapath-') as tmp:
            yield Path(tmp)
    else:
        path = requested.resolve()
        require(not path.is_relative_to(ROOT), 'Artifacts must be outside the repository')
        path.mkdir(parents=True, exist_ok=False)
        yield path


def finish(raw, result, out):
    require(SOURCE.read_bytes() == raw, 'RTL source changed during checks')
    result['source_unchanged'] = True
    (out/'results.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
