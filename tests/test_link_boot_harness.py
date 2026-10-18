"""CPU payloads load through a parallel link and execute from internal RAM."""
import contextlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from cpu_boot import build_link_image, build_link_program
from scripts import run_link
from scripts.run_sim import build, diff_traces, project

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestLinkBootHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = build('cpu_link_boot')

    def run_program(self, program, *, link=0, byte_delay=0, steps=100,
                    max_cycles=300000, stream=None):
        with tempfile.TemporaryDirectory(prefix='link_boot_') as directory:
            directory = Path(directory)
            image, trace, memory = (directory / name for name in
                                    ('boot.btl', 'rtl.jsonl', 'mem.json'))
            image.write_bytes(program.stream if stream is None else stream)
            result = subprocess.run([
                str(self.executable), '--link-stream', str(image), '--link', str(link),
                '--byte-delay', str(byte_delay), '--entry-visits', str(program.entry_visits),
                '--trace-out', str(trace), '--mem-out', str(memory),
                '--test-entry', hex(program.entry_pc), '--steps', str(steps),
                '--max-cycles', str(max_cycles)], cwd=directory,
                capture_output=True, text=True, timeout=30)
            records = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
            contents = json.loads(memory.read_text()) if memory.exists() else {}
        return result, records, contents

    def assert_matches(self, program, result, records, link=0, steps=100):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(diff_traces(project(records), run_link.golden_trace(program, steps, link)), [])
        self.assertEqual(records[0]['pc'], program.entry_pc)
        starts = [i for i, row in enumerate(records) if row['pc'] == program.entry_pc]
        self.assertEqual(len(starts), program.entry_visits)
        self.assertGreater(starts[-1], 0)
        previous = records[starts[-1] - 1]
        self.assertEqual((previous['A'], previous['B'], previous['C']), (0, 0, 0))
        self.assertEqual(previous['Wptr'], program.workspace)

    def test_complete_startup_and_payload_on_each_link(self):
        program = build_link_program('ldc 42\nstl -8\nldl -8\nstopp\n')
        for link in range(4):
            with self.subTest(link=link):
                result, records, memory = self.run_program(program, link=link)
                self.assert_matches(program, result, records, link)
                self.assertEqual(memory['80000fe0'], 42)
                self.assertEqual(memory['80000024'], 0x80000000)
                self.assertEqual(memory['80000028'], 0x80000000)

    def test_large_unaligned_and_maximum_images(self):
        body = build_link_program('ldc 73\nstl -8\nstopp\n').payload
        for size in (256, 257, 3728):
            with self.subTest(size=size):
                payload = body + bytes((i * 31 + 7) & 255 for i in range(size - len(body)))
                program = build_link_image(payload)
                result, records, memory = self.run_program(program)
                self.assert_matches(program, result, records)
                self.assertEqual(memory['80000fe0'], 73)
                # Verify DMA loaded the entire unused tail, including final bytes.
                for offset in range(0, len(payload), 4):
                    value = memory.get(f'{program.entry_pc + offset:08x}', 0)
                    count = min(4, len(payload) - offset)
                    self.assertEqual(value & ((1 << (8 * count)) - 1),
                                     int.from_bytes(payload[offset:offset + count], 'little'))

    def test_backpressure_preserves_full_trace(self):
        program = build_link_program('ldc 17\nstl -8\nstopp\n')
        first, records, _ = self.run_program(program)
        delayed, delayed_records, _ = self.run_program(program, byte_delay=11)
        self.assert_matches(program, first, records)
        self.assert_matches(program, delayed, delayed_records)
        self.assertEqual(records, delayed_records)
        self.assertGreater(int(re.search(r'(?:^|\s)cycles=(\d+)', delayed.stdout).group(1)),
                           int(re.search(r'(?:^|\s)cycles=(\d+)', first.stdout).group(1)))

    def test_delayed_boot_preserves_elapsed_timer_time(self):
        # The instruction-level oracle pumps bytes atomically. Hardware can
        # spend genuine timer ticks waiting for the host, so compare observed
        # elapsed time rather than forcing a timing-insensitive golden trace.
        program = build_link_program('ldtimer\nstl -8\nldtimer\nstl -9\nstopp\n')
        fast, fast_records, fast_memory = self.run_program(program)
        delayed, delayed_records, delayed_memory = self.run_program(program, byte_delay=11)
        for result, records in ((fast, fast_records), (delayed, delayed_records)):
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(records[0]['pc'], program.entry_pc)
            entries = [i for i, row in enumerate(records) if row['pc'] == program.entry_pc]
            self.assertEqual(len(entries), program.entry_visits)
            self.assertTrue(any(row['pc'] == program.loader_pc for row in records[:entries[-1]]))
        self.assertGreater(delayed_memory['80000fe0'], fast_memory['80000fe0'])
        self.assertGreaterEqual(delayed_memory['80000fdc'], delayed_memory['80000fe0'])

    def test_truncated_stream_cannot_pass_before_payload_entry(self):
        program = build_link_program('ldc 42\nstl -8\nstopp\n')
        result, records, _ = self.run_program(program, stream=program.stream[:-1], max_cycles=10000)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('PASS', result.stdout)
        self.assertLess(sum(row['pc'] == program.entry_pc for row in records), program.entry_visits)

    def test_corpus_cli_preserves_identity_t800_and_full_trace(self):
        program = build_link_program('lddevid\nstl -8\nldc 7\ndup\nstl -9\nstl -10\nstopp\n')
        with tempfile.TemporaryDirectory(prefix='link_corpus_cli_') as temporary:
            directory = Path(temporary)
            binary = directory / 'program.bin'
            binary.write_bytes(program.payload)
            work = directory / 'run'
            result = subprocess.run([
                sys.executable, str(ROOT / 'scripts/run_sim.py'), '--top', 't425_top',
                '--cpu-boot', 'link', '--prog', str(binary), '--golden',
                '--entry', '0x80000070', '--device-id', '3', '--t800',
                '--steps', '30', '--workdir', os.path.relpath(work, ROOT),
                '--mem-expect', '{"80000fe0":3,"80000fdc":7,"80000fd8":7}'],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS', result.stdout)
            actual = [json.loads(line) for line in (work / 'rtl.jsonl').read_text().splitlines()]
            expected = [json.loads(line) for line in (work / 'golden.jsonl').read_text().splitlines()]
            self.assertEqual(diff_traces(project(actual), project(expected)), [])
            self.assertEqual(actual[0]['pc'], program.entry_pc)
            self.assertEqual(sum(row['pc'] == program.entry_pc for row in actual), 2)
            self.assertTrue(any(row['pc'] == program.loader_pc for row in actual))

    def test_documented_runner(self):
        with tempfile.TemporaryDirectory(prefix='link_runner_') as directory:
            directory = Path(directory)
            source = directory / 'program.asm'
            source.write_text('ldc 42\nstl -8\nstopp\n')
            result = subprocess.run([
                sys.executable, str(ROOT / 'scripts/run_link.py'), '--source', str(source),
                '--workdir', str(directory / 'run'), '--steps', '20', '--link', '3',
                '--byte-delay', '3', '--golden'], cwd=directory,
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: parallel link boot and full startup/program trace', result.stdout)
            self.assertTrue((directory / 'run' / 'boot.btl').is_file())


class TestLinkRunnerProtocol(unittest.TestCase):
    def test_typed_cache_miss_and_other_results(self):
        missing = run_link.verilator_cache.CacheMiss('a' * 64, '/tmp/link-cache')
        output = io.StringIO()
        with mock.patch.object(run_link, 'main', side_effect=missing):
            with contextlib.redirect_stderr(output):
                self.assertEqual(run_link.cli([]), 75)
        self.assertEqual(output.getvalue(), run_link.CACHE_MISS_PREFIX +
                         json.dumps({'key': missing.key, 'root': missing.root}) + '\n')
        with mock.patch.object(run_link, 'main', return_value=3):
            self.assertEqual(run_link.cli([]), 3)
        with mock.patch.object(run_link, 'main', side_effect=ValueError('invalid')):
            with self.assertRaisesRegex(ValueError, 'invalid'):
                run_link.cli([])

    def test_invalid_limits_fail_before_build(self):
        for arguments in (['--steps', '0'], ['--max-cycles', '0'], ['--byte-delay', '-1']):
            with self.subTest(arguments=arguments):
                with mock.patch.object(run_link, 'build') as builder:
                    with contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit):
                            run_link.main(['--source', 'unused', '--workdir', 'unused', *arguments])
                    builder.assert_not_called()


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestGeneralDriverLinkBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = build('t425_top')

    def test_workspace_and_complete_trace(self):
        program = build_link_program('ldc 42\nstl -8\nldl -8\nstopp\n',
                                     workspace=0x80000800)
        with tempfile.TemporaryDirectory(prefix='general_link_boot_') as directory:
            directory = Path(directory)
            image, trace, memory = (directory / name for name in
                                    ('boot.btl', 'trace.jsonl', 'mem.json'))
            image.write_bytes(program.stream)
            result = subprocess.run([
                str(self.executable), '--link-stream', str(image),
                '--trace-out', str(trace), '--mem-out', str(memory),
                '--max-instructions', '100', '--max-cycles', '100000'],
                cwd=directory, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            records = [json.loads(line) for line in trace.read_text().splitlines()]
            self.assertEqual(diff_traces(project(records),
                                        run_link.golden_trace(program, 100)), [])
            self.assertEqual(json.loads(memory.read_text())['800007e0'], 42)
            self.assertEqual(sum(row['pc'] == program.entry_pc for row in records), 2)

    def test_conflicting_preload_and_missing_stream_are_rejected(self):
        for options in (['--link-stream', 'unused', '--mem-load', 'unused'],
                        ['--link-stream']):
            with self.subTest(options=options):
                result = subprocess.run([str(self.executable), *options],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 2)

    def test_truncated_payload_cannot_pass_on_bootstrap_idle(self):
        program = build_link_program('ldc 42\nstopp\n', workspace=0x80000800)
        with tempfile.TemporaryDirectory(prefix='general_link_truncated_') as directory:
            directory = Path(directory)
            image = directory / 'truncated.btl'
            image.write_bytes(program.stream[:-1])
            result = subprocess.run([
                str(self.executable), '--link-stream', str(image),
                '--trace-out', str(directory / 'trace.jsonl'),
                '--max-instructions', '1', '--max-cycles', '10000'],
                cwd=directory, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 3)
            self.assertIn('timeout', result.stderr)
