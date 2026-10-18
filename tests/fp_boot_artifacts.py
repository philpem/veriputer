"""Durable replay artifacts for CPU/FPU boot integration fixtures."""
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def artifact_directory(case):
    root = ROOT / 'sim/build/cpu-boot-traces/fp' / case
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix='run-', dir=root))


def run_artifact(command, directory, *, timeout=30):
    import subprocess
    (directory / 'command.json').write_text(json.dumps(list(map(str, command))) + '\n')
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    (directory / 'stdout.txt').write_text(result.stdout)
    (directory / 'stderr.txt').write_text(result.stderr)
    return result
