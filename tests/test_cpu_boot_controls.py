"""Qualified service-pin and debugger entry paths use genuine boot."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from cpu_boot import (MEM_START, build_analyse_link_image,
                      build_link_image_at_entry, link_loader_exit_pc)
from scripts.run_link import golden_trace
from scripts.run_sim import build, diff_traces, project
from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]


class TestControlBootImages(unittest.TestCase):
    def test_debug_entry_preserves_raw_bytes_and_guards_primary_alias(self):
        body, _ = assemble('ldc 42\nstopp\n')
        program = build_link_image_at_entry(body, MEM_START + 16)
        self.assertEqual(program.payload[16:], body)
        self.assertEqual(program.entry_pc, MEM_START + 16)
        self.assertEqual(program.entry_visits, 1)
        startup = golden_trace(program, 0)
        self.assertEqual(startup[-1]['pc'], MEM_START)
        self.assertEqual(startup[-1]['fn'], 0)
        self.assertGreater(link_loader_exit_pc(program), program.loader_pc)
        with self.assertRaises(ValueError):
            build_link_image_at_entry(body, MEM_START + 1)

    def test_cold_analyse_uses_real_reset_latch_and_no_descheduling_setup(self):
        body, _ = assemble('testpranal\nstl -8\nend:j end\nldc 99\nstl -9\n')
        with self.assertRaisesRegex(ValueError, 'relocatable=True'):
            build_analyse_link_image(body)
        program = build_analyse_link_image(body, relocatable=True)
        records = golden_trace(program, 40, analyse=True, analyse_from_reset=True)
        self.assertEqual(program.loader, b'')
        self.assertEqual(program.stream[0], len(program.primary))
        body_start = next(i for i, row in enumerate(records) if row['pc'] == program.entry_pc)
        self.assertTrue(all(row['fn'] != 0 for row in records[:body_start]))
        self.assertEqual(records[body_start]['A'], 1)
        self.assertEqual(records[-1]['fn'], 0)
        self.assertFalse(any(row['op'] == 99 and row['fn'] == 4 for row in records))


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestControlBootRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = build('cpu_link_boot')
        cls.t800_executable = build('cpu_link_boot', genvars=['-GINCLUDE_T800_OPS=1'])

    def run_fixture(self, name):
        source = (ROOT / 'tests/asm' / (name + '.asm')).read_text()
        body, _ = assemble(source)
        t800 = name == 'sec_t800_move2d'
        executable = self.t800_executable if t800 else self.executable
        boot_runs = 2 if name == 'sec_start' else 1
        analyse = name == 'sec_analyse'
        errorin = name == 'sec_errorin'
        eventreq = name == 'sec_event'
        link = 3 if name == 'sec_testreg' else 0
        program = (build_analyse_link_image(body, relocatable=True) if analyse else
                   build_link_image_at_entry(body, MEM_START + (16 if name == 'sec_debug' else 0)))
        steps = int(re.search(r';\s*steps=(\d+)', source)[1])
        artifacts = ROOT / 'sim/build/cpu-control-boot'
        artifacts.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=name + '-', dir=artifacts))
        image, trace = directory / 'boot.btl', directory / 'rtl.jsonl'
        image.write_bytes(program.stream)
        command = [str(executable), '--link-stream', str(image), '--link', str(link),
                   '--test-entry', hex(program.entry_pc), '--entry-visits', '1',
                   '--steps', str(steps), '--max-cycles', '1000000',
                   '--trace-out', str(trace), '--mem-out', str(directory / 'mem.json'),
                   '--analyse', str(int(analyse)), '--errorin', str(int(errorin)),
                   '--eventreq', str(int(eventreq))]
        command += (['--analyse-at-reset', '1'] if analyse else
                    ['--boot-exit-pc', hex(link_loader_exit_pc(program))])
        if boot_runs == 2:
            command += ['--boot-runs', '2']
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        (directory / 'run.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        expected = golden_trace(program, steps, link, analyse=analyse,
                                error_in=errorin, event_req=eventreq,
                                analyse_from_reset=analyse, boot_runs=boot_runs, include_t800_ops=t800)
        (directory / 'golden.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in expected))
        self.assertEqual(diff_traces(project(records), expected), [])
        return program, records, result.stdout

    def test_debug_entry_keeps_complete_body_budget(self):
        program, records, output = self.run_fixture('sec_debug')
        self.assertIn('test_records=90 ', output)
        loader = next(i for i, row in enumerate(records) if row['pc'] == program.loader_pc)
        first_body = next(i for i, row in enumerate(records) if row['pc'] == program.entry_pc)
        self.assertGreater(first_body, loader)

    def test_t800_move2d_keeps_raw_body_and_literal_destination_bytes(self):
        program, records, output = self.run_fixture('sec_t800_move2d')
        body = records[len(golden_trace(program, 0, include_t800_ops=True)):]
        self.assertEqual(body[0]['pc'], program.entry_pc)
        self.assertIn('test_records=200 ', output)
        moves = [row for row in body if row['fn'] == 15 and row['op'] in (0x5c, 0x5d)]
        self.assertEqual([row['op'] for row in moves], [0x5c, 0x5d])
        self.assertEqual(moves[0]['Wptr'], 0x80000f80)
        destinations = [(address, value) for address, old, value in moves[0]['writes']]
        self.assertEqual(destinations, [(0x80000f88, 1), (0x80000f89, 2),
                                        (0x80000f8a, 3), (0x80000f8c, 5),
                                        (0x80000f8d, 6), (0x80000f8e, 7)])
        self.assertEqual(moves[1]['writes'], [[0x80000f89, 0xff, 2],
                                            [0x80000f8b, 0xff, 4]])

    def test_start_consumes_second_stream_and_preserves_ram_flag(self):
        program, records, output = self.run_fixture('sec_start')
        self.assertIn('boot_runs=2', output)
        self.assertIn('sent_bytes=' + str(2 * len(program.stream)), output)
        starts = [i for i, row in enumerate(records) if row['fn'] == 15 and row['op'] == 0x1ff]
        self.assertEqual(len(starts), 1)
        start = starts[0]
        self.assertEqual(sum(row['pc'] == program.loader_pc for row in records), 2)
        self.assertTrue(any(row['pc'] == program.loader_pc for row in records[start + 1:]))
        self.assertEqual([(old, value) for row in records for address, old, value in row['writes']
                          if address == 0x80000100], [(0, 1)])
        self.assertEqual((records[-1]['fn'], records[-1]['op']), (15, 0x15))

    def test_truncated_warm_stream_cannot_pass(self):
        body, _ = assemble((ROOT / 'tests/asm/sec_start.asm').read_text())
        program = build_link_image_at_entry(body)
        directory = ROOT / 'sim/build/cpu-control-boot/start-truncated'
        directory.mkdir(parents=True, exist_ok=True)
        initial, warm = directory / 'boot.btl', directory / 'warm.btl'
        initial.write_bytes(program.stream)
        warm.write_bytes(program.stream[:-1])
        trace = directory / 'rtl.jsonl'
        result = subprocess.run([str(self.executable), '--link-stream', str(initial),
                                 '--reboot-stream', str(warm), '--boot-runs', '2',
                                 '--boot-exit-pc', hex(link_loader_exit_pc(program)),
                                 '--test-entry', hex(program.entry_pc), '--entry-visits', '1',
                                 '--steps', '40', '--max-cycles', '100000',
                                 '--trace-out', str(trace)], capture_output=True, text=True, timeout=30)
        (directory / 'run.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('timeout or unconsumed stream', result.stderr)
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual(sum(row['fn'] == 15 and row['op'] == 0x1ff for row in records), 1)
        self.assertEqual(sum(row['pc'] == program.loader_pc for row in records), 2)
        self.assertFalse(any(row['fn'] == 15 and row['op'] == 0x15 for row in records))

    def test_qualified_pins_and_unused_boot_channel(self):
        for name in ('sec_analyse', 'sec_errorin', 'sec_event', 'sec_testreg'):
            with self.subTest(source=name):
                program, records, _ = self.run_fixture(name)
                if name == 'sec_analyse':
                    reads = [row for row in records if row['fn'] == 15 and row['op'] == 0x2a]
                    self.assertEqual([row['A'] for row in reads], [1])
                    self.assertFalse(any(row['fn'] == 13 and row['op'] == 1 for row in records))
                    self.assertFalse(any(row['fn'] == 4 and row['op'] == 0x2222 for row in records))
                elif name == 'sec_errorin':
                    self.assertEqual([row['A'] for row in records
                                      if row['fn'] == 15 and row['op'] == 0x29], [1])
                    self.assertEqual([row['A'] for row in records
                                      if row['fn'] == 15 and row['op'] == 0x59], [0])
                elif name == 'sec_event':
                    self.assertTrue(any(value == 0x12345678 for row in records
                                        for address, old, value in row['writes']))
                else:
                    values = {address: value for row in records
                              for address, old, value in row['writes']}
                    self.assertEqual([values[0x80000f00 + 4 * slot] for slot in range(3, 9)],
                                     [0, 0, 0, 0xaa11, 0xbb22, 0xcc33])
