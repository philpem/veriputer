"""Retained parallel-link bootstrap artifacts for the dedicated SV FP probes."""
import json
import os
from pathlib import Path
import tempfile

from cpu_boot import build_link_image

ROOT = Path(__file__).resolve().parents[1]


def boot_arguments(image, fixture):
    # These fixtures use code/data below #e00. Transmit the explicit zeroes too;
    # leave the real loader/context/workspace region #f00..#fff to bootstrap.
    if any(image[0xe00:]):
        raise ValueError('FP fixture has live data above the boot payload window')
    program = build_link_image(image[0x70:0xe00])
    base = Path(os.environ.get('CPU_BOOT_ARTIFACT_DIR', ROOT/'sim/build/cpu-boot-traces'))
    base.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=fixture+'-', dir=base)).resolve()
    (directory/'stream.bin').write_bytes(program.stream)
    (directory/'payload.bin').write_bytes(program.payload)
    path = directory/'stream.hex'
    path.write_text(''.join(f'{byte:02x}\n' for byte in program.stream))
    (directory/'metadata.json').write_text(json.dumps({
        'fixture': fixture, 'entry_pc': program.entry_pc,
        'workspace': program.workspace, 'stream_bytes': len(program.stream),
        'payload_bytes': len(program.payload), 'tick_policy': 'external tick held low',
    }, indent=2)+'\n')
    return [f'+boot_image={path}', f'+boot_size={len(program.stream)}',
            f'+boot_trace={directory / "events.jsonl"}']


def check_boot_trace(arguments, boot_count=1):
    """Require durable, parseable startup evidence for every real boot epoch."""
    trace_path = next(arg.split('=', 1)[1] for arg in arguments
                      if arg.startswith('+boot_trace='))
    records = [json.loads(line) for line in Path(trace_path).read_text().splitlines()]
    loader_seen = False
    boundaries = 0
    for record in records:
        if record['kind'] != 'cpu':
            continue
        if not {'pc', 'fn', 'op', 'a', 'b', 'c', 'wptr', 'cycle'} <= record.keys():
            raise AssertionError('incomplete CPU trace record')
        if 0x80000f00 <= record['pc'] < 0x80000fc0:
            loader_seen = True
        if loader_seen and record['pc'] == 0x80000070:
            boundaries += 1
            loader_seen = False
    if boundaries != boot_count:
        raise AssertionError(f'expected {boot_count} boot/body boundaries, got {boundaries}')
    canonical = [json.loads(line) for line in Path(trace_path+'.cpu').read_text().splitlines()]
    cpu_events = [record for record in records if record['kind'] == 'cpu']
    if len(canonical) != len(cpu_events):
        raise AssertionError('canonical CPU/event retirement counts differ')
    payload = (Path(trace_path).parent/'payload.bin').read_bytes()
    program = build_link_image(payload)
    from scripts.run_link import boot_machine
    from scripts.run_sim import project
    cpu, _ = boot_machine(program, include_t800_ops=True, include_t805_fpu=True)
    expected = project(cpu.trace)
    if canonical[:len(expected)] != expected:
        raise AssertionError('canonical startup differs from executed golden bootstrap')
    if expected[-1]['fn'] != 0 or any(expected[-1][key] for key in ('A','B','C')):
        raise AssertionError('bootstrap must exit through J with deterministic ABC')
    snapshots = [json.loads(line) for line in Path(trace_path+'.memory').read_text().splitlines()]
    if len(snapshots) != boot_count:
        raise AssertionError('missing boot-boundary memory snapshot')
    for snapshot in snapshots:
        memory = {int(key,16):value for key,value in snapshot['memory'].items()}
        actual = bytes((memory.get((0x80000070+i)&~3,0) >> (8*((0x70+i)%4)))&255
                       for i in range(len(payload)))
        if actual != payload or any(memory.get(address) != 0x80000000
                                    for address in (0x80000024,0x80000028)):
            raise AssertionError('DMA mirror does not contain exact payload and timer heads')
    for event in (record for record in records if record['kind'] == 'fp'):
        if event['issue']:
            owner = canonical[event['cpu_index']]
            if (event['pc'], event['op']) != (owner['pc'], owner['op']):
                raise AssertionError('FP issue/global retirement identity mismatch')
        if event['complete']:
            owner = canonical[event['complete_index']]
            if ((event['complete_pc'], event['complete_op']) != (owner['pc'], owner['op']) or
                    event['owner_wdesc'] & ~1 != owner['Wptr']):
                raise AssertionError('FP completion owner/global retirement identity mismatch')
    if not any(record['kind'] == 'fp' for record in records):
        raise AssertionError('missing FP event capture')
