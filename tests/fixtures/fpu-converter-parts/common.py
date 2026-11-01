"""Actual-source positive right-shift helper and caller-bound extraction."""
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
SOURCE = ROOT / 'rtl/t805/fpu/t805_fp_convert.v'

def require(ok, message):
    if not ok:
        raise ValueError(message)

def clean(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/', lambda m: ' ' * len(m[0]), text, flags=re.S)

def tokens(text):
    return re.sub(r'\s+', '', clean(text))

def one(pattern, text):
    matches = list(re.finditer(pattern, text, re.S))
    require(len(matches) == 1, 'Expected one source match: ' + pattern)
    return matches[0]

def extract(source):
    text = clean(source)
    text = text[text.index('module t805_fp_convert_datapath'):]
    helpers = []
    for name in ('right_shift_parts_simulation', 'right_shift_parts'):
        f = one(r'function\s*\[65:0\]\s+' + name + r'\s*;.*?\bendfunction\b', text)[0]
        require('input[63:0]value;inputintegeramount;' in tokens(f), 'Helper value/amount type changed')
        helpers.append(f)
    require('`ifndef SYNTHESIS' in helpers[1] and 'right_shift_parts_simulation(value,amount)' in tokens(helpers[1]), 'Missing simulation-only fallback')
    require(tokens(text).count('right_shift_parts(significand,shift_count)') == 1 and len(re.findall(r'\bright_shift_parts\s*\(', text)) == 2, 'Expected exactly two actual helper callers')
    first = one(r'else\s+if\s*\(\(op_i\s*==\s*Integral\s*\|\|\s*op_i\s*==\s*RoundCheck32\)\s*&&\s*exponent2\s*<\s*0\)\s*begin\s*shift_count\s*=\s*-exponent2\s*;\s*\{rounded,\s*guard_bit,\s*sticky_bit\}\s*=\s*right_shift_parts\(significand,\s*shift_count\)\s*;', text)
    one(r'if\s*\(pack_shift\s*>\s*0\)\s*begin\s*\{pack_rounded,\s*pack_guard,\s*pack_sticky\}\s*=\s*right_shift_parts\(pack_significand,\s*pack_shift\)\s*;', text)
    # The staged converter has a separate direct-IEEE integral fast path. Its
    # complete prepare control is frozen, including the first helper caller.
    context = one(r'\bdirect_result\s*=\s*source_double_i.*?(?=\{rounded,\s*guard_bit,\s*sticky_bit\}\s*=\s*right_shift_parts)', text)[0]
    require(tokens(context) == tokens((HERE/'prepare_context.vh').read_text()), 'First caller prepare control changed')
    # Actual declarations constrain the widths/signedness in the bound proof.
    for pattern in (r'reg\s+guard_bit\s*,\s*sticky_bit\s*,\s*inexact\s*,\s*increment\s*,\s*overflow\s*;', r'reg\s+signed\s*\[12:0\]\s+exponent2\s*,\s*source_fraction\s*,\s*source_bias\s*;', r'reg\s+signed\s*\[12:0\]\s+quantum\s*,\s*shift_count\s*,\s*rounded_exponent\s*;', r'reg\s*\[63:0\]\s*significand\s*,\s*rounded\s*,\s*packed_value\s*,\s*magnitude_mask\s*;', r'input\s+wire\s*\[63:0\]\s*a_i\s*,', r'input\s+wire\s*\[63:0\]\s*extended_data_i\s*,', r'input\s+wire\s*\[3:0\]\s*op_i\s*,', r'input\s+wire\s+source_double_i\s*,', r'input\s+wire\s+extended_i\s*,', r'reg\s*\[10:0\]\s*exponent_field\s*;', r'reg\s*\[63:0\]\s*fraction_mask\s*,\s*integer_value\s*,\s*packed_exponent\s*;'):
        one(pattern, text)
    sources = one(r'wire\s+numeric_double\s*=.*?;\s*wire\s*\[63:0\]\s*numeric_data\s*=.*?;', text)[0]
    unpack = one(r'source_fraction\s*=.*?(?=direct_result\s*=\s*source_double_i)', text)[0]
    constants = one(r'localparam\s*\[3:0\]\s*IntLoad\s*=.*?;', text)[0]
    require('Integral=4\'d2' in tokens(constants) and 'RoundCheck32=4\'d3' in tokens(constants), 'Operation identities changed')
    old = (HERE/'reference.vh').read_text()
    for a, b in [('significand', 'value'), ('shift_count', 'amount')]:
        old = re.sub(r'\b'+a+r'\b', b, old)
    helper = '`ifndef SYNTHESIS\n'+helpers[0]+'\n`endif\n'+helpers[1]
    parts = ('`default_nettype none\nmodule parts_miter(input wire [63:0] value,input wire signed [31:0] amount,output wire equivalent);\n'+helper+'\nreg [63:0] rounded;reg guard_bit,sticky_bit;integer i;\nalways @* begin\n'+old+'\nend\nwire [65:0] old_parts={rounded,guard_bit,sticky_bit};\nwire [65:0] new_parts=right_shift_parts(value,amount);\n// Hardware equivalence is claimed only for positive signed32 counts.\nassign equivalent=(amount<=0)||(old_parts==new_parts);\nendmodule\n')
    caller = ('`default_nettype none\nmodule caller_miter(input wire [63:0] a_i,extended_data_i,input wire source_double_i,extended_i,input wire [3:0] op_i,output wire equivalent);\n'+constants+'\n'+sources+'\nreg sign_value,nonfinite,nan_value;\nreg [10:0] exponent_field;reg [63:0] fraction_mask,significand;\nreg signed [12:0] exponent2,source_fraction,source_bias;\nalways @* begin\n'+unpack+'\nend\nwire bounded=(exponent2 >= -32\'sd1074)&&(exponent2 <= 32\'sd972);\nwire not_min=(exponent2 != -13\'sd4096);\nwire first_call=(op_i==Integral || op_i==RoundCheck32)&&(exponent2<0);\nwire positive_negation=!first_call||((-exponent2)>0 && (-exponent2)<=1074);\nassign equivalent=bounded&&not_min&&positive_negation;\nendmodule\n')
    return parts, caller


def self_checks(source):
    mutations = [source.replace('input [63:0] value;', 'input signed [63:0] value;', 1), source.replace('input integer amount;', 'input [31:0] amount;', 1), source.replace('if (pack_shift > 0) begin', 'if (pack_shift >= 0) begin', 1), source.replace('right_shift_parts(significand, shift_count)', 'right_shift_parts(rounded, shift_count)', 1), source.replace('shift_count = -exponent2;', 'shift_count = exponent2;', 1), source+'\nfunction [65:0] right_shift_parts; endfunction\n', source.replace('wire [63:0] numeric_data =', 'wire signed [63:0] numeric_data =', 1), source.replace('reg guard_bit, sticky_bit, inexact, increment, overflow;', 'reg [1:0] guard_bit, sticky_bit, inexact, increment, overflow;', 1), source.replace('reg signed [12:0] exponent2', 'reg [12:0] exponent2', 1), source.replace('reg signed [12:0] quantum', 'reg signed [10:0] quantum', 1)]
    for changed in mutations:
        require(changed != source, 'Parser negative anchor absent')
        try:
            extract(changed)
        except ValueError:
            continue
        raise ValueError('Parser/type/caller negative control accepted')
    return len(mutations)


def prepare(out):
    raw = SOURCE.read_bytes()
    source = raw.decode()
    parts, caller = extract(source)
    controls = self_checks(source)
    (out/'parts_miter.v').write_text(parts)
    (out/'caller_miter.v').write_text(caller)
    for name, anchor, replacement in [('boundary_mutant', "{64'd0, value[63], |value[62:0]}", "{64'd0, 1'b0, |value}"), ('offset_mutant', "shifted = {value, 2'b00};", "shifted = {1'b0, value, 1'b0};")]:
        require(parts.count(anchor) == 1, 'Mutation anchor changed: '+name)
        (out/(name+'.v')).write_text(parts.replace(anchor, replacement).replace('module parts_miter', 'module '+name))
    return raw, {'source': str(SOURCE.relative_to(ROOT)), 'source_sha256': hashlib.sha256(raw).hexdigest(), 'parser_negative_controls': controls, 'reference_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (HERE/'reference.vh', HERE/'caller_context.vh', HERE/'prepare_context.vh')}}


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
