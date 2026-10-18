"""Real boot preserves FP ownership, global indices and completion draining."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from cpu_boot import build_link_program, MEM_START
from scripts.run_link import boot_machine
from scripts.run_sim import build, diff_traces, project
from tests.fp_boot_artifacts import artifact_directory, run_artifact


SOURCE = ('ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
          'ldc 0x3f800000\nldc 0x80000400\nstnl 0\n'
          'ldc 0x40400000\nldc 0x80000404\nstnl 0\n'
          'ldc 0x80000400\nfpldnlsn\nldc 0x80000404\nfpldnlsn\n'
          'divide:fpdiv\nafter:ldc 77\nstopp\n')


class TestFpBootOracle(unittest.TestCase):
    def test_fpu_link_cli_cpu_agreement_cannot_mask_fp_mismatch(self):
        from scripts import run_sim
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            program = directory / 'program.bin'
            program.write_bytes(build_link_program(SOURCE).payload)
            def run_model(top, executable, work, options):
                records = [json.loads(line) for line in (directory / 'golden.jsonl').read_text().splitlines()]
                frames = [json.loads(line) for line in (directory / 'golden_fp.jsonl').read_text().splitlines()]
                self.assertTrue(frames)
                frames[-1]['error'] = not frames[-1]['error']
                Path(options[options.index('--fp-trace-out') + 1]).write_text(
                    ''.join(json.dumps(row) + '\n' for row in frames))
                return records, {}
            arguments = ['run_sim', '--top', 't425_top', '--cpu-boot', 'link', '--golden',
                         '--entry', hex(MEM_START), '--t800', '--t805-fpu',
                         '--prog', str(program), '--steps', '100', '--workdir', temporary]
            with mock.patch.object(sys, 'argv', arguments), \
                    mock.patch.object(run_sim, 'build', return_value='model'), \
                    mock.patch.object(run_sim, 'run', side_effect=run_model), \
                    mock.patch.object(run_sim, 'compare_fp_files', wraps=run_sim.compare_fp_files) as compare, \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    run_sim.main()
            self.assertEqual(error.exception.code, 1)
            compare.assert_called_once_with(str(directory / 'rtl_fp.jsonl'), str(directory / 'golden_fp.jsonl'))

    def test_boot_preserves_retained_fp_bank_until_payload_initialisation(self):
        program = build_link_program(SOURCE)
        machine, startup = boot_machine(program, include_t800_ops=True,
                                        include_t805_fpu=True, bootstrap_polling=True)
        self.assertGreater(startup, 0)
        self.assertEqual(machine.fp_trace, [], 'integer startup must not initialise FP')
        machine.run(100)
        self.assertTrue(machine.halted)
        self.assertTrue(all(row['commit'] >= startup for row in machine.fp_trace))
        warm_program = build_link_program(
            'ldc 0x9c\nfpentry\nfpldzerosn\nfpldzerosn\nfpldzerosn\n'
            'ldc 0x23\nfpentry\nldc 5\nfpentry\nstart\n')
        warm, _ = boot_machine(warm_program, include_t800_ops=True,
                               include_t805_fpu=True, bootstrap_polling=True)
        for _ in range(30):
            warm.step()
            if warm.bootstrap_waiting:
                break
        self.assertTrue(warm.bootstrap_waiting)
        retained, frames = warm.fpu.snapshot(), len(warm.fp_trace)
        self.assertTrue(retained['error'])
        self.assertEqual(retained['rounding'], 'negative')
        boot_machine(warm_program, machine=warm)
        self.assertEqual(warm.fpu.snapshot(), retained)
        self.assertEqual(len(warm.fp_trace), frames)
        with self.assertRaisesRegex(ValueError, 'actual START'):
            boot_machine(program, machine=machine)


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestFpBootHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                               include_t805_fpu=True)
        cls.disabled = build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'])

    def test_all_boot_links_keep_global_issue_indices_and_drain_without_cpu_file(self):
        program = build_link_program(SOURCE)
        for link in range(4):
            with self.subTest(link=link):
                machine, startup = boot_machine(program, link, include_t800_ops=True,
                                                include_t805_fpu=True)
                machine.run(100)
                divide = next(i for i, row in enumerate(machine.trace)
                              if row['pc'] == program.labels['divide'])
                expected_fp = [row for row in machine.fp_trace if row['commit'] <= divide]
                directory = artifact_directory(self.id() + '/' + str(link))
                stream, output = directory / 'boot.btl', directory / 'fp.jsonl'
                stream.write_bytes(program.stream)
                command = [str(self.executable), '--link-stream', str(stream),
                           '--boot-link', str(link), '--max-instructions', str(divide - startup + 1),
                           '--max-cycles', '200000', '--fp-trace-out', str(output)]
                if link == 0:
                    command += ['--trace-out', str(directory / 'cpu.jsonl')]
                result = run_artifact(command, directory)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                fp = [json.loads(line) for line in output.read_text().splitlines()]
                # The initialisation sequence qualifies every architectural
                # slot before the final asynchronous division observation.
                self.assertEqual(fp[-1], expected_fp[-1])
                self.assertEqual(len(fp), len(expected_fp))
                self.assertEqual(fp[-1]['commit'], divide)
                self.assertEqual(fp[-1]['stack'][0], {'bits': 0x3eaaaaab, 'precision': 32})
                if link == 0:
                    cpu = [json.loads(line) for line in (directory / 'cpu.jsonl').read_text().splitlines()]
                    self.assertEqual(diff_traces(project(cpu), project(machine.trace[:divide + 1])), [])
                    self.assertEqual(cpu[-1]['pc'], program.labels['divide'])
                else:
                    self.assertFalse((directory / 'cpu.jsonl').exists())

    def test_disabled_fpu_fails_after_real_startup_before_fp_commit(self):
        program = build_link_program('ldc 0x9c\nfpentry\nstopp\n')
        machine, startup = boot_machine(program, include_t800_ops=True)
        machine.step()
        directory = artifact_directory(self.id())
        stream, trace = directory / 'boot.btl', directory / 'cpu.jsonl'
        stream.write_bytes(program.stream)
        result = run_artifact([str(self.disabled), '--link-stream', str(stream),
                               '--max-instructions', '3', '--max-cycles', '200000',
                               '--trace-out', str(trace)], directory)
        self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
        actual = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual(len(actual), startup + 1)
        self.assertEqual(diff_traces(project(actual), project(machine.trace)), [])

    def test_body_cap_at_start_rejects_before_any_warm_body_commit(self):
        program = build_link_program(
            'ldc 0x80000300\nldnl 0\ncj first\nstopp\n'
            'first:ldc 1\nldc 0x80000300\nstnl 0\nstart\n')
        machine, startup = boot_machine(program, include_t800_ops=True,
                                        include_t805_fpu=True, bootstrap_polling=True)
        for _ in range(30):
            machine.step()
            if machine.bootstrap_waiting:
                break
        self.assertTrue(machine.bootstrap_waiting)
        directory = artifact_directory(self.id())
        stream, trace = directory / 'boot.btl', directory / 'cpu.jsonl'
        stream.write_bytes(program.stream)
        result = run_artifact([str(self.executable), '--link-stream', str(stream),
                               '--boot-runs', '2', '--max-instructions', str(len(machine.trace) - startup),
                               '--max-cycles', '200000', '--trace-out', str(trace)], directory)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('body limit reached at START', result.stderr)
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual(diff_traces(project(records), project(machine.trace)), [])
        self.assertEqual((records[-1]['fn'], records[-1]['op']), (15, 0x1ff))

    def test_boot_controls_reject_malformed_or_unanchored_options(self):
        for options in (['--boot-link'], ['--boot-runs'], ['--reboot-stream'],
                        ['--boot-link', '0'], ['--boot-link', '4'],
                        ['--link-stream', 'unused', '--boot-runs', '2junk']):
            with self.subTest(options=options):
                result = subprocess.run([str(self.executable), *options], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_cli_checks_both_full_observation_streams_after_link3_boot(self):
        directory = artifact_directory(self.id())
        source = directory / 'program.bin'
        source.write_bytes(build_link_program(SOURCE).payload)
        result = run_artifact([
            sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/run_sim.py'),
            '--top', 't425_top', '--cpu-boot', 'link', '--t800', '--t805-fpu',
            '--link', '3', '--entry', hex(MEM_START), '--prog', str(source), '--steps', '100', '--golden',
            '--workdir', str(directory)], directory, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS', result.stdout)
        actual = [json.loads(line) for line in (directory / 'rtl.jsonl').read_text().splitlines()]
        expected = [json.loads(line) for line in (directory / 'golden.jsonl').read_text().splitlines()]
        self.assertEqual(diff_traces(project(actual), project(expected)), [])
        self.assertEqual(sum(row['pc'] == MEM_START for row in actual), 2)
        fp = [json.loads(line) for line in (directory / 'rtl_fp.jsonl').read_text().splitlines()]
        gold_fp = [json.loads(line) for line in (directory / 'golden_fp.jsonl').read_text().splitlines()]
        self.assertEqual(fp, gold_fp)
