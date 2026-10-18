"""Versioned FP observations must be compared independently of CPU commits."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

from scripts import run_sim

from scripts.run_sim import compare_fp_files, diff_fp_traces, diff_traces, project
from golden import Machine
from tpasm import assemble
from tp_isa import F, SECONDARY, encode_direct, encode_opr
from cpu_boot import build_link_image
from scripts.run_link import boot_machine
from tests.fp_boot_artifacts import artifact_directory, run_artifact
from tests.core_edge_utils import BaseCoreRtl
from tests.test_fpu_stack_rtl import BASE, DATA, INITIALISE, seed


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
                    payload = Path(workdir)/'fixture.bin'
                    payload.write_bytes(assemble('stopp')[0])
                    argv = ['run_sim.py', '--top', 't425_top', '--prog',
                            str(payload), '--golden', '--t800', '--t805-fpu',
                            '--steps', '1', '--workdir', workdir]
                    with mock.patch.object(sys, 'argv', argv), \
                            mock.patch.object(run_sim, 'build', return_value='sim'), \
                            mock.patch('scripts.run_link.golden_machine',
                                       return_value=SimpleNamespace(trace=cpu, fp_trace=[record()])), \
                            mock.patch.object(run_sim, 'run', side_effect=rtl_run), \
                            mock.patch('builtins.print'):
                        if emit and not mismatch:
                            run_sim.main()
                        else:
                            with self.assertRaises(SystemExit) as failure:
                                run_sim.main()
                            self.assertEqual(failure.exception.code, 1)

    def test_integer_link_run_does_not_request_fp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / 'program.bin'
            payload.write_bytes(assemble('stopp\n')[0])
            argv = ['run_sim.py', '--top', 't425_top', '--prog', str(payload),
                    '--golden', '--workdir', directory]
            with mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(run_sim, 'build', return_value='sim'), \
                    mock.patch.object(run_sim, 'run', return_value=([], {})) as run, \
                    mock.patch('scripts.run_link.golden_trace', return_value=[]), \
                    mock.patch.object(run_sim, 'compare_fp_files') as compare, \
                    mock.patch('builtins.print'):
                run_sim.main()
            compare.assert_not_called()
            self.assertNotIn('--fp-trace-out', run.call_args.args[3])
            self.assertFalse((Path(directory) / 'golden_fp.jsonl').exists())

    def test_integer_link_memory_mismatch_fails_with_matching_cpu_trace(self):
        for mismatch in (False, True):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as directory:
                payload = Path(directory) / 'program.bin'
                payload.write_bytes(assemble('stopp\n')[0])
                argv = ['run_sim.py', '--top', 't425_top', '--prog', str(payload),
                        '--golden', '--workdir', directory,
                        '--mem-expect', '{"80000fe0":42}']
                memory = {'80000fe0': 43 if mismatch else 42}
                with mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(run_sim, 'build', return_value='sim'), \
                        mock.patch.object(run_sim, 'run', return_value=([], memory)), \
                        mock.patch('scripts.run_link.golden_trace', return_value=[]), \
                        mock.patch('builtins.print'):
                    if mismatch:
                        with self.assertRaises(SystemExit) as failure:
                            run_sim.main()
                        self.assertEqual(failure.exception.code, 1)
                    else:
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


@unittest.skipUnless(shutil.which('g++'), 'g++ is required for harness protocol fixtures')
class TestAsyncFpHarness(unittest.TestCase):
    """Drive the shared production observer with authored issue/completion pin frames.

    The explicit unit driver supplies protocol events, not a CPU model or arithmetic answers.
    This isolates delayed completion, missing pulses and cap draining from RTL
    latency choices, and leaves the CPU and FP JSON writers under test intact.
    """

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='fp-observation-harness-')
        cls.addClassCleanup(cls.work.cleanup)
        directory = Path(cls.work.name)
        cls.exe = directory/'harness'
        build = subprocess.run(['g++', '-std=c++17', '-I', str(ROOT/'tb'),
                                str(ROOT/'tb/tb_fp_observer.cpp'), '-o', str(cls.exe)],
                               capture_output=True, text=True, timeout=30)
        if build.returncode:
            raise AssertionError(build.stdout+build.stderr)

    def issue(self, pc=0x80000070, op=0x8c, owner=0x80001001):
        return {'trace_valid_o': 1, 'fp_trace_valid_o': 1,
                'trace_pc_o': pc, 'trace_op_o': op, 'trace_fn_o': 15,
                'fp_trace_wdesc_o': owner}

    def completion(self, pc=0x80000070, op=0x8c, owner=0x80001001):
        return {'fp_complete_valid_o': 1, 'fp_complete_pc_o': pc,
                'fp_complete_op_o': op, 'fp_trace_wdesc_o': owner,
                'fp_trace_fa_o': 0x3eaaaaab, 'fp_trace_fb_o': 1,
                'fp_trace_fc_o': 2, 'fp_trace_round_o': 0,
                'fp_trace_double_o': 0, 'fp_trace_error_o': 0}

    def run_frames(self, frames, cap=100, cpu=True, fp=True, cycles=20):
        with tempfile.TemporaryDirectory(prefix='fp-observation-frames-') as tmp:
            directory = Path(tmp)
            script, cpu_file, fp_file = (directory/name for name in
                                         ('frames', 'cpu.jsonl', 'fp.jsonl'))
            script.write_text(''.join(' '.join(f'{key}={value}' for key, value in frame.items())
                                      + '\n' for frame in frames))
            command = [str(self.exe), '--max-instructions', str(cap),
                       '--max-cycles', str(cycles)]
            if cpu:
                command += ['--trace-out', str(cpu_file)]
            if fp:
                command += ['--fp-trace-out', str(fp_file)]
            process = subprocess.run(command, env={**os.environ, 'TB_FP_SCRIPT': str(script)},
                                     capture_output=True, text=True, timeout=10)
            read = lambda path: [json.loads(line) for line in path.read_text().splitlines()]
            return process, read(cpu_file) if cpu else [], read(fp_file) if fp else []

    def test_completion_after_integer_commits_keeps_issue_index_and_metadata(self):
        integer = {'trace_valid_o': 1, 'trace_pc_o': 0x80000075,
                   'trace_op_o': 42, 'trace_fn_o': 4}
        process, cpu, fp = self.run_frames([
            integer, self.issue(), integer, integer,
            self.completion(), {'halted_o': 1}])
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(len(cpu), 4)
        self.assertEqual(len(fp), 1)
        self.assertEqual((fp[0]['commit'], fp[0]['pc'], fp[0]['op'], fp[0]['wdesc']),
                         (1, 0x80000070, 0x8c, 0x80001001))
        self.assertEqual(fp[0]['stack'][0], {'bits': 0x3eaaaaab, 'precision': 32})
        self.assertEqual(diff_fp_traces(fp, fp), [])

    def test_same_cycle_issue_completion_and_fp_only_record_count(self):
        frames = [{'trace_valid_o': 1}, {**self.issue(), **self.completion()}]
        for cpu_requested in (False, True):
            process, cpu, fp = self.run_frames(frames, cap=2, cpu=cpu_requested)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(fp[0]['commit'], 1)
            self.assertEqual(len(cpu), 2 if cpu_requested else 0)

    def test_prior_completion_and_next_issue_on_same_cycle_keep_fifo_order(self):
        # Ownership cannot change until the old operation has drained. The
        # shared descriptor port therefore identifies both issues here.
        process, cpu, fp = self.run_frames([
            self.issue(), {**self.issue(pc=0x80000080, op=0x87), **self.completion()},
            self.completion(pc=0x80000080, op=0x87), {'halted_o': 1}])
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(len(cpu), 2)
        self.assertEqual([(r['commit'], r['pc'], r['op']) for r in fp],
                         [(0, 0x80000070, 0x8c), (1, 0x80000080, 0x87)])

    def test_cap_and_halt_drain_completion_under_cpu_hold(self):
        for cap, halt, cpu_requested in ((1, False, True), (100, True, True),
                                         (1, False, False)):
            issued = self.issue()
            issued['halted_o'] = int(halt)
            complete = self.completion()
            complete['require_hold'] = 1
            process, cpu, fp = self.run_frames([issued, {}, complete], cap=cap,
                                              cpu=cpu_requested)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(len(cpu), int(cpu_requested))
            self.assertEqual(fp[0]['commit'], 0)

    def test_invalid_missing_duplicate_or_mismatched_events_fail_closed(self):
        malformed = [([self.completion()], 'without pending issue'),
                     ([{'fp_trace_valid_o': 1}], 'without CPU commit'),
                     ([self.issue(), self.completion(), self.completion()], 'without pending issue')]
        for field in ('fp_complete_pc_o', 'fp_complete_op_o', 'fp_trace_wdesc_o'):
            complete = self.completion()
            complete[field] ^= 1
            malformed.append(([self.issue(), complete], 'metadata'))
        for frames, diagnostic in malformed:
            with self.subTest(frames=frames):
                process, _, _ = self.run_frames(frames)
                self.assertEqual(process.returncode, 1, process.stderr)
                self.assertIn(diagnostic, process.stderr)
        process, _, fp = self.run_frames([self.issue()], cap=1, cycles=4)
        self.assertEqual(process.returncode, 3)
        self.assertIn('Unmatched FP issue', process.stderr)
        self.assertEqual(fp, [])

    def test_extra_commit_during_drain_fails_without_extending_cpu_trace(self):
        process, cpu, _ = self.run_frames([self.issue(), self.issue()], cap=1)
        self.assertEqual(process.returncode, 1)
        self.assertIn('while draining', process.stderr)
        self.assertEqual(len(cpu), 1)

    def test_unrequested_fp_capture_keeps_existing_record_cap(self):
        for cpu_requested in (True, False):
            process, cpu, fp = self.run_frames([self.issue()], cap=1, fp=False,
                                              cpu=cpu_requested)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(len(cpu), int(cpu_requested))
            self.assertEqual(fp, [])

    def test_start_cancels_pending_issue_and_bootstrap_uses_fresh_metadata(self):
        start = {'trace_valid_o': 1, 'trace_fn_o': 15, 'trace_op_o': 0x1ff}
        boot_issue = self.issue(pc=0x80000090, op=0x9f)
        boot_complete = self.completion(pc=0x80000090, op=0x9f)
        for finish_on_start in (False, True):
            handoff = {**start, **(self.completion() if finish_on_start else {})}
            process, cpu, fp = self.run_frames([
                self.issue(), handoff, {**boot_issue, **boot_complete}, {'halted_o': 1}])
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(len(cpu), 3)
            self.assertEqual([r['commit'] for r in fp],
                             [0, 2] if finish_on_start else [2])
            self.assertEqual(fp[-1]['pc'], 0x80000090)


class TestAsyncFpObservationRtl(BaseCoreRtl):
    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def test_final_division_completes_after_record_cap_without_extra_cpu_commit(self):
        source = INITIALISE + seed(DATA, 0x3f800000, 0x40400000)
        source += (f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\n'
                   'divide: fpdiv\nafter: ldc 77\nstopp\n')
        blob, labels = assemble(source)
        program = build_link_image(blob)
        machine, startup_records = boot_machine(program, include_t800_ops=True,
                                                include_t805_fpu=True)
        machine.run(100)
        issue = next(i for i, r in enumerate(machine.trace)
                     if r['pc'] == BASE+labels['divide'])
        expected = next(r for r in machine.fp_trace if r['commit'] == issue)
        for cpu_requested in (False, True):
            with self.subTest(cpu=cpu_requested):
                directory = artifact_directory(self._testMethodName + f'-cpu{int(cpu_requested)}')
                binary, stream, cpu_file, fp_file, pins = (directory/name for name in
                    ('program.bin', 'boot.btl', 'cpu.jsonl', 'fp.jsonl', 'pins.jsonl'))
                binary.write_bytes(blob)
                stream.write_bytes(program.stream)
                command = [self.exe, '--link-stream', str(stream),
                           '--max-instructions', str(issue-startup_records+1),
                           '--max-cycles', '200000', '--fp-trace-out', str(fp_file),
                           '--pins-out', str(pins)]
                if cpu_requested:
                    command += ['--trace-out', str(cpu_file)]
                process = run_artifact(command, directory)
                self.assertEqual(process.returncode, 0, f'{directory}: {process.stdout}{process.stderr}')
                fp = [json.loads(line) for line in fp_file.read_text().splitlines()]
                if not cpu_requested:
                    self.assertFalse(cpu_file.exists())
                self.assertEqual(fp[-1], expected)
                self.assertEqual(fp[-1]['stack'][0], {'bits': 0x3eaaaaab, 'precision': 32})
                self.assertEqual(len(fp), sum(r['commit'] <= issue for r in machine.fp_trace))
                if cpu_requested:
                    cpu = [json.loads(line) for line in cpu_file.read_text().splitlines()]
                    self.assertEqual(len(cpu), issue+1)
                    self.assertEqual(cpu, json.loads(json.dumps(project(machine.trace[:issue+1]))))
                    self.assertEqual(cpu[-1]['pc'], BASE+labels['divide'])

    def test_start_cancels_division_then_bootstrap_fp_initialises_safely(self):
        marker = 0x80000700
        source = (f'ldc {marker}\nldnl 0\ncj first\n'
                  'bootstrap: ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
                  'fpldzerodb\nfptesterr\ntesterr\nstopp\n'
                  f'first: ldc 1\nldc {marker}\nstnl 0\n'
                  'ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
                  f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\n'
                  'cancelled: fpdiv\nstart\n')
        blob, labels = assemble(source)
        # The cold loader seeds data through CPU stores. The warm loader
        # receives only the raw code, without the old padded data/flag image:
        # RAM700 and DATA survive START and the second physical count-load.
        program = build_link_image(blob, software_setup=seed(marker, 0) +
                                   seed(DATA, 0x3f800000, 0x40400000))
        warm = build_link_image(blob)
        self.assertLess(BASE+len(blob), DATA)
        machine, _ = boot_machine(program, include_t800_ops=True,
                                  include_t805_fpu=True, bootstrap_polling=True)
        for _ in range(100):
            machine.step()
            if machine.bootstrap_waiting:
                break
        self.assertTrue(machine.bootstrap_waiting)
        self.assertEqual(machine.mem.r32(marker), 1)
        machine, _ = boot_machine(warm, machine=machine)
        self.assertEqual(machine.mem.r32(marker), 1)
        machine.run(100)
        self.assertTrue(machine.halted)
        directory = artifact_directory(self._testMethodName)
        binary, stream, warm_stream, cpu_file, fp_file, pins = (directory/name for name in
            ('program.bin', 'boot.btl', 'warm.btl', 'cpu.jsonl', 'fp.jsonl', 'pins.jsonl'))
        binary.write_bytes(blob)
        (directory/'warm.bin').write_bytes(blob)
        stream.write_bytes(program.stream)
        warm_stream.write_bytes(warm.stream)
        process = run_artifact([
            self.exe, '--link-stream', str(stream), '--boot-runs', '2',
            '--reboot-stream', str(warm_stream), '--max-instructions', '100',
            '--max-cycles', '200000', '--trace-out', str(cpu_file),
            '--fp-trace-out', str(fp_file), '--pins-out', str(pins)], directory)
        self.assertEqual(process.returncode, 0, f'{directory}: {process.stdout}{process.stderr}')
        cpu = [json.loads(line) for line in cpu_file.read_text().splitlines()]
        fp = [json.loads(line) for line in fp_file.read_text().splitlines()]
        self.assertEqual(cpu, json.loads(json.dumps(project(machine.trace))))
        self.assertEqual(sum(r['fn'] == 15 and r['op'] == 0x1ff for r in cpu), 1)
        # Bootstrap code reuses MemStart addresses; identify the actual
        # cancelled FP instruction as well as its address.
        cancelled_pc, cancelled_op = BASE+labels['cancelled'], SECONDARY['fpdiv']
        self.assertEqual(sum(r['pc'] == cancelled_pc and r['fn'] == 15 and
                             r['op'] == cancelled_op for r in cpu), 1)
        self.assertFalse(any(r['pc'] == cancelled_pc and r['op'] == cancelled_op
                             for r in fp))
        boot_index = next(i for i, r in enumerate(cpu) if r['pc'] == BASE+labels['bootstrap'])
        bootstrap = [r for r in fp if r['commit'] >= boot_index]
        expected_bootstrap = [r for r in machine.fp_trace if r['commit'] >= boot_index]
        identity = ('version', 'commit', 'pc', 'op', 'wdesc', 'rounding', 'error')
        self.assertEqual([{key: r[key] for key in identity} for r in bootstrap],
                         [{key: r[key] for key in identity} for r in expected_bootstrap])
        # The instruction-level model finishes DIV atomically. Hardware START
        # cancels the outstanding job before it replaces the explicitly loaded
        # SN operands [3.0, 1.0, 0.0]. Check that retained bank and each zero
        # push independently, rather than importing the model's completed 1/3.
        retained_transitions = ((0x40400000, 0x3f800000, 0),
                                (0, 0x40400000, 0x3f800000),
                                (0, 0, 0x40400000),
                                (0, 0, 0))
        self.assertEqual([r['stack'] for r in bootstrap[:4]],
                         [[{'bits': bits, 'precision': 32} for bits in bank]
                          for bank in retained_transitions])
        # Three software pushes now define every slot, so full atomic-golden
        # state comparisons are valid again, including DB tagging and controls.
        self.assertEqual(bootstrap[3:], expected_bootstrap[3:])
        self.assertEqual([r['op'] for r in bootstrap], [0xab, 0x9f, 0x9f, 0x9f, 0xa0, 0x9c])
        self.assertEqual(bootstrap[-1]['stack'][0], {'bits': 0, 'precision': 64})
        self.assertFalse(bootstrap[-1]['error'])
        self.assertEqual(diff_fp_traces(bootstrap, bootstrap), [])
