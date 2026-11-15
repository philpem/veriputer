#!/usr/bin/env python3
"""Build and run the pinned TN27 occam workload without scratch-directory inputs."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://raw.githubusercontent.com/pahihu/t4/2f1bade58941c8e8f810a260d933b77714288bae/examples/damnedlies/dhrystone.occ'
SOURCE_SHA = '467341396d92e46c8780278291a4c4f7e23141eeecaff0d0bb42e5ad4252e9fa'
EXPECTED = [2, 5, 1, 7, 39, 9, 7, 1000, 17, 18, 65, 66]
OPTIONS = {'checked': [], 'range-off': ['-k'], 'checks-off': ['-u']}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def run(command, cwd, log):
    with log.open('w') as stream:
        subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, check=True)


def replace(text, old, new):
    if old not in text:
        raise ValueError('Template changed: ' + old[:100])
    return text.replace(old, new, 1)


def adapt(text):
    text = replace(text, 'PROC Dhrystone(CHAN OF INT32 In, Out)', 'PROC dhry ()')
    text = replace(text, '  -- Define constants', '''  [12]INT measurement :
  PLACE measurement AT (#20000 / 4) :
  [3400]INT layout.gap :
  PLACE layout.gap IN VECSPACE :
  -- Define constants''')
    start = text.index('      -- measure loop overhead')
    end = text.index('      SEQ i = 0 FOR Loops', text.index('      TIME ? StartTime', text.index('      NullTime :=', start)))
    text = text[:start] + '''      measurement[0] := 3
      SEQ i = 0 FOR Loops
        SKIP
      measurement[0] := 4
      measurement[0] := 1
''' + text[end:]
    start = text.index('      TIME ? EndTime', start)
    text = text[:start] + '''      measurement[0] := 2
      measurement[1] := IntGlob
      measurement[2] := INT BoolGlob
      measurement[3] := IntLoc1
      measurement[4] := IntLoc2
      measurement[5] := IntLoc3
      measurement[6] := Array1Glob[8]
      measurement[7] := Array2Glob[8][7]
      measurement[8] := Records[PtrGlb][IntComp]
      measurement[9] := Records[PtrGlbNext][IntComp]
      measurement[10] := INT Char1Glob
      measurement[11] := INT Char2Glob
      out := INT32 0
  :
  INT32 result :
  SEQ
    layout.gap[0] := 0
    layout.gap[3399] := 0
    P0(result, INT32 100)
:
'''
    return re.sub(r'^( *)(\[[^\n]+\]\s*(?:INT|BYTE)\s+(Records|String1Loc, String2Loc|NextRecTemp)\s*:)[^\n]*$',
                  lambda m: m[0] + ''.join('\n' + m[1] + 'PLACE ' + n.strip() + ' IN WORKSPACE :' for n in m[3].split(',')), text, flags=re.M)


def hardware(text):
    # Same computational body. Timing words are written only after both windows.
    text = replace(text, 'PROC dhry ()', 'PROC dhry.kernel ()')
    text = replace(text, '  [12]INT measurement :', '''  [4]INT timing :
  PLACE timing AT (#20030 / 4) :
  [12]INT measurement :''')
    text = replace(text, '      measurement[0] := 3', '      TIME ? StartTime')
    text = replace(text, '      measurement[0] := 4\n      measurement[0] := 1', '''      TIME ? EndTime
      NullTime := EndTime MINUS StartTime
      TIME ? StartTime''')
    text = replace(text, '      measurement[0] := 2', '''      TIME ? EndTime
      timing[0] := EndTime MINUS StartTime
      timing[1] := NullTime
      measurement[0] := 2''')
    text = replace(text, '    layout.gap[0] := 0', '''    measurement[11] := 0
    timing[0] := 0
    timing[1] := 0
    layout.gap[0] := 0''')
    return 'PROC dhry ()\n' + ''.join('  '+line+'\n' for line in text.splitlines()) + '''
  PRI PAR
    dhry.kernel ()
    SKIP
:
'''


def hardware_result(sample, manifest):
    """Validate a completed board capture; timer values are unsigned 1-us deltas."""
    if sample.get('checks') != EXPECTED:
        raise ValueError('Incomplete or incorrect hardware result')
    variant = sample['variant']
    expected_hash = manifest['variants']['hardware/' + variant]['files']['dhry.btl']
    if sample.get('binary_sha256') != expected_hash:
        raise ValueError('Hardware image does not match manifest')
    for name in ('board', 'processor', 'clock_mhz', 'external_memory', 'capture_method'):
        if not sample.get(name):
            raise ValueError('Missing hardware provenance: ' + name)
    body, null = sample['body_us'], sample['null_us']
    if not all(type(x) is int and 0 <= x < 2**31 for x in (body, null)) or body <= null:
        raise ValueError('Invalid or ambiguous timer interval')
    return dict(sample, net_us=body-null,
                dhrystones_per_s=manifest['iterations']*1e6/(body-null))


def prepare(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    original = out / 'original.occ'
    if args.source:
        if args.source.resolve() != original:
            shutil.copyfile(args.source, original)
    else:
        with urllib.request.urlopen(URL, timeout=60) as response:
            original.write_bytes(response.read())
    if sha(original) != SOURCE_SHA:
        raise ValueError('TN27 source hash mismatch')
    source = adapt(original.read_text())
    manifest = dict(schema=1, source_url=URL, original_sha256=SOURCE_SHA,
                    iterations=1000, expected=EXPECTED, variants={},
                    hardware_status='Prepared memory-result bundle; not yet run on A5000/T805',
                    adaptations=['fixed iteration count', 'separate null/body markers',
                                 'hot code/data in workspace; unused vector gap',
                                 'original array placements retained'],
                    compiler_environment={k: __import__('os').environ.get(k) for k in ('OCARG','ILINKARG','OCCONFARG','ICOLLECTARG','ISEARCH')})
    pgm = '''VAL k IS 1024 :
VAL m IS k * k :
NODE test.bed.p :
ARC hostlink :
NETWORK bare
  DO
    SET test.bed.p (type, memsize := "T414", 2 * m)
    CONNECT test.bed.p[link][0] TO HOST WITH hostlink
:
NODE application :
MAPPING
  DO
    MAP application ONTO test.bed.p
:
#USE "dhry.cah"
CONFIG
  PLACED PAR
    PROCESSOR application
      dhry ()
:
'''
    for kind in ('simulation', 'hardware'):
        for variant, flags in OPTIONS.items():
            work = out / kind / variant
            work.mkdir(parents=True, exist_ok=True)
            (work / 'dhry.occ').write_text(source if kind == 'simulation' else hardware(source))
            (work / 'dhry.pgm').write_text(pgm if kind == 'simulation' else
                pgm.replace(
                                '    MAP application',
                                '    SET test.bed.p (order.vs := -1)\n    MAP application'))
            (work / 'dhry.lah').write_text('dhry.tah\n#INCLUDE occama.lnk\n')
            for suffix in ('tah','cah','cfb','btl'):
                (work / ('dhry.' + suffix)).unlink(missing_ok=True)
            commands = [['oc','dhry','-ta',*flags,'-o','dhry.tah'],
                        ['ilink','-f','dhry.lah','-ta','-o','dhry.cah'],
                        ['occonf','dhry.pgm','-re','-o','dhry.cfb'],
                        ['icollect','dhry.cfb','-o','dhry.btl','-p','dhry.map'],
                        ['ilist','-t','dhry.cah','-o','listing.txt']]
            logs = []
            for index, command in enumerate(commands):
                log = work / f'build-{index}.log'
                run(command, work, log)
                logs.append(log.read_text())
            if not (work/'dhry.btl').exists() or any('Error-' in t for t in logs):
                raise RuntimeError('INMOS tools reported a build error: ' + str(work))
            app = (work/'dhry.map').read_text().split("process 'application'",1)[1].split('Parameter data',1)[0]
            ranges = [(int(a,16),int(b,16)) for a,b in re.findall(r'#([0-9A-Fa-f]{8})\s+#([0-9A-Fa-f]{8})', app.split('Vectorspace',1)[0])]
            if not ranges or any(not (b+40 <= 0x80000800 or a >= 0x80003170) for a,b in ranges):
                raise ValueError('Live application code/workspace overlaps placed arrays')
            manifest['variants'][kind + '/' + variant] = dict(commands=commands,
                application_map_ranges=ranges,
                files={p.name: sha(p) for p in work.iterdir() if p.is_file()})
    dump(out/'manifest.json', manifest)
    dump(out/'hardware-capture-template.json',dict(variant='checked',
        binary_sha256=manifest['variants']['hardware/checked']['files']['dhry.btl'],
        board='',processor='',clock_mhz=None,external_memory='',capture_method='',
        body_us=None,null_us=None,checks=[]))
    (out/'HARDWARE-README.md').write_text('''# A5000/T805 TN27 comparison bundle

Status: prepared for a future board run; no A5000 result is claimed.

1. Record the processor marking, actual clock, board/loader version, RAM timing,
   link settings and run date. Reset before every run. Retain `manifest.json`.
   Reset need not clear RAM: clear the result/timing area before launch, or
   observe the new run clear the final result word to zero before accepting 66.
2. Link-boot `hardware/checked/dhry.btl` using the board's established loader.
   Use the same file for the matching RTL run. There is no host I/O in either
   measured window. The kernel runs in the high branch of PRI PAR, using the
   processor's 1 us TIMER. Initialization and reporting are outside the windows.
3. After completion, read twelve little-endian 32-bit result words at
   0x80020000 and two unsigned elapsed TIMER words at 0x80020030/34. Confirm the
   entire expected vector in the manifest, not merely the first done marker.
   The final result word is 66. The board-specific loader/RAM reader is not
   provided here: verify that facility before attempting capture.
4. Fill `hardware-capture-template.json` with those checks, raw body/null
   microseconds and board provenance. Run `benchmark_tn27.py hardware-result
   --output BUNDLE --capture CAPTURE.json`. Keep each raw capture. Repeat at
   least five times per image and report every rate plus median and range.
5. Repeat with `range-off` (-K) and `checks-off` (-U), updating image hash and
   variant in the capture. These have different error-checking contracts.

The hardware image deliberately puts live application code/workspace above
the fixed arrays. This avoids overlap from the TIMER/priority wrapper but
changes code-memory placement from the hot-code simulation image. Compare
hardware images with `simulate --hardware-image`, not the hot-code scores.
The 4 KiB core RAM and original Array1/Array2 addresses are retained. Inspect
each compiler map and record external memory settings on the real board.
Raw loop and body times are retained; net = body - empty-loop time, following
TN27. This is historical occam Dhrystone, not C Dhrystone 2.1 DMIPS.
''')
    print(out/'manifest.json')


def driver(out):
    cpp = (ROOT/'tb/tb_cpu_boot.cpp').read_text()
    cpp = replace(cpp, 'uint64_t steps = 100,', 'uint64_t tick_period = 20, hardware_mode=0; uint64_t steps = 100,')
    cpp = replace(cpp, 'else if (option == "--max-cycles")', 'else if (option == "--tick-period") tick_period=number(value);\n            else if (option == "--max-cycles")')
    cpp = replace(cpp, 'else if (option == "--tick-period")', 'else if (option == "--hardware-mode") hardware_mode=number(value);\n            else if (option == "--tick-period")')
    cpp = replace(cpp, '        int result = 3;', '''        uint64_t begins[2]={}, ends[2]={}, pulses[2]={}, lows[2]={};
        uint64_t instructions=0, hash=1469598103934665603ull;
        uint32_t checks[12]={}, timing[2]={}; int window=-1; bool done=false;
        int result = 3;''')
    cpp = replace(cpp, '            const bool offer = link_boot', '''            cpu.tick_i=tick_period && cycles%tick_period==tick_period-1;
            const int old_window=window;
            const uint32_t hi=cpu.timer_hi_o, lo=cpu.timer_lo_o;
            if(old_window>=0) pulses[old_window]+=cpu.tick_i;
            const bool offer = link_boot''')
    cpp = replace(cpp, '            trace.sample_writes(cpu);', '''            if(old_window>=0) {
                if(uint32_t(cpu.timer_hi_o-hi)!=unsigned(cpu.tick_i)) throw std::runtime_error("high timer cadence");
                uint32_t delta=cpu.timer_lo_o-lo;
                if(delta>1 || (delta && !cpu.tick_i)) throw std::runtime_error("low timer cadence");
                lows[old_window]+=delta;
            }
            trace.sample_writes(cpu);
            if(cpu.wr_valid_o && (cpu.wr_addr_o==0x80020030u || cpu.wr_addr_o==0x80020034u))
                timing[(cpu.wr_addr_o-0x80020030u)/4]=cpu.wr_data_o;
            if(cpu.wr_valid_o && cpu.wr_addr_o>=0x80020000u && cpu.wr_addr_o<=0x8002002cu) {
                unsigned index=(cpu.wr_addr_o-0x80020000u)/4;
                if(index==0) {
                    if(cpu.wr_data_o==3) { window=0; begins[0]=cycles; }
                    if(cpu.wr_data_o==4) { ends[0]=cycles; window=-1; }
                    if(cpu.wr_data_o==1) { window=1; begins[1]=cycles; }
                    if(cpu.wr_data_o==2) { ends[1]=cycles; window=-1; }
                }
                checks[index]=cpu.wr_data_o;
                if(index==11 && cpu.wr_data_o==66) done=true;
            }
            if(window==1 && cpu.trace_valid_o) {
                ++instructions;
                for(uint32_t value : {cpu.trace_pc_o,uint32_t(cpu.trace_fn_o),cpu.trace_op_o,cpu.trace_a_o,cpu.trace_b_o,cpu.trace_c_o,cpu.trace_wptr_o})
                    { hash^=value; hash*=1099511628211ull; }
            }
            if(done) { result=0; break; }''')
    cpp = replace(cpp, '        cpu.final();', '''        std::printf("TN27 body=%llu null=%llu instructions=%llu hash=%llu checks=",(unsigned long long)(ends[1]-begins[1]),(unsigned long long)(ends[0]-begins[0]),(unsigned long long)instructions,(unsigned long long)hash);
        for(auto value:checks) std::printf("%u,",value);
        std::printf("\\n");
        if(hardware_mode) std::printf("HARDWARE body_us=%u null_us=%u\\n",timing[0],timing[1]);
        for(int w=0;!hardware_mode && w<2;++w) {
            if(ends[w]<=begins[w] || (tick_period && std::abs(double(lows[w])-double(pulses[w])/64)>1)) throw std::runtime_error("incomplete window or timer divide");
            std::printf("CADENCE %d %llu %llu\\n",w,(unsigned long long)pulses[w],(unsigned long long)lows[w]);
        }
        cpu.final();''')
    (out/'driver.cpp').write_text(cpp)


def simulate(args):
    out = args.output.resolve()
    manifest = json.loads((out/'manifest.json').read_text())
    work = out/('reference' if args.reference else 'native')
    work.mkdir(exist_ok=True)
    snapshot = work/'snapshot'
    if not (snapshot/'snapshot').exists():
        run(['python3',str(ROOT/'scripts/vendor/prepare.py'),'--source',str(ROOT),'--output',str(snapshot)], ROOT, work/'prepare.log')
    else:
        for record in json.loads((snapshot/'provenance.json').read_text())['sources']:
            if sha(ROOT/record['path']) != record['sha256']:
                raise ValueError('HDL changed; use a fresh --output directory')
    wrapper = (ROOT/'tb/cpu_boot.v').read_text()
    (work/'cpu_boot.v').write_text(wrapper)
    ram = (ROOT/'tb/sim_rom.v').read_text()
    # The benchmark arrays exceed internal RAM. Preserve the native handshake,
    # replacing the read-only 64 KiB window with writable two-bank 2 MiB memory.
    ram = replace(ram, 'reg [31:0] words [0:16383];', 'reg [31:0] words [0:524287];')
    ram = ram.replace('mem_addr_i[15:2]', '{mem_addr_i[31], mem_addr_i[19:2]}')
    # Exact template edits below are checked rather than silently ignoring drift.
    ram = ram.replace('16384', '524288')
    ram = replace(ram, '''            if (mem_wr_i) $fatal(1, "sim_rom CPU write at %08x", mem_addr_i);
            if (mem_addr_i[31:16] != 16'h7fff)
                $fatal(1, "sim_rom address outside ROM window: %08x", mem_addr_i);''', '''            if (mem_wr_i) begin
                for (index = 0; index < 4; index = index + 1)
                    if (mem_wbe_i[index]) words[{mem_addr_i[31],mem_addr_i[19:2]}][8*index +: 8] <= mem_wdata_i[8*index +: 8];
            end''')
    ram = replace(ram, 'if (mem_wr_i || mem_addr_i != addr_r)', 'if (mem_addr_i != addr_r)')
    (work/'sim_ram.v').write_text(ram)
    driver(work)
    sources = [str(snapshot/p) for p in (snapshot/'source-list.txt').read_text().splitlines() if not p.endswith('t425_hw.v')]
    parameters = dict(INT_RAM_WORDS=1024,INCLUDE_TEST_OPS=0,INCLUDE_T800_OPS=1,
        INCLUDE_T805_FPU=1,DEVICE_ID=16,SELF_TICK=0,SYNC_TICK=0,
        BOOT_FROM_ROM=0,READ_LATENCY=2,ACCURATE_INSTRUCTION_TIMING=int(args.reference))
    cmd = ['verilator','--cc','--exe','--build','-j','2','-Wno-fatal','--top-module','cpu_boot','--Mdir',str(work/'obj'),'-I'+str(snapshot/'snapshot/rtl/t425'),'-CFLAGS','-O2 -std=c++17 -I'+str(ROOT/'tb'),*[f'-G{k}={v}' for k,v in parameters.items()],*sources,str(work/'sim_ram.v'),str(work/'cpu_boot.v'),str(work/'driver.cpp'),'-o','bench_sim']
    run(cmd, ROOT, work/'build.log')
    results=[]
    kind='hardware' if args.hardware_image else 'simulation'
    for variant in OPTIONS:
        image=out/kind/variant/'dhry.btl'
        if sha(image)!=manifest['variants'][kind+'/'+variant]['files']['dhry.btl']:
            raise ValueError('Boot image changed')
        log=work/(kind+'-'+variant+'.log')
        run([str(work/'obj/bench_sim'),'--link-stream',str(image),'--trace-out','/dev/null','--test-entry','0x80000070','--steps','10000000','--max-cycles','100000000','--tick-period',str(0 if args.frozen_timers else args.cpu_mhz),'--hardware-mode',str(int(args.hardware_image))], ROOT, log)
        m=re.search(r'TN27 body=(\d+) null=(\d+) instructions=(\d+) hash=(\d+) checks=([\d,]+)',log.read_text())
        if not m or list(map(int,m[5].strip(',').split(',')))!=EXPECTED:
            raise ValueError('Numerical result or completion mismatch: '+str(log))
        body,null=map(int,m.group(1,2)); net=body-null
        ticks=None
        if args.hardware_image:
            tm=re.search(r'HARDWARE body_us=(\d+) null_us=(\d+)',log.read_text())
            if not tm: raise ValueError('Missing hardware timer record')
            ticks=list(map(int,tm.groups())); net=ticks[0]-ticks[1]
        if net<=0: raise ValueError('Invalid elapsed time')
        row=dict(variant=variant,
            binary_sha256=sha(image),parameters=parameters,
            cpu_mhz=args.cpu_mhz,timers='frozen' if args.frozen_timers else '1us',
            checks=list(map(int,m[5].strip(',').split(','))),checks_pass=True,
            dhrystones_per_s=manifest['iterations']*1e6/net if ticks else manifest['iterations']*args.cpu_mhz*1e6/net)
        if ticks:
            row.update(body_us=ticks[0],null_us=ticks[1],net_us=net)
        else:
            row.update(body_cycles=body,null_cycles=null,net_cycles=net,
                       instructions=int(m[3]),trace_hash=m[4])
        results.append(row)
    dump(work/('hardware-results.json' if args.hardware_image else 'results.json'),results)
    print(json.dumps(results,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','simulate','hardware-result'))
    parser.add_argument('--output',type=Path,default=ROOT/'sim/build/tn27')
    parser.add_argument('--source',type=Path,help='Pinned original source, otherwise downloaded and hash checked')
    parser.add_argument('--cpu-mhz',type=int,default=20)
    parser.add_argument('--reference',action='store_true')
    parser.add_argument('--hardware-image',action='store_true',help='Validate the memory-result TIMER bundle in RTL')
    parser.add_argument('--frozen-timers',action='store_true',help='Explicit diagnostic; not a real-time score')
    parser.add_argument('--capture',type=Path,help='Completed hardware-capture-template.json')
    args=parser.parse_args()
    if args.cpu_mhz<=0: parser.error('--cpu-mhz must be positive')
    if args.hardware_image and args.frozen_timers: parser.error('Hardware TIMER needs a real tick')
    if args.action=='hardware-result':
        if not args.capture: parser.error('--capture is required')
        print(json.dumps(hardware_result(json.loads(args.capture.read_text()),
            json.loads((args.output/'manifest.json').read_text())),indent=2))
    else:
        (prepare if args.action=='prepare' else simulate)(args)


if __name__=='__main__': main()
