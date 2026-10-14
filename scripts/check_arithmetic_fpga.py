#!/usr/bin/env python3
"""Compare standalone arithmetic FPGA mappings; no physical timing estimate."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import source_path
import argparse
import collections
import concurrent.futures
import hashlib
import json
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('sim/build/arithmetic-fpga'))
    parser.add_argument('--jobs', type=int, choices=(1, 2), default=2)
    parser.add_argument('--yosys', default='yosys')
    parser.add_argument('--timeout', type=int, default=300,
                        help='maximum seconds per mapping (default: 300)')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    root = Path(__file__).resolve().parents[1]
    if not (root / 'rtl/t425').is_dir():
        parser.error('run from the repository root or install in scripts/')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    source = out / 'source'
    source.mkdir(exist_ok=True)
    hashes = {}
    for name in ('t425_mul.v', 't425_div.v', 't425_longshift.v', 't425_norm.v', 't425_bitcnt.v', 't425_algorithms.vh'):
        data = (source_path(name, root) if name.endswith(".v") else root / "rtl/t425" / name).read_bytes()
        (source / name).write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    found = shutil.which(args.yosys)
    if found is None:
        parser.error(f'required synthesis tool missing: {args.yosys}')
    binary = Path(found).resolve()
    metadata = {
        'yosys_version': subprocess.check_output([str(binary), '-V'], text=True).strip(),
        'yosys_binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
        'source_sha256': hashes,
        'tracked_tree_dirty': bool(subprocess.check_output(
            ['git', 'status', '--porcelain', '--untracked-files=no'], cwd=root, text=True)),
        'git_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
        'limitations': 'Standalone mapped cell counts only. No placement, routing, device utilization, or physical fmax. External FF counts exclude DSP internal registers. LUT counts are cells, not occupied slices. ECP5 and xc7 carry cell counts are not directly comparable.',
    }

    def run(job):
        backend, unit, algorithm = job
        top = 't425_' + unit
        parameter = {'mul': 'MUL_ALGORITHM', 'div': 'DIV_ALGORITHM',
                     'longshift': 'SHIFT_ALGORITHM', 'norm': 'NORM_ALGORITHM',
                     'bitcnt': 'BITCNT_ALGORITHM'}[unit]
        stem = out / f'{backend}-{unit}-{algorithm}'
        quote = lambda path: '"' + str(path).replace('\\', '\\\\').replace('"', '\\"') + '"'
        synth = f'synth_xilinx -family xc7 -noiopad -top {top}' if backend == 'xc7' else f'synth_ecp5 -top {top}'
        script = f'read_verilog -I{quote(source)} {quote(source / (top + ".v"))}\nchparam -set {parameter} {algorithm} {top}\n{synth}\nwrite_json {quote(stem.with_suffix(".json"))}\nwrite_verilog -noattr {quote(stem.with_suffix(".v"))}\n'
        ys = stem.with_suffix('.ys')
        ys.write_text(script)
        with stem.with_suffix('.log').open('w') as log:
            subprocess.run([str(binary), '-Q', '-T', '-s', str(ys)], cwd=root, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=args.timeout)
        cells = json.loads(stem.with_suffix('.json').read_text())['modules'][top]['cells']
        counts = collections.Counter(cell['type'] for cell in cells.values())
        lut = sum(n for c, n in counts.items() if c.startswith('LUT'))
        ff = sum(n for c, n in counts.items() if c.startswith('FD') or c == 'TRELLIS_FF')
        dsp = sum(n for c, n in counts.items() if c in ('DSP48E1', 'MULT18X18D'))
        packing = [{ 'name': name, 'type': cell['type'], 'register_parameters': {k: v for k, v in cell.get('parameters', {}).items() if 'REG' in k}} for name, cell in cells.items() if cell['type'] in ('DSP48E1', 'MULT18X18D')]
        return {'backend': backend, 'unit': unit, 'algorithm': algorithm, 'lut_cells': lut, 'external_ff': ff, 'dsp': dsp, 'cell_counts': dict(counts), 'dsp_registers': packing, 'script': ys.name, 'log': stem.with_suffix('.log').name}

    jobs = [(b, u, a) for b in ('xc7', 'ecp5') for u, algorithms in (('mul', range(3)), ('div', range(3)), ('longshift', range(2)), ('norm', range(2)), ('bitcnt', range(2))) for a in algorithms]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(run, jobs))
    (out / 'report.json').write_text(json.dumps({'metadata': metadata, 'results': rows}, indent=2) + '\n')
    lines = ['# Standalone arithmetic FPGA mapping', '', metadata['yosys_version'], '', metadata['limitations'], '', '| Backend | Unit | Selector | LUT cells | External FF | DSP |', '|---|---|---:|---:|---:|---:|']
    for row in rows:
        lines.append('| {backend} | {unit} | {algorithm} | {lut_cells} | {external_ff} | {dsp} |'.format(**row))
    lines += ['', 'Multiplier selectors: 0 shift/add, 1 radix-4 Booth, 2 inferred DSP. Divider selectors: 0 one non-restoring step/clock, 1 two steps/clock, 2 four steps/clock. Long-shift selectors: 0 serial with word skip, 1 barrel. Normalizer selectors: 0 serial with word skip, 1 CLZ/barrel. Bit-count selectors: 0 serial, 1 balanced parallel.', '', 'JSON records source/tool hashes, full cell counts, and DSP register parameters. Each case preserves its synthesis script, log, mapped Verilog and JSON netlist. Input source snapshots are retained under source/.', '']
    (out / 'report.md').write_text('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
