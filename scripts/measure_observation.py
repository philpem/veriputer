#!/usr/bin/env python3
"""Measure generic Yosys resources for an immutable RTL input snapshot."""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import time


def integer(value):
    return value if isinstance(value,int) else int(value,2)


def inventory(design, top):
    modules=design['modules']; cells=Counter(); memories=[]; seq_bits=0
    assert not any(m.get('memories') for m in modules.values()), 'expected collected memory cells'
    def visit(name,path):
        nonlocal seq_bits
        for instance,cell in modules[name]['cells'].items():
            kind=cell['type']; location=path+'/'+instance
            if kind in modules:
                visit(kind,location)
                continue
            cells[kind]+=1
            if kind in ('$mem_v2','$mem'):
                p=cell['parameters']; width=integer(p['WIDTH']); size=integer(p['SIZE'])
                memories.append(dict(path=location,type=kind,width=width,words=size,bits=width*size))
            if re.match(r'^\$_(?:FF_|DFF|SDFF|ADFF|ALDFF|DLATCH|SR)',kind):
                seq_bits+=len(cell['connections']['Q'])
            elif kind in ('$ff','$dff','$dffe','$dffsr','$dffsre','$adff','$adffe','$sdff','$sdffe','$sdffce','$aldff','$aldffe','$dlatch','$dlatchsr','$adlatch','$sr'):
                seq_bits+=len(cell['connections']['Q'])
            elif 'Q' in cell.get('connections', {}):
                raise ValueError(f'Unclassified Q-output cell at {location}: {kind}')
    visit(top,top)
    return dict(total_generic_leaf_cells=sum(cells.values()),cells_by_type=dict(sorted(cells.items())),
                sequential_bits=seq_bits,inferred_memories=memories,
                inferred_memory_bits=sum(m['bits'] for m in memories),
                inferred_memory_count=len(memories))



def quoted(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source-root',type=Path,required=True,
                    help='repository whose current production RTL is snapshotted')
    ap.add_argument('--output',type=Path,required=True,
                    help='new output directory; an existing measurement is never overwritten')
    ap.add_argument('--profile',choices=('integer','fpu'),required=True)
    ap.add_argument('--top',choices=('t425_hw','t425_top'),default='t425_hw')
    ap.add_argument('--observation',choices=('default','on','off'),default='default',
                    help='top supports on/off; production hw supports default or fixed off')
    ap.add_argument('--yosys',default='yosys')
    args=ap.parse_args();root=args.source_root.resolve();out=args.output.resolve()
    if args.top=='t425_hw' and args.observation=='on':
        ap.error('production t425_hw deliberately omits observations; use --top t425_top --observation on')
    inventory_path=root/'scripts/rtl_sources.py'
    spec=importlib.util.spec_from_file_location('measurement_rtl_sources',inventory_path)
    inventory_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(inventory_module)
    sources=inventory_module.sources_for(args.top,root)
    paths=list(dict.fromkeys([*sources,*(root/p for p in inventory_module.HEADERS),inventory_path]))
    parameters={'INCLUDE_T800_OPS':1,'INCLUDE_T805_FPU':1} if args.profile=='fpu' else {}
    if args.observation!='default':
        if args.top=='t425_top':
            if 'ENABLE_OBSERVATION' not in (root/'rtl/t425/wrappers/t425_top.v').read_text():
                ap.error('this source revision has no ENABLE_OBSERVATION parameter')
            parameters['ENABLE_OBSERVATION']=int(args.observation=='on')
        elif not re.search(r'\.ENABLE_OBSERVATION\s*\(\s*0\s*\)',
                           (root/'rtl/t425/wrappers/t425_hw.v').read_text()):
            ap.error('requested off mode requires production t425_hw to bind ENABLE_OBSERVATION(0)')
    if out.exists():
        ap.error('output directory already exists; choose a fresh directory')
    out.mkdir(parents=True)
    snapshot=out/'input';hashes={}
    for path in paths:
        relative=path.relative_to(root);data=path.read_bytes()
        hashes[str(relative)]=hashlib.sha256(data).hexdigest()
        dest=snapshot/relative;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
    (out/'source-hashes.json').write_text(json.dumps(hashes,indent=2)+'\n')
    relative_sources=[p.relative_to(root) for p in sources]
    (out/'sources.json').write_text(json.dumps([str(p) for p in relative_sources],indent=2)+'\n')
    # Yosys preserves quotes on -I tokens; use a fixed relative include path
    # from the output directory so source/output paths may still contain spaces.
    lines=['read_verilog -Iinput/rtl/t425 '+
           ' '.join(quoted(snapshot/p) for p in relative_sources)]
    if parameters:
        lines.append('chparam '+' '.join(f'-set {k} {v}' for k,v in parameters.items())+' '+args.top)
    # Stop labels are exclusive: begin:fine retains collected inferred memories.
    # Statistics insert no logic transformation between the standard synth stages.
    lines += [f'hierarchy -check -top {args.top}','proc','opt',
              f'synth -top {args.top} -run begin:fine','stat -width',
              'write_json '+quoted(out/'pre-memory-map.json'),
              f'synth -top {args.top} -run fine:check','check -assert',
              'select -assert-none t:*latch* t:*LATCH*','stat -width',
              'write_json '+quoted(out/'mapped.json')]
    script=out/'synthesis.ys';script.write_text('\n'.join(lines)+'\n')
    version=subprocess.check_output([args.yosys,'-V'],text=True).strip()
    command=[args.yosys,'-T','-s',str(script)]
    start=time.monotonic()
    with (out/'yosys.log').open('w') as log:
        result=subprocess.run(command,cwd=out,stdout=log,stderr=subprocess.STDOUT)
    summary=dict(schema_version=1,profile=args.profile,top=args.top,
                 observation_mode=args.observation,parameters=parameters,tool=version,
                 command=command,wall_seconds=round(time.monotonic()-start,3),
                 exit_code=result.returncode,source_sha256=hashes,
                 measurement_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                 synthesis_script_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
                 interpretation='Hierarchy-weighted generic cells and sequential bits; inferred memories before mapping. No FPGA LUT, placement, area or fmax claim.')
    if result.returncode==0:
        for stage,filename in [('pre_memory_map','pre-memory-map.json'),('mapped','mapped.json')]:
            summary[stage]=inventory(json.loads((out/filename).read_text()),args.top)
    (out/'results.json').write_text(json.dumps(summary,indent=2)+'\n')
    if result.returncode:
        raise SystemExit(result.returncode)
    print(json.dumps({k:summary[k] for k in ('profile','top','observation_mode','parameters','tool','wall_seconds')},indent=2))
    for stage in ('pre_memory_map','mapped'):
        print(stage,{k:summary[stage][k] for k in ('total_generic_leaf_cells','sequential_bits','inferred_memory_count','inferred_memory_bits')})

if __name__=='__main__':
    main()
