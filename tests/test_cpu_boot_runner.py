"""CPU link-boot migration retains full comparison and explicit scope."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from scripts import run_sim, run_link
from tests.test_sim_t425 import (LINK_BOOT_CORPUS, LINK_BOOT_SCHEDULER,
                                 LINK_BOOT_TIMER, LINK_BOOT_CONTROLS, LINK_BOOT_EXTENSIONS,
                                 LINK_BOOT_SOFT_CHANNELS, uses_link_boot)
from cpu_boot import build_link_program


class TestCpuBootRunner(unittest.TestCase):
    def test_host_and_timer_routes_default_to_memstart(self):
        for top in ('boot', 'boot_serial', 'timer'):
            with self.subTest(top=top), tempfile.TemporaryDirectory() as temporary:
                binary = Path(temporary) / 'program.bin'
                binary.write_bytes(b'\x40')
                arguments = ['run_sim', '--top', top, '--prog', str(binary),
                             '--workdir', temporary]
                with mock.patch.object(sys, 'argv', arguments), \
                        mock.patch.object(run_sim, 'build', return_value='sim'), \
                        mock.patch.object(run_sim, 'run', return_value=([], {})) as run, \
                        mock.patch.object(run_sim.subprocess, 'run') as process, \
                        redirect_stdout(io.StringIO()):
                    process.return_value = mock.Mock(returncode=0, stdout='', stderr='')
                    run_sim.main()
                options = process.call_args.args[0] if top == 'timer' else run.call_args.args[3]
                self.assertEqual(options[options.index('--entry') + 1], '0x80000070')
                if top == 'timer':
                    self.assertEqual(options[options.index('--mem-base') + 1], '0x80000070')

    def test_network_corpus_routes_are_explicit_and_directory_scoped(self):
        from tests.network_boot_corpus import (LINK_PAIR_CORPUS, ROM_PAIR_CORPUS,
                                               uses_network_boot)
        self.assertEqual(len(LINK_PAIR_CORPUS), 3)
        self.assertEqual(ROM_PAIR_CORPUS, {'four_link_concurrent.asm'})
        for directory, names in (('channels', LINK_PAIR_CORPUS), ('asm', ROM_PAIR_CORPUS)):
            for name in names:
                self.assertTrue(uses_network_boot(Path('tests') / directory / name))
                self.assertFalse(uses_network_boot(Path('tests/unreviewed') / name))
                self.assertFalse(uses_link_boot(Path('tests') / directory / name))
            self.assertFalse(uses_network_boot(Path('tests') / directory / 'unreviewed.asm'))

    def test_soc_routes_send_real_streams_and_keep_both_trace_comparisons(self):
        from cpu_boot import build_link_image_at_entry
        for top in ('soc2', 'soc2_boot'):
            for mismatch in (False, True):
                with self.subTest(top=top, mismatch=mismatch), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary)
                    payloads = (b'\x40\x21\xf5', b'\x41\x21\xf5')
                    binaries = [directory / f'body{i}.bin' for i in range(2)]
                    for binary, payload in zip(binaries, payloads):
                        binary.write_bytes(payload)
                    records = [{'pc': 0x80000070, 'fn': 4, 'op': 0, 'A': 0,
                                'B': 0, 'C': 0, 'Wptr': 0x80001000, 'writes': []}]
                    for index in range(2):
                        (directory / f'golden{index}.jsonl').write_text(json.dumps(records[0]) + '\n')
                    rtl1 = [dict(records[0], A=99)] if mismatch else records
                    arguments = ['run_sim', '--top', top, '--golden',
                                 '--prog', str(binaries[0]), '--prog2', str(binaries[1]),
                                 '--wptr', '0x80001000', '--wptr2', '0x80001000',
                                 '--steps', '9', '--workdir', temporary]
                    with mock.patch.object(sys, 'argv', arguments), \
                            mock.patch.object(run_sim.subprocess, 'run') as golden, \
                            mock.patch.object(run_sim, 'build', return_value='sim'), \
                            mock.patch.object(run_sim, 'run_two', return_value=(records, {}, rtl1, {})) as run, \
                            redirect_stdout(io.StringIO()):
                        if mismatch:
                            with self.assertRaises(SystemExit) as error:
                                run_sim.main()
                            self.assertEqual(error.exception.code, 1)
                        else:
                            run_sim.main()
                    options = run.call_args.args[2]
                    self.assertNotIn('--mem-load', options)
                    self.assertNotIn('--mem-load2', options)
                    count = 2 if top == 'soc2' else 1
                    for index in range(count):
                        flag = '--link-stream' if index == 0 else '--link-stream2'
                        stream = Path(options[options.index(flag) + 1])
                        self.assertEqual(stream.read_bytes(), build_link_image_at_entry(payloads[index]).stream)
                    self.assertEqual('--boot-core1' in options, top == 'soc2_boot')
                    self.assertEqual('--link-stream2' in options, top == 'soc2')
                    self.assertIn('--bin0', golden.call_args.args[0])
                    self.assertIn('--bin1', golden.call_args.args[0])

    def test_explicit_corpus_boundary(self):
        self.assertEqual(len(LINK_BOOT_CORPUS), 17)
        for name in LINK_BOOT_CORPUS:
            self.assertTrue(uses_link_boot(Path('tests/asm') / name))
            self.assertFalse(uses_link_boot(Path('tests/channels') / name))
        for name in ('four_link_concurrent.asm',):
            self.assertFalse(uses_link_boot(Path('tests/asm') / name))

    def test_scheduler_and_timer_selection_is_explicit_and_directory_scoped(self):
        self.assertEqual(len(LINK_BOOT_SCHEDULER), 5)
        self.assertEqual(len(LINK_BOOT_TIMER), 9)
        for group, names in (('sched', LINK_BOOT_SCHEDULER), ('timer', LINK_BOOT_TIMER)):
            for name in names:
                with self.subTest(group=group, source=name):
                    self.assertTrue(uses_link_boot(Path('tests') / group / name))
                    self.assertFalse(uses_link_boot(Path('tests/asm') / name))
                    self.assertFalse(uses_link_boot(Path('tests/channels') / name))
            # New files require their own review; directory membership alone
            # must not silently migrate pin/timer-phase-sensitive fixtures.
            self.assertFalse(uses_link_boot(Path('tests') / group / 'unreviewed.asm'))
        for name in ('four_link_concurrent.asm',):
            self.assertFalse(uses_link_boot(Path('tests/asm') / name))

    def test_soft_channel_selection_is_explicit_and_directory_scoped(self):
        self.assertEqual(len(LINK_BOOT_SOFT_CHANNELS), 8)
        for name in LINK_BOOT_SOFT_CHANNELS:
            self.assertTrue(uses_link_boot(Path('tests/channels') / name))
            self.assertFalse(uses_link_boot(Path('tests/asm') / name))
        for name in ('hard_enbc_disc.asm', 'hard_loopback.asm', 'hard_resetch.asm',
                     'unreviewed.asm'):
            self.assertFalse(uses_link_boot(Path('tests/channels') / name))

    def test_extension_corpus_is_explicit(self):
        self.assertEqual(LINK_BOOT_EXTENSIONS, {'sec_t800_move2d.asm'})
        self.assertTrue(uses_link_boot(Path('tests/asm/sec_t800_move2d.asm')))
        self.assertFalse(uses_link_boot(Path('tests/channels/sec_t800_move2d.asm')))

    def test_qualified_control_corpus_is_explicit(self):
        self.assertEqual(len(LINK_BOOT_CONTROLS), 9)
        for name in LINK_BOOT_CONTROLS:
            self.assertTrue(uses_link_boot(Path('tests/asm') / name))
            self.assertFalse(uses_link_boot(Path('tests/channels') / name))
        self.assertFalse(uses_link_boot(Path('tests/asm/unreviewed-control.asm')))

    def test_link_mode_rejects_unsupported_flags_before_build(self):
        for extra in (['--loopback'], ['--analyse'], ['--eventreq-delay', '1'],
                      ['--build-only'], ['--t805-fpu'], ['--raw-prog', 'other'],
                      ['--entry', '0x80000000'], ['--link', '4']):
            with self.subTest(extra=extra), mock.patch.object(sys, 'argv', [
                    'run_sim', '--top', 't425_top', '--cpu-boot', 'link', '--golden',
                    '--prog', 'unused', '--entry', '0x80000070', *extra]), \
                    mock.patch.object(run_sim, 'build') as build, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    run_sim.main()
                self.assertEqual(raised.exception.code, 2)
                build.assert_not_called()

    def test_raw_analyse_requires_explicit_relocation_acknowledgement(self):
        for options, message in (
                (['--analyse'], '--relocatable-payload'),
                (['--boot-runs', '2', '--errorin'], 'inactive service pins'),
                (['--boot-runs', '2', '--entry', '0x80000080'], 'MemStart'),
                (['--cpu-boot', 'legacy', '--boot-runs', '2'], "invalid choice: 'legacy'"),
                (['--relocatable-payload'], 'only valid for cold Analyse'),
                (['--cpu-boot', 'legacy', '--analyse', '--relocatable-payload'],
                 "invalid choice: 'legacy'")):
            with self.subTest(options=options):
                output = io.StringIO()
                with mock.patch.object(sys, 'argv', [
                        'run_sim', '--top', 't425_top', '--cpu-boot', 'link',
                        '--golden', '--prog', 'unused', '--entry', '0x80000070', *options]),                         mock.patch.object(run_sim, 'build') as builder, redirect_stderr(output):
                    with self.assertRaises(SystemExit) as error:
                        run_sim.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn(message, output.getvalue())
                builder.assert_not_called()

    def test_acknowledged_analyse_reports_actual_relocated_body_entry(self):
        expected = [{'pc': 0x80000070, 'fn': 0, 'op': 0, 'A': 0, 'B': 0,
                     'C': 0, 'Wptr': 0x80001000, 'writes': []}]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            binary = directory / 'body.bin'
            binary.write_bytes(b'\x40')
            arguments = ['run_sim', '--top', 't425_top', '--cpu-boot', 'link',
                         '--golden', '--prog', str(binary), '--entry', '0x80000070',
                         '--analyse', '--relocatable-payload', '--workdir', temporary]
            with mock.patch.object(sys, 'argv', arguments),                     mock.patch.object(run_link, 'golden_trace', return_value=expected) as golden,                     mock.patch.object(run_sim, 'build', return_value='sim'),                     mock.patch.object(run_sim, 'run', return_value=(expected, {})) as run,                     redirect_stdout(io.StringIO()):
                run_sim.main()
            program = golden.call_args.args[0]
            self.assertEqual(program.payload, b'\x40')
            self.assertGreater(program.entry_pc, 0x80000070)
            self.assertTrue(program.primary.endswith(program.payload))
            self.assertTrue(golden.call_args.kwargs['analyse_from_reset'])
            options = run.call_args.args[3]
            self.assertEqual(options[options.index('--test-entry') + 1], hex(program.entry_pc))
            self.assertEqual(options[options.index('--entry-visits') + 1], '1')
            self.assertEqual(options[options.index('--analyse-at-reset') + 1], '1')
            self.assertNotIn('--boot-exit-pc', options)

    def test_link_mode_preserves_full_trace_params_and_memory_checks(self):
        expected = [{'pc': 0x80000070, 'fn': 13, 'op': 0, 'A': 0, 'B': 0,
                     'C': 0, 'Wptr': 0x80001000, 'writes': []}]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            payload = directory / 'program.bin'
            payload.write_bytes(b'\x40')
            argv = ['run_sim', '--top', 't425_top', '--golden',
                    '--prog', str(payload), '--steps', '2',
                    '--device-id', '3', '--t800', '--link', '2', '--workdir', temporary,
                    '--mem-expect', '{"80000ffc":42}']
            for memory, status in (({'80000ffc': 42}, None), ({'80000ffc': 43}, 1)):
                with self.subTest(memory=memory), mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(run_link, 'golden_trace', return_value=expected) as golden, \
                        mock.patch.object(run_sim, 'build', return_value='sim') as build, \
                        mock.patch.object(run_sim, 'run', return_value=(expected, memory)) as run, \
                        redirect_stdout(io.StringIO()):
                    if status is None:
                        run_sim.main()
                    else:
                        with self.assertRaises(SystemExit) as raised:
                            run_sim.main()
                        self.assertEqual(raised.exception.code, status)
                    self.assertEqual(golden.call_args.args[0].payload, b'\x40')
                    self.assertEqual(golden.call_args.args[1:], (2, 2))
                    self.assertEqual(golden.call_args.kwargs, dict(device_id=3, include_t800_ops=True,
                                                                             analyse=False, error_in=False, event_req=False,
                                                                             analyse_from_reset=False))
                    self.assertEqual(build.call_args.args[0], 'cpu_link_boot')
                    self.assertIn('-GINCLUDE_T800_OPS=1', build.call_args.kwargs['genvars'])
                    self.assertEqual(run.call_args.args[0], 'cpu_link_boot')
                    self.assertNotIn('--mem-load', run.call_args.args[3])
                    self.assertEqual(json.loads((directory / 'golden.jsonl').read_text()), expected[0])

    def test_link_golden_preserves_identity_and_t800_options(self):
        program = build_link_program('lddevid\nstl -1\nldc 7\ndup\nstl -2\nstopp')
        records = run_link.golden_trace(program, 30, device_id=3, include_t800_ops=True)
        self.assertTrue(any([0x80000ffc, 0, 3] in record['writes'] for record in records))
        self.assertTrue(any([0x80000ff8, 0, 7] in record['writes'] for record in records))
