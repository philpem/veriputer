"""Original T805 raw-stack fixtures at the real CPU commit interface.

CPU traces include every committed instruction and every store word. FP
observations are version 1 snapshots after FP commits. These tests initialise
all three tagged values and both controls before comparing FP observations;
constructor values and retained undefined stack tails are implementation
policies, not silicon reset guarantees. Numerical arithmetic is out of scope.
"""
import json

from cpu_boot import build_link_image
from scripts.run_link import boot_machine
from tests.fp_boot_artifacts import artifact_directory, run_artifact
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl, run_sim

BASE = 0x80000070
DATA = 0x80000400
OUTPUT = 0x80000600
CANON = ('pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes')
INITIALISE = '''ldc 0x9c
fpentry
fpldzerosn
fpldzerosn
fpldzerosn
ready:
'''


def seed(address, *words):
    return ''.join(f'ldc {word}\nldc {address+4*i}\nstnl 0\n'
                   for i, word in enumerate(words))


def readback(address, count):
    return ''.join(f'ldc {address+4*i}\nresult{i}: ldnl 0\n'
                   for i in range(count))


class TestFpuStackRtl(BaseCoreRtl):
    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def run_fp(self, body, initial=INITIALISE):
        source = initial + body + '\nstopp\n'
        blob, labels = assemble(source)
        program = build_link_image(blob)
        machine, startup = boot_machine(program, include_t800_ops=True, include_t805_fpu=True)
        machine.run(1000)
        self.assertTrue(machine.halted, 'original fixture must terminate')
        directory = artifact_directory(self.id())
        binary, stream, trace, fp_trace = [directory/name for name in
                                          ('program.bin', 'boot.btl', 'cpu.jsonl', 'fp.jsonl')]
        binary.write_bytes(blob)
        stream.write_bytes(program.stream)
        process = run_artifact([
            self.exe, '--link-stream', str(stream),
            '--max-instructions', str(len(machine.trace) - startup),
            '--max-cycles', '200000', '--trace-out', str(trace),
            '--fp-trace-out', str(fp_trace)], directory)
        self.assertEqual(process.returncode, 0, str(directory) + process.stdout + process.stderr)
        self.assertTrue(fp_trace.is_file(), 'FP observation stream was not produced')
        cpu = [json.loads(line) for line in trace.read_text().splitlines()]
        fp = [json.loads(line) for line in fp_trace.read_text().splitlines()]
        # JSON normalisation converts the model's write tuples into wire lists.
        expected_cpu = json.loads(json.dumps([
            {key: record[key] for key in CANON} for record in machine.trace]))
        (directory / 'golden_cpu.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in expected_cpu))
        (directory / 'golden_fp.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in machine.fp_trace))
        self.assertEqual(cpu, expected_cpu, str(directory))
        self.assertEqual(cpu[startup]['pc'], BASE)
        self.assertEqual(tuple(cpu[startup - 1][key] for key in ('A', 'B', 'C', 'Wptr')),
                         (0, 0, 0, program.workspace))
        self.assertEqual(len(fp), len(machine.fp_trace))
        ready_pc = BASE + labels['ready']
        ready_commit = next(i for i, record in enumerate(machine.trace)
                            if record['pc'] == ready_pc)
        expected_fp = [record for record in machine.fp_trace
                       if record['commit'] >= ready_commit]
        actual_fp = [record for record in fp if record['commit'] >= ready_commit]
        self.assertTrue(expected_fp, 'fixture must observe an initialised FP operation')
        self.assertEqual(actual_fp, expected_fp)
        self.assertTrue(all(record['version'] == 1 for record in fp))
        return cpu[startup:], actual_fp, labels

    def test_fp_stream_without_cpu_trace_file(self):
        blob, _ = assemble('ldc 5\nfpentry\nfpldzerodb\nstopp\n')
        program = build_link_image(blob)
        machine, startup = boot_machine(program, include_t800_ops=True, include_t805_fpu=True)
        directory = artifact_directory(self.id())
        stream, output = directory / 'boot.btl', directory / 'fp.jsonl'
        stream.write_bytes(program.stream)
        result = run_artifact([
            self.exe, '--link-stream', str(stream), '--max-instructions', '3',
            '--max-cycles', '200000', '--fp-trace-out', str(output)], directory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        states = [json.loads(line) for line in output.read_text().splitlines()]
        self.assertEqual([state['commit'] for state in states], [startup + 1, startup + 2])
        self.assertEqual([state['rounding'] for state in states], ['negative', 'nearest'])
        self.assertFalse((directory / 'cpu.jsonl').exists(), 'CPU trace must remain optional')

    def assert_readback(self, cpu, labels, expected):
        by_pc = {record['pc']: record for record in cpu}
        for index, bits in enumerate(expected):
            self.assertEqual(by_pc[BASE+labels[f'result{index}']]['A'], bits)

    def test_raw_single_payloads_and_double_word_order(self):
        # Signalling/quiet NaN payloads, infinity and signed zero are bit copies.
        single = (0x7f800001, 0xffc12345, 0x7f800000, 0x80000000)
        double = (0x76543210, 0x7ff00000, 0, 0x80000000)
        body = seed(DATA, *single, *double)
        for i in range(len(single)):
            body += (f'ldc {DATA+4*i}\nfpldnlsn\n'
                     f'ldc {OUTPUT+4*i}\nfpstnlsn\n')
        for i in range(2):
            body += (f'ldc {DATA+16+8*i}\nfpldnldb\n'
                     f'ldc {OUTPUT+16+8*i}\nfpstnldb\n')
        body += readback(OUTPUT, 8)+'fptesterr\n'
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels, single+double)
        self.assertTrue(all(not record['error'] for record in fp))

    def test_mixed_precision_duplicate_reverse_and_matching_stores(self):
        body = seed(DATA, 0x80000001, 0x89abcdef, 0xfff80001)
        body += f'''ldc {DATA}
fpldnlsn
ldc {DATA+4}
fpldnldb
fpdup
fprev
ldc {OUTPUT}
fpstnldb
ldc {OUTPUT+8}
fpstnldb
ldc {OUTPUT+16}
fpstnlsn
'''
        body += readback(OUTPUT, 5)
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels,
                             (0x89abcdef, 0xfff80001, 0x89abcdef, 0xfff80001, 0x80000001))
        duplicate = next(record for record in fp if record['op'] == 0xa3)
        self.assertEqual([value['precision'] for value in duplicate['stack']], [64,64,32])
        # A second exchange really swaps different tags, then stores matching tags.
        body = seed(DATA, 0x80000001, 0x89abcdef, 0xfff80001)
        body += f'''ldc {DATA}
fpldnlsn
ldc {DATA+4}
fpldnldb
fprev
ldc {OUTPUT}
fpstnlsn
ldc {OUTPUT+4}
fpstnldb
'''+readback(OUTPUT,3)
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels,(0x80000001,0x89abcdef,0xfff80001))
        exchange = next(record for record in fp if record['op'] == 0xa4)
        self.assertEqual([value['precision'] for value in exchange['stack']], [32,64,32])

    def test_zero_loads_have_explicit_precision_tags(self):
        cpu, fp, labels = self.run_fp(f'''fpldzerodb
ldc {OUTPUT}
fpstnldb
fpldzerosn
ldc {OUTPUT+8}
fpstnlsn
'''+readback(OUTPUT,3))
        self.assert_readback(cpu,labels,(0,0,0))
        zeroes = [record['stack'][0] for record in fp if record['op'] in (0xa0,0x9f)]
        self.assertEqual(zeroes,[{'bits':0,'precision':64},{'bits':0,'precision':32}])

    def test_double_index_uses_eight_byte_stride_and_word_alignment(self):
        # ACWG p52 WSUBDB equivalence; Appendix G's word-scaled expression
        # conflicts. Scale4 yields 0x000000003ff00000, distinct from scale8.
        body = seed(DATA,0,0x3ff00000,0,0xbff00000)
        body += f'''ldc 1
ldc {DATA}
fpldnldbi
ldc {OUTPUT+4}
fpstnldb
ldc {OUTPUT+4}
fpldnldb
ldc {OUTPUT+16}
fpstnldb
'''+readback(OUTPUT+4,2)
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu,labels,(0,0xbff00000))
        indexed = next(record for record in fp if record['op'] == 0x82)
        self.assertEqual(indexed['stack'][0],{'bits':0xbff0000000000000,'precision':64})
        # OUTPUT+4 is word aligned and deliberately not double-word aligned.
        stores = [record for record in cpu if record['op'] == 0x84 and record['fn'] == 15]
        self.assertEqual([write[0] for write in stores[0]['writes']], [OUTPUT+4,OUTPUT+8])
        self.assertEqual([write[2] for write in stores[1]['writes']], [0,0xbff00000])

    def test_indexed_single_consumes_base_and_index(self):
        body = seed(DATA,0x11111111,0x80000000)
        body += f'''ldc 0x12345678
ldc 1
ldc {DATA}
fpldnlsni
ldc {OUTPUT}
fpstnlsn
'''+readback(OUTPUT,1)
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu,labels,(0x80000000,))
        load = next(record for record in cpu if record['fn'] == 15 and record['op'] == 0x86)
        self.assertEqual(load['A'],0x12345678)
        # B/C after the two pops are deterministic retained-tail policy;
        # complete differential comparison checks consistency without claiming it.

    def test_raw_movement_preserves_set_error_and_controls_reset_rounding(self):
        body = seed(DATA,0x7f800001)
        body += f'''ldc 0x23
fpentry
ldc 0x05
fpentry
ldc 7
adc 8
ldc {DATA}
fpldnlsn
fpdup
fprev
ldc {OUTPUT}
fpstnlsn
fpchkerror
fptesterr
testerr
'''
        cpu, fp, _ = self.run_fp(body)
        self.assertEqual(cpu[-3]['A'],0)  # FTESTERR sees the preserved FP_Error.
        self.assertEqual(cpu[-2]['A'],0)  # FPCHKERROR propagated it to CPU Error.
        negative = next(record for record in fp if record['rounding'] == 'negative')
        self.assertTrue(negative['error'])
        subsequent = [record for record in fp if record['commit'] > negative['commit']]
        self.assertTrue(all(record['rounding'] == 'nearest' for record in subsequent))
        self.assertTrue(all(record['error'] for record in subsequent[:-1]))
        self.assertFalse(subsequent[-1]['error'])

    def test_each_rounding_selector_then_integer_and_fp_operation(self):
        for selector, mode in ((0x22,'nearest'),(6,'zero'),(4,'positive'),(5,'negative')):
            with self.subTest(mode=mode):
                _, fp, _ = self.run_fp(f'''ldc {selector}
fpentry
ldc 41
adc 1
fprev
''')
                self.assertEqual(fp[-2]['rounding'],mode)
                self.assertEqual(fp[-1]['rounding'],'nearest')
                self.assertEqual(fp[-2]['stack'],fp[-1]['stack'])

    def test_fp_store_invalidates_code_alias_before_branch_target_fetch(self):
        # Replace an already-executed four-byte instruction sequence, then
        # branch back. The source value is loaded as raw binary32, including
        # its instruction bytes; no numeric conversion can enter the path.
        initial = INITIALISE + '''ldc 0
ldc 0x80000700
stnl 0
j target
'''
        body = '''patch:
ldc 0x80000700
ldnl 0
cj modify
stopp
modify:
ldc 1
ldc 0x80000700
stnl 0
'''
        # Target is four one-byte instructions: LDC1, LDC0, LDC0, J0.
        # The replacement changes LDC1 to LDC9. Both paths commit the same
        # number of instructions, and the marker prevents a third visit.
        body += f'''ldc 0x00404049
ldc {DATA}
stnl 0
ldc {DATA}
fpldnlsn
ldc target
ldc {BASE}
sum
fpstnlsn
j target
'''
        target = 'target:\nldc 1\nldc 0\nldc 0\nj 0\nj patch\n'
        # TPASM .org changes label addresses without emitting padding, so
        # emit original padding bytes explicitly and converge branch widths.
        padding = 0
        for _ in range(8):
            padded = body + ('.byte '+','.join(['0']*padding)+'\n' if padding else '') + target
            _, locations = assemble(initial+padded)
            if locations['target'] == 0x300:
                break
            padding += 0x300-locations['target']
        self.assertEqual(locations['target'],0x300)
        cpu, _, labels = self.run_fp(padded, initial=initial)
        visits = [record['A'] for record in cpu if record['pc'] == BASE+labels['target']]
        self.assertEqual(visits,[1,9])
