"""Immutable ROM startup and durable traces for bare-core protocol fixtures."""
import json
from pathlib import Path
import tempfile

from cpu_boot import ROM_BASE, build_rom_program
from golden import Machine
from scripts.run_sim import project

ROOT = Path(__file__).resolve().parents[1]


def prepare(case, body, setup):
    directory = ROOT / 'sim/build/cpu-boot-traces/protocol' / case
    directory.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='run-', dir=directory))
    source = setup + '\nldc 0\nldc 0\nldc 0\nbody:\n' + body
    program = build_rom_program(source)
    entry = program.labels['body']
    (directory / 'source.asm').write_text(source)
    (directory / 'rom.bin').write_bytes(program.image)
    machine = Machine(bootfromrom=True)
    machine.mem.load(ROM_BASE, program.image)
    machine.mem.w32(0x80000024, 0)
    machine.mem.w32(0x80000028, 0)
    machine.reset()
    for _ in range(1000):
        if machine.Iptr == entry:
            break
        machine.step()
    else:
        raise AssertionError('ROM startup did not reach body')
    assert (machine.A, machine.B, machine.C, machine.Wptr) == (0, 0, 0, 0x80001000)
    expected = project(machine.trace)
    (directory / 'startup.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in expected))
    return directory, entry, expected


def check_startup(test, directory, entry, expected):
    records = [json.loads(row) for row in (directory / 'trace.jsonl').read_text().splitlines()]
    test.assertEqual(records[:len(expected)], expected, str(directory))
    test.assertGreater(len(records), len(expected), str(directory))
    test.assertEqual(records[len(expected)]['pc'], entry, str(directory))
    test.assertEqual(records[len(expected)]['Wptr'], 0x80000fe0, str(directory))
    return records
