"""Durable replay paths and public-runner execution for the parallel pair."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def artifact_directory(case):
    root = ROOT / 'sim/build/cpu-boot-traces/soc2' / case
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix='run-', dir=root))


def run_pair(test, payload0, payload1, *, steps=400, fixture=None, sources=None):
    directory = artifact_directory(test.id() + ('/' + fixture if fixture else ''))
    if sources:
        for core, source in enumerate(sources):
            (directory/f'core{core}.asm').write_text(source)
    binary0, binary1 = directory / 'core0.bin', directory / 'core1.bin'
    binary0.write_bytes(payload0)
    binary1.write_bytes(payload1)
    command = [sys.executable, str(ROOT / 'scripts/run_sim.py'), '--top', 'soc2',
               '--prog', str(binary0), '--prog2', str(binary1),
               '--entry', '0x80000070', '--entry2', '0x80000070',
               '--wptr', '0x80001000', '--wptr2', '0x80001000',
               '--steps', str(steps), '--golden', '--workdir', str(directory)]
    (directory / 'command.json').write_text(json.dumps(command)+'\n')
    process = subprocess.run(command, capture_output=True, text=True, cwd=ROOT)
    (directory / 'stdout.txt').write_text(process.stdout)
    (directory / 'stderr.txt').write_text(process.stderr)
    test.assertEqual(process.returncode, 0, f'{directory}: {process.stdout}{process.stderr}')
    records = [[json.loads(line) for line in (directory / f'rtl{core}.jsonl').read_text().splitlines()]
               for core in (0, 1)]
    # The public runner compares and retains both complete traces. This
    # fixture-facing view excludes verified startup so an initial loader IN
    # cannot satisfy a payload's selected-IN assertion.
    from cpu_boot import build_link_image
    from scripts.run_link import golden_trace
    bodies = []
    for payload, rows in zip((payload0, payload1), records):
        startup = golden_trace(build_link_image(payload), 0)
        test.assertEqual(rows[:len(startup)], json.loads(json.dumps(startup)))
        test.assertEqual(rows[len(startup)]['pc'], 0x80000070)
        bodies.append(rows[len(startup):])
    return bodies, directory
