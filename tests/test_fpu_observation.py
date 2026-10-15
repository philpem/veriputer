"""Versioned FP observations must be compared independently of CPU commits."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from scripts import run_sim

from scripts.run_sim import compare_fp_files, diff_fp_traces, diff_traces, project
from tp_isa import F, SECONDARY, encode_direct, encode_opr


ROOT = Path(__file__).resolve().parents[1]


def record():
    return {'version': 1, 'commit': 3, 'pc': 0x80000008, 'op': 0xa4,
            'wdesc': 0x80001001,
            'stack': [{'bits': 0xfff8000012345678, 'precision': 64},
                      {'bits': 0x80000000, 'precision': 32},
                      {'bits': 1, 'precision': 32}],
            'rounding': 'negative', 'error': True}


class TestFpuObservation(unittest.TestCase):
    def test_complete_matching_state_including_unsigned_double(self):
        source = record()
        decoded = json.loads(json.dumps(source))
        self.assertEqual(diff_fp_traces([source], [decoded]), [])
        self.assertGreater(decoded['stack'][0]['bits'], (1 << 63))

    def test_missing_extra_or_changed_state_fails_despite_same_cpu_trace(self):
        cpu = [{'pc': 1, 'fn': 15, 'op': 0xa4, 'A': 1, 'B': 2,
                'C': 3, 'Wptr': 4, 'writes': []}]
        self.assertEqual(diff_traces(project(cpu), project(cpu)), [])
        original = record()
        changed = []
        for field, value in (('commit', 4), ('pc', 0), ('op', 0xa3),
                             ('wdesc', 0x80001000), ('rounding', 'zero'),
                             ('error', False)):
            variant = copy.deepcopy(original)
            variant[field] = value
            changed.append([variant])
        for stack_index in range(3):
            for field, value in (('bits', 0), ('precision', 64)):
                variant = copy.deepcopy(original)
                # Change each tag including the already-double FA.
                variant['stack'][stack_index][field] = (
                    32 if field == 'precision' and stack_index == 0 else value)
                changed.append([variant])
        for actual in ([], [original, original], *changed):
            with self.subTest(actual=actual):
                self.assertTrue(diff_fp_traces(actual, [original]))

    def test_invalid_schema_fails_even_when_both_streams_match(self):
        original = record()
        invalid = []
        for field, value in (('version', 2), ('commit', -1), ('error', 1),
                             ('stack', []), ('rounding', 'future')):
            variant = copy.deepcopy(original)
            variant[field] = value
            invalid.append(variant)
        variant = copy.deepcopy(original)
        variant['extra'] = 1
        invalid.append(variant)
        variant = copy.deepcopy(original)
        del variant['error']
        invalid.append(variant)
        variant = copy.deepcopy(original)
        variant['stack'][1]['bits'] = 1 << 32
        invalid.append(variant)
        for malformed in invalid:
            with self.subTest(malformed=malformed):
                self.assertTrue(diff_fp_traces([malformed], [malformed]))
        self.assertTrue(diff_fp_traces([original, original], [original, original]))

    def test_missing_or_malformed_files_fail_closed(self):
        with tempfile.TemporaryDirectory() as workdir:
            expected = Path(workdir) / 'expected.jsonl'
            actual = Path(workdir) / 'actual.jsonl'
            expected.write_text(json.dumps(record()) + '\n')
            self.assertTrue(compare_fp_files(actual, expected))
            actual.write_text('{broken\n')
            self.assertTrue(compare_fp_files(actual, expected))
            actual.write_text('')
            self.assertTrue(compare_fp_files(actual, expected))
            actual.write_text(expected.read_text())
            self.assertEqual(compare_fp_files(actual, expected), [])

    def test_runner_requests_and_compares_fp_streams_automatically(self):
        for emit, mismatch in ((True, False), (False, False), (True, True)):
            with self.subTest(emit=emit, mismatch=mismatch):
                with tempfile.TemporaryDirectory() as workdir:
                    cpu = [{'pc': 0x80000008, 'fn': 15, 'op': 0xa4,
                            'A': 1, 'B': 2, 'C': 3, 'Wptr': 0x80001000,
                            'writes': []}]
                    # Old output must not rescue a harness that omits a stream.
                    (Path(workdir) / 'rtl_fp.jsonl').write_text(
                        json.dumps(record()) + '\n')
                    def golden_run(command, **kwargs):
                        self.assertIn('--fp-trace-out', command)
                        Path(command[command.index('--out') + 1]).write_text(
                            json.dumps(cpu[0]) + '\n')
                        Path(command[command.index('--fp-trace-out') + 1]).write_text(
                            json.dumps(record()) + '\n')
                    def rtl_run(top, executable, directory, extra):
                        self.assertIn('--fp-trace-out', extra)
                        path = Path(extra[extra.index('--fp-trace-out') + 1])
                        self.assertFalse(path.exists())
                        if emit:
                            state = record()
                            if mismatch:
                                state['error'] = False
                            path.write_text(json.dumps(state) + '\n')
                        return cpu, {}
                    argv = ['run_sim.py', '--top', 't425_top', '--prog',
                            'fixture.bin', '--golden', '--t800', '--t805-fpu',
                            '--steps', '1', '--workdir', workdir]
                    with mock.patch.object(sys, 'argv', argv), \
                            mock.patch.object(run_sim, 'build', return_value='sim'), \
                            mock.patch.object(run_sim.subprocess, 'run',
                                              side_effect=golden_run), \
                            mock.patch.object(run_sim, 'run', side_effect=rtl_run), \
                            mock.patch('builtins.print'):
                        if emit and not mismatch:
                            run_sim.main()
                        else:
                            with self.assertRaises(SystemExit) as failure:
                                run_sim.main()
                            self.assertEqual(failure.exception.code, 1)

    def test_cpu_expect_path_does_not_require_unrequested_fp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            expected = Path(directory) / 'expected.jsonl'
            expected.write_text('')
            argv = ['run_sim.py', '--top', 'tb_stub', '--expect', str(expected),
                    '--t800', '--t805-fpu', '--workdir', directory]
            with mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(run_sim, 'build', return_value='sim'), \
                    mock.patch.object(run_sim, 'run', return_value=([], {})), \
                    mock.patch('builtins.print'):
                run_sim.main()

    def test_golden_cli_writes_separate_stream_without_changing_cpu_keys(self):
        with tempfile.TemporaryDirectory() as workdir:
            workdir = Path(workdir)
            program = workdir / 'program.bin'
            cpu = workdir / 'cpu.jsonl'
            fp = workdir / 'fp.jsonl'
            program.write_bytes(encode_direct(F['ldc'], 5) +
                                encode_opr(SECONDARY['fpentry']) +
                                encode_opr(SECONDARY['fpldzerodb']))
            subprocess.run([sys.executable, str(ROOT / 'tools/golden_trace.py'),
                            '--bin', str(program), '--steps', '3', '--t800',
                            '--t805-fpu', '--out', str(cpu),
                            '--fp-trace-out', str(fp)], check=True,
                           capture_output=True, text=True, cwd=ROOT)
            states = [json.loads(line) for line in fp.read_text().splitlines()]
            commits = [json.loads(line) for line in cpu.read_text().splitlines()]
            self.assertEqual([state['commit'] for state in states], [1, 2])
            self.assertEqual([state['rounding'] for state in states],
                             ['negative', 'nearest'])
            self.assertEqual(states[1]['stack'][0], {'bits': 0, 'precision': 64})
            self.assertEqual(diff_fp_traces(states, states), [])
            self.assertEqual(set(commits[0]),
                             {'pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes'})
