"""Real peer-core routes for the hard-channel CPU corpus."""
import json
from pathlib import Path
import subprocess

from cpu_boot import ROM_BASE, build_rom_program
from device_ids import DEVICE_ID_T425_A
from golden import Machine
from golden_trace2 import run_pair as golden_run_pair
from tpasm import assemble
from scripts.run_sim import diff_traces, project
from tests.soc2_utils import ROOT, artifact_directory, run_pair

LINK_PAIR_CORPUS = frozenset({'hard_enbc_disc.asm', 'hard_loopback.asm', 'hard_resetch.asm'})
ROM_PAIR_CORPUS = frozenset({'four_link_concurrent.asm'})


def uses_network_boot(path):
    path = Path(path)
    return (path.parent.name == 'channels' and path.name in LINK_PAIR_CORPUS or
            path.parent.name == 'asm' and path.name in ROM_PAIR_CORPUS)


def echo_source(count=8, lane=2, buffer=0x80000b00):
    input_channel, output_channel = 0x80000010 + lane*4, 0x80000000 + lane*4
    return f'''
        ajw -128
        ldc 0x80000000
        ldc {input_channel}
        stnl 0
        ldc 0x80000000
        ldc {output_channel}
        stnl 0
        ldc {buffer}
        ldc {input_channel}
        ldc {count}
        in
        ldc {buffer}
        ldc {output_channel}
        ldc {count}
        out
        stopp
    '''


def four_link_peer_source():
    source = 'ajw -4\n'
    for channel in range(8):
        source += f'ldc 0x80000000\nldc {0x80000000+4*channel}\nstnl 0\n'
    # Lane 3 is offered last by core0, after all eight local requests exist.
    for lane in (3, 0, 1, 2):
        source += (f'ldc {0x80000c80+lane*16}\n'
                   f'ldc {0x80000010+lane*4}\nldc 16\nin\n')
    for lane in range(4):
        source += (f'ldc {0x80000c80+lane*16}\n'
                   f'ldc {lane*4+0x80000000}\nldc 16\nout\n'
                   f'ldc {0x80000d80+lane}\n'
                   f'ldc {0x80000010+lane*4}\nldc 1\nin\n')
    return source + 'stopp\n'


def rom_pair_oracle(sources, rounds=1000):
    programs = [build_rom_program(source) for source in sources]
    machines = []
    for program in programs:
        cpu = Machine(bootfromrom=True, device_id=DEVICE_ID_T425_A)
        cpu.mem.load(ROM_BASE, program.image)
        cpu.mem.w32(0x80000024, 0)
        cpu.mem.w32(0x80000028, 0)
        cpu.reset()
        machines.append(cpu)
    machines[0].engine.connect(machines[1].engine, list(range(4)), list(range(4)))
    golden_run_pair(*machines, rounds)
    if not all(cpu.halted for cpu in machines):
        raise AssertionError('four-link ROM pair must terminate through ordinary software')
    return programs, machines


def check_network_corpus(test, path):
    path = Path(path)
    source = path.read_text()
    if path.name in LINK_PAIR_CORPUS:
        peer = echo_source() if path.name == 'hard_loopback.asm' else 'stopp\n'
        (records, peer_records), directory = run_pair(
            test, assemble(source)[0], assemble(peer)[0], steps=400,
            fixture=path.stem, sources=(source, peer))
        if path.name == 'hard_enbc_disc.asm':
            result = next(row for row in records if row['fn'] == 15 and row['op'] == 0x2f)
            test.assertEqual(result['A'], 0)
            test.assertTrue(any(write[0] == 0x80000ff0 and write[2] == 0
                                for row in records for write in row['writes']))
        elif path.name == 'hard_resetch.asm':
            result = next(row for row in records if row['fn'] == 15 and row['op'] == 0x12)
            test.assertEqual(result['A'], 0x12345678)
            test.assertTrue(any(write[0] == 0x80000014 and write[2] == 0x80000000
                                for row in records for write in row['writes']))
        else:
            values = [write[2] for row in records for write in row['writes']
                      if write[0] in (0x80000e00, 0x80000e10)]
            test.assertIn(0x11223344, values)
            test.assertIn(0x55667788, values)
            test.assertTrue(any(row['fn'] == 15 and row['op'] == 7 for row in peer_records))
        return
    check_four_link_corpus(test, source)


def check_four_link_corpus(test, source):
    # The dedicated wrapper owns immutable ROMs and four direct bidirectional
    # parallel connections. No runtime lane is borrowed for host bootstrap.
    sources = (source, four_link_peer_source())
    programs, machines = rom_pair_oracle(sources)
    directory = artifact_directory(test.id() + '/four_link_concurrent')
    for core, (program, text, machine) in enumerate(zip(programs, sources, machines)):
        (directory/f'core{core}.asm').write_text(text)
        (directory/f'rom{core}.bin').write_bytes(program.image)
        (directory/f'golden{core}.jsonl').write_text(
            ''.join(json.dumps(row)+'\n' for row in project(machine.trace)))
    executable = build_four_link_pair()
    command = [str(executable), '--rom0', str(directory/'rom0.bin'),
               '--rom1', str(directory/'rom1.bin'), '--workdir', str(directory),
               '--max-cycles', '300000']
    (directory/'command.json').write_text(json.dumps(command)+'\n')
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    (directory/'stdout.txt').write_text(result.stdout)
    (directory/'stderr.txt').write_text(result.stderr)
    test.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
    records = []
    for core, machine in enumerate(machines):
        rows = [json.loads(line) for line in (directory/f'rtl{core}.jsonl').read_text().splitlines()]
        test.assertEqual(diff_traces(project(rows), project(machine.trace)), [], str(directory))
        records.append(rows)
    # All eight original workers post before any completion is consumed.
    # A clear from a worker descriptor to NotProcess.p is a real engine
    # completion; initial channel setup is excluded by its zero old value.
    posted = []
    first_completion = None
    for index, row in enumerate(records[0]):
        for address, old, new in row['writes']:
            if address in range(0x80000000, 0x80000020, 4):
                if old == 0x80000000 and new != 0x80000000:
                    posted.append((index, address))
                elif old != 0 and old != 0x80000000 and new == 0x80000000:
                    if first_completion is None:
                        first_completion = index
    test.assertEqual([address for _, address in posted[:8]],
                     list(range(0x80000010, 0x80000020, 4)) +
                     list(range(0x80000000, 0x80000010, 4)))
    test.assertIsNotNone(first_completion)
    test.assertLess(posted[7][0], first_completion)
    memory = json.loads((directory/'mem0.json').read_text())
    for lane in range(4):
        for word in range(4):
            expected = (lane+1) << 28 | word
            address = 0x80000d00 + lane*16 + word*4
            test.assertEqual(memory[f'{address:08x}'], expected)
            test.assertTrue(any(w[0] == address and w[2] == expected
                                for row in records[0] for w in row['writes']))
    transfers = [json.loads(line) for line in (directory/'links.jsonl').read_text().splitlines()]
    test.assertEqual(transfers[0]['core'], 0)
    test.assertEqual(transfers[0]['lane'], 3)
    for direction in range(2):
        for lane in range(4):
            data = [row['data'] for row in transfers
                    if row['core'] == direction and row['lane'] == lane]
            expected = b''.join(((lane+1) << 28 | word).to_bytes(4, 'little') for word in range(4))
            if direction == 0:
                expected += b'\x00'  # first readback byte is the completion token
            test.assertEqual(bytes(data), expected)


def build_four_link_pair():
    from scripts.rtl_sources import sources_for
    from scripts.verilator_cache import build_model
    command = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
               '-I'+str(ROOT/'rtl/t425'), '--top-module', 'four_link_pair',
               '--Mdir', str(ROOT/'obj/four_link_pair'), '-o', 'four_link_pair_sim',
               *map(str, sources_for('t425_top')),
               str(ROOT/'tb/sim_rom.v'), str(ROOT/'tb/cpu_boot.v'),
               str(ROOT/'tb/four_link_pair.v'), str(ROOT/'tb/tb_four_link_pair.cpp'),
               '-CFLAGS', '-O2 -std=c++17']
    return build_model(command, root=ROOT)
