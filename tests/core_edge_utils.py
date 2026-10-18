"""Reference-derived edge cases independent of golden/RTL agreement."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import run_sim


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class BaseCoreRtl(unittest.TestCase):
    BOOT_LINK = False
    BOOT_LINK_GENERAL = False
    FPU_ENABLED = False

    @classmethod
    def setUpClass(cls):
        # A build failure is a failure, not permission to skip RTL coverage.
        cls.exe = run_sim.build('cpu_link_boot' if cls.BOOT_LINK else 't425_top')

    def run_source(self, source, steps, loopback=False, boot_runs=1):
        blob, _ = assemble(source)
        if self.BOOT_LINK:
            self.assertFalse(loopback, 'link boot edge harness does not provide loopback')
            if self.BOOT_LINK_GENERAL:
                return self._run_general_link_source(blob, steps, boot_runs)
            self.assertEqual(boot_runs, 1)
            return self._run_link_source(blob, steps)
        with tempfile.TemporaryDirectory(prefix='t425-edges-') as wd:
            binary = Path(wd) / 'program.bin'
            trace = Path(wd) / 'trace.jsonl'
            binary.write_bytes(blob)
            cmd = [self.exe, '--mem-load', str(binary), '--mem-base',
                   '0x80000070', '--max-instructions', str(steps),
                   '--max-cycles', '200000', '--trace-out', str(trace)]
            if loopback:
                cmd.append('--loopback')
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return [json.loads(line) for line in trace.read_text().splitlines()]


    def _run_link_source(self, payload, steps):
        from cpu_boot import build_link_image
        from scripts.run_link import golden_trace
        program = build_link_image(payload)
        # Retain complete traces and input streams after successful or failed
        # assertions. Body-indexed reference tests receive a checked view only.
        root = ROOT / 'sim' / 'build' / 'core_edges' / self.id()
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='case-', dir=root))
        stream, trace = directory / 'boot.btl', directory / 'trace.jsonl'
        stream.write_bytes(program.stream)
        result = subprocess.run([
            str(self.exe), '--link-stream', str(stream), '--link', '0',
            '--entry-visits', str(program.entry_visits),
            '--test-entry', hex(program.entry_pc), '--steps', str(steps),
            '--max-cycles', '200000', '--trace-out', str(trace),
            '--mem-out', str(directory / 'mem.json')],
            capture_output=True, text=True, timeout=30)
        (directory / 'stdout.txt').write_text(result.stdout)
        (directory / 'stderr.txt').write_text(result.stderr)
        self.assertEqual(result.returncode, 0,
                         f'{directory}: {result.stdout}{result.stderr}')
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        expected_startup = golden_trace(program, 0)
        (directory / 'startup.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in expected_startup))
        boundary = len(expected_startup)
        # Validate every startup commit/write and the exact entry position;
        # never search forward past an unexpected instruction to find a match.
        self.assertEqual(run_sim.diff_traces(run_sim.project(records[:boundary]),
                                            expected_startup), [], str(directory))
        self.assertGreater(len(records), boundary, f'{directory}: no payload commit')
        self.assertEqual(records[boundary]['pc'], program.entry_pc, str(directory))
        self.assertTrue(any(row['pc'] == program.loader_pc
                            for row in records[:boundary]), str(directory))
        previous = records[boundary - 1]
        self.assertEqual(tuple(previous[key] for key in ('A', 'B', 'C', 'Wptr')),
                         (0, 0, 0, program.workspace), str(directory))
        (directory / 'entry.json').write_text(json.dumps(dict(
            entry_pc=program.entry_pc, workspace=program.workspace,
            startup_records=boundary, body_records=len(records) - boundary), indent=2) + '\n')
        return records[boundary:]

    def _run_general_link_source(self, payload, steps, boot_runs=1):
        from cpu_boot import build_link_image
        from scripts.run_link import golden_trace
        from tests.fp_boot_artifacts import artifact_directory, run_artifact
        program = build_link_image(payload)
        directory = artifact_directory(self.id())
        stream, trace = directory / 'boot.btl', directory / 'cpu.jsonl'
        stream.write_bytes(program.stream)
        (directory / 'program.bin').write_bytes(payload)
        result = run_artifact([
            self.exe, '--link-stream', str(stream), '--boot-runs', str(boot_runs),
            '--max-instructions', str(steps), '--max-cycles', '200000',
            '--trace-out', str(trace)], directory)
        self.assertEqual(result.returncode, 0, str(directory) + result.stdout + result.stderr)
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        expected = golden_trace(program, steps, include_t800_ops=True,
                                include_t805_fpu=self.FPU_ENABLED, boot_runs=boot_runs)
        (directory / 'golden_cpu.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in expected))
        self.assertEqual(run_sim.diff_traces(run_sim.project(records), expected), [], str(directory))
        startup = len(golden_trace(program, 0, include_t800_ops=True,
                                   include_t805_fpu=self.FPU_ENABLED))
        self.assertEqual(records[startup]['pc'], program.entry_pc)
        # This helper repeats the identical canonical stream. Both startup
        # paths execute the same instruction sequence; retain their records
        # and expose the remaining payload retirement count for assertions.
        self.last_boot_body_records = len(records) - boot_runs * startup
        return records[startup:]
