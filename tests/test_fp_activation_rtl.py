"""Event pins and delayed public link input activate a parked high FP process.

External EventReq is cycle driven, so these tests assert public instruction,
write, FP-completion and pin observations rather than assigning a cycle-based
request to the instruction-level golden model. All data/programs are original.
"""
import json
import re
from pathlib import Path

from tests.core_edge_utils import BaseCoreRtl, run_sim
from tests.test_fpu_stack_rtl import BASE, DATA, OUTPUT, INITIALISE, seed, readback
from tests.test_fp_preemption_rtl import entry, initialise_high, register_process
from tpasm import assemble
from cpu_boot import build_link_image
from scripts.run_link import golden_trace
from tests.fp_boot_artifacts import artifact_directory, run_artifact
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import GeneratedSources, build_model


HIGH_WS, LOW_WS = 0x80000c00, 0x80001000
RECEIVE = 0x80000900
EVENT, LINK_IN = 0x80000020, 0x80000010
ROOT = Path(__file__).resolve().parents[1]


class TestFpActivationRtl(BaseCoreRtl):
    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)
        directory = artifact_directory('activation-peer')
        # Reuse the existing cycle-driven request pin as a delayed external
        # byte peer. This wrapper touches only public t425_top ports: EventReq
        # goes to Link0 valid, data is 5A, and the core EventReq stays low.
        # Parsing the tracked port declarations keeps the public trace API in
        # step with its source without copying a second production wrapper.
        top = (ROOT/'rtl/t425/wrappers/t425_top.v').read_text()
        port_text = top.split(')(\n', 1)[1].split(');', 1)[0]
        ports = []
        for line in port_text.splitlines():
            match = re.match(r'\s*(input|output)\s+wire\s+(\[[^]]+\]\s*)?(\w+)', line)
            if match:
                direction, width, name = match.groups()
                ports.append((direction, '[9:0] ' if name == 'load_widx_i' else width or '', name))
        if not ports or not {'eventreq_i','link0_in_valid_i','fp_complete_valid_o'} <= {p[2] for p in ports}:
            raise AssertionError('unexpected public top-level port declarations')
        declarations = ',\n'.join(f'{direction} wire {width}{name}' for direction,width,name in ports)
        overrides = {'eventreq_i': "1'b0", 'link0_in_valid_i': 'eventreq_i',
                     'link0_in_d_i': "8'h5a"}
        connections = ',\n'.join(f'.{name}({overrides.get(name,name)})' for _,_,name in ports)
        wrapper = directory/'fp_activation_peer.v'
        wrapper.write_text('module fp_activation_peer(\n'+declarations+'\n);\n'
            "t425_top #(.INCLUDE_T800_OPS(1),.INCLUDE_T805_FPU(1)) core(\n"+
            connections+'\n);\nendmodule\n')
        snapshot = GeneratedSources.capture(directory)
        command = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
                   '-I'+str(ROOT/'rtl/t425'), '--top-module', 'fp_activation_peer',
                   '--prefix', 'Vt425_top', '--Mdir', str(directory/'obj'),
                   '-o', 'fp_activation_peer', '-CFLAGS', '-O2 -std=c++17',
                   *map(str, all_sources(ROOT)), str(wrapper), str(ROOT/'tb/tb_t425.cpp')]
        cls.peer_exe = str(build_model(
            command, root=ROOT, generated_sources=snapshot, timeout=None))

    def run_activation(self, body, *arguments, exe=None):
        blob, labels = assemble(INITIALISE+body+'\nstopp\n')
        self.assertLess(BASE+len(blob), DATA, 'program must not overlap seeded data')
        directory = artifact_directory(self._testMethodName)
        binary, stream, cpu_path, fp_path, pin_path = [directory/name for name in
            ('program.bin', 'boot.btl', 'cpu.jsonl', 'fp.jsonl', 'pins.jsonl')]
        binary.write_bytes(blob)
        program = build_link_image(blob)
        stream.write_bytes(program.stream)
        result = run_artifact([
            exe or self.exe, '--link-stream', str(stream), '--boot-link', '3',
            '--max-instructions', '10000', '--max-cycles', '300000',
            '--trace-out', str(cpu_path), '--fp-trace-out', str(fp_path),
            '--pins-out', str(pin_path), '--eventreq-from-entry', *arguments], directory)
        self.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
        cpu, fp, pins = [[json.loads(line) for line in path.read_text().splitlines()]
                         for path in (cpu_path, fp_path, pin_path)]
        startup = golden_trace(program, 0, link=3, include_t800_ops=True,
                               include_t805_fpu=True)
        self.assertEqual(cpu[:len(startup)], json.loads(json.dumps(startup)))
        self.assertTrue(fp)
        self.assertTrue(all(frame['version'] == 1 for frame in fp))
        self.assertEqual(len(fp), sum(row['fn'] == 15 and row['op'] in {
            0x82,0x83,0x84,0x86,0x87,0x88,0x89,0x8a,0x8b,0x8c,0x8e,0x8f,
            0x90,0x91,0x92,0x93,0x94,0x95,0x96,0x98,0x9a,0x9c,0x9d,0x9e,
            0x9f,0xa0,0xa1,0xa3,0xa4,0xa6,0xa8,0xaa,0xab,0xac}
            for row in cpu))
        return cpu, fp, pins, labels

    def source(self, link=False):
        flag = OUTPUT+8
        body = register_process('high_receiver', HIGH_WS)
        body += seed(DATA, 0x3f000000) + seed(flag, 0) + seed(RECEIVE, 0)
        body += f'ldc {HIGH_WS}\nrunp\n'
        body += 'fpldzerosn\nfpldzerosn\nfpldzerosn\n'
        body += f'ldc {DATA}\nfpldnlsn\n' + entry(0x23)
        body += 'low_numeric:\nfpldzerosn\nfpadd\n'
        body += f'ldc {flag}\nldnl 0\neqc 0\ncj low_resumed\nj low_numeric\n'
        body += 'low_resumed:\n' + entry(4)
        body += f'fpint\nldc {OUTPUT}\nfpstnlsn\nfptesterr\nldc {OUTPUT+4}\nstnl 0\n'
        body += readback(OUTPUT, 4 if link else 3) + 'j fixture_done\n'
        body += 'high_receiver:\n' + initialise_high('db', 6)
        channel = LINK_IN if link else EVENT
        body += f'ldc {RECEIVE}\nldc {channel}\nldc 1\nin\n'
        body += 'high_woken:\n' + initialise_high('db', 6)
        if link:
            body += f'ldc {RECEIVE}\nldnl 0\nldc {OUTPUT+12}\nstnl 0\n'
        body += f'ldc 1\nldc {flag}\nstnl 0\nstopp\nfixture_done:\n'
        return body

    def assert_restored(self, cpu, fp, labels, expected):
        by_pc = {row['pc']: row for row in cpu}
        for index, bits in enumerate(expected):
            self.assertEqual(by_pc[BASE+labels[f'result{index}']]['A'], bits)
        parked = next(index for index, row in enumerate(cpu)
                      if row['fn'] == 15 and row['op'] == 7 and row['Wptr'] == HIGH_WS)
        awakened = next(index for index, row in enumerate(cpu)
                       if row['pc'] == BASE+labels['high_woken'])
        self.assertLess(parked, awakened)
        self.assertTrue(any(row['fn'] == 15 and row['op'] == 0x87 and row['Wptr'] == LOW_WS
                            for row in cpu[parked+1:awakened]),
                        'low FP arithmetic must execute while high input is parked')
        high_frames = [frame for frame in fp if frame['wdesc'] == HIGH_WS
                       and frame['pc'] >= BASE+labels['high_woken']]
        self.assertTrue(any(not frame['error'] for frame in high_frames))
        rounded = next(frame for frame in fp if frame['op'] == 0xa1)
        self.assertEqual(rounded['wdesc'], LOW_WS|1)
        self.assertEqual(rounded['stack'][0], {'bits':0x3f800000,'precision':32})
        self.assertTrue(rounded['error'], 'high clear must not erase saved low FP_Error')
        self.assertFalse(fp[-1]['error'])

    def test_event_pin_wakeup_restores_computing_low_fp_bank(self):
        body = self.source()
        delay = 10000
        cpu, fp, pins, labels = self.run_activation(body, '--eventreq-delay', str(delay))
        self.assert_restored(cpu, fp, labels, (0x3f800000, 0, 1))
        self.assertTrue(any(pin['waiting'] == 1 and pin['ack'] == 0 and 0 <= pin['body_cycle'] < delay
                            for pin in pins))
        self.assertTrue(any(pin['waiting'] == 0 and pin['ack'] == 1 and pin['body_cycle'] >= delay
                            for pin in pins))

    def test_delayed_public_link_input_restores_computing_low_fp_bank(self):
        # The unmodified harness supplies delayed EventReq; the isolated
        # public-port wrapper routes that level to the Link0 byte lane.
        # A native loopback DMA can monopolise RAM before low arithmetic
        # starts, so it cannot establish this particular preemption timing.
        body = self.source(link=True)
        cpu, fp, _, labels = self.run_activation(body, '--eventreq-delay', '10000',
                                                exe=self.peer_exe)
        self.assert_restored(cpu, fp, labels, (0x3f800000, 0, 1, 0x5a))
