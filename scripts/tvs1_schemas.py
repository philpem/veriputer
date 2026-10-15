"""Original TVS1 FP wire schemas, reviewed against the external boot programs.

The standard loop receives at W4 and transmits from W4. W4..W7 are
integer A/B/C and TESTERR, W8 onward contains FP stack slots; FTESTERR
lands at W11 (single) or W14 (double). Memory tests extend this with a
four-word memory area at W12/W16. Double packets include W15 unchanged.
Conversion programs use compact value + FTESTERR records. Sizes below
come from the loop's LDC/BCNT/IN and LDC/BCNT/OUT sequences, not file ratios.
No external program or vector bytes are stored here.
"""
import re

# Input file names are part of the suite's reviewed packet protocol.
INPUT_BYTES = {
    'fpu_1sn.bin': 32, 'fpu_2sn.bin': 32,
    'fpu_1db.bin': 48, 'fpu_2db.bin': 48,
    'fpum1sn.bin': 48, 'fpum2sn.bin': 48, 'fpumisn.bin': 48,
    'fpum1db.bin': 64, 'fpum2db.bin': 64, 'fpumidb.bin': 64,
    'fpu_i32.bin': 4, 'fpu_i64.bin': 8,
    'fpu_r32.bin': 4, 'fpu_r64.bin': 8,
}
FAMILIES = frozenset('fpadd fpdiv fpeq fpgt fpmul fpordered fprem fprev fpsub '
    'fpchkerr fpdup fpint fpldzerodb fpldzerosn fpnan fpnotfinite fprtoi32 '
    'fptesterr fpuabs fpuchki32 fpuchki64 fpuclrerr fpudivby2 fpuexpdec32 '
    'fpuexpinc32 fpumulby2 fpurm fpurn fpurp fpurz fpuseterr fpusqrt '
    'fpur64tor32 fpur32tor64 fpunoround fpldnldb fpldnlsn fpstnldb '
    'fpstnlsn fpstnli32 fpb32tor64 fpi32tor64 fpi32tor32 fpldnldbi '
    'fpldnlsni fpldnladddb fpldnladdsn fpldnlmuldb fpldnlmulsn'.split())


def field(name, offset, size=4, kind='bits'):
    return {'name': name, 'offset': offset, 'bytes': size, 'kind': kind}


def fp_schema(name, input_name):
    """Return a reviewed schema or reject an unreviewed FP case explicitly."""
    if input_name not in INPUT_BYTES:
        raise ValueError(f'{name}: unreviewed FP input schema {input_name}')
    compact = re.fullmatch(r'([ir](?:32|64))to([ir](?:32|64))_(?:__|rn|rz|rp|rm)', name)
    if compact:
        source, target = compact.groups()
        if source[0] == target[0]:
            raise ValueError(f'{name}: unreviewed conversion schema')
        if input_name != 'fpu_' + source + '.bin':
            raise ValueError(f'{name}: input file differs from reviewed conversion source')
        size = int(target[1:]) // 8
        return {'id': 'tvs1-fp-conversion-v1', 'input_bytes': INPUT_BYTES[input_name],
                'output_bytes': size + 4,
                'input_fields': [field('operand', 0, int(source[1:])//8, source)],
                'output_fields': [field('result', 0, size, target), field('fp_no_error', size)]}
    match = re.fullmatch(r'(.+?)_(?:__|rn|rz|rp|rm)(sn|db)?', name)
    if not match or match[1] not in FAMILIES or not input_name.startswith(('fpu_', 'fpum')):
        raise ValueError(f'{name}: unreviewed FP case schema')
    double = input_name.endswith('db.bin')
    width = 8 if double else 4
    fields = [field(k, i*4) for i,k in enumerate(('A', 'B', 'C', 'cpu_no_error'))]
    fields += [field(k, 16+i*width, width, 'r64' if double else 'r32')
               for i,k in enumerate(('FA_slot', 'FB_slot', 'FC_slot'))]
    fields += [field('fp_no_error', 16+3*width)]
    if double:
        fields += [field('padding_W15', 44)]
    size = INPUT_BYTES[input_name]
    base = 48 if double else 32
    if size > base:
        fields += [field('memory_'+str(i), base+i*4) for i in range((size-base)//4)]
    output = [dict(f) for f in fields]
    if match[1] in ('fpur64tor32', 'fpunoround'):
        output[4:5] = [field('FA_slot', 16, 4, 'r32'), field('marker_W9', 20)]
    if match[1] == 'fpur32tor64':
        # Converted FA is at W12..W13; W8 retains its input bits.
        output += [field('converted_FA', 32, 8, 'r64'), field('zero_W14', 40), field('zero_W15', 44)]
    return {'id': 'tvs1-fp-stack-v1', 'input_bytes': size,
            'output_bytes': 48 if match[1] == 'fpur32tor64' else size,
            'input_fields': fields, 'output_fields': output}


def describe(data, fields):
    """Describe raw little-endian fields; preserve NaN payloads and signed zero."""
    result = {}
    for f in fields:
        chunk = data[f['offset']:f['offset']+f['bytes']]
        result[f['name']] = {'kind': f['kind'], 'bits': chunk[::-1].hex(),
                            'complete': len(chunk) == f['bytes']}
    return result


def validate_program(program, schema):
    """Fail closed if a changed FP program no longer has the reviewed wire loop."""
    from tools.tp_isa import decode_next
    if not program or program[0] != len(program)-1:
        raise ValueError('FP schema requires a reviewed single-block boot program')
    instructions = []
    position = 1
    try:
        while position < len(program):
            position, fn, operand = decode_next(program, position)
            instructions.append((fn, operand))
    except IndexError as error:
        raise ValueError('truncated FP boot instruction') from error
    for opcode, key in ((7, 'input_bytes'), (11, 'output_bytes')):
        sequences = [instructions[i-2:i] for i, value in enumerate(instructions)
                     if value == (15, opcode)]
        if sequences != [[(4, schema[key]//4), (15, 0x34)]]:
            raise ValueError(f'FP boot transport differs from reviewed {key} schema')
