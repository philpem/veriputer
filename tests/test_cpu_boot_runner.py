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
from tests.test_sim_t425 import LINK_BOOT_CORPUS, uses_link_boot
from cpu_boot import build_link_program


class TestCpuBootRunner(unittest.TestCase):
    def test_explicit_corpus_boundary(self):
        self.assertEqual(len(LINK_BOOT_CORPUS), 17)
        for name in LINK_BOOT_CORPUS:
            self.assertTrue(uses_link_boot(Path('tests/asm') / name))
            self.assertFalse(uses_link_boot(Path('tests/channels') / name))
        for name in ('sec_start.asm', 'sec_analyse.asm', 'sec_event.asm', 'timeslice_j.asm', 'sec_t800_move2d.asm'):
            self.assertFalse(uses_link_boot(Path('tests/asm') / name))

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

    def test_link_mode_preserves_full_trace_params_and_memory_checks(self):
        expected = [{'pc': 0x80000070, 'fn': 13, 'op': 0, 'A': 0, 'B': 0,
                     'C': 0, 'Wptr': 0x80001000, 'writes': []}]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            payload = directory / 'program.bin'
            payload.write_bytes(b'\x40')
            argv = ['run_sim', '--top', 't425_top', '--cpu-boot', 'link', '--golden',
                    '--prog', str(payload), '--entry', '0x80000070', '--steps', '2',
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
                    self.assertEqual(golden.call_args.kwargs, dict(device_id=3, include_t800_ops=True))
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
