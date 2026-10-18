"""T805 error controls and removed instructions at the committed RTL interface."""
import json

from tpasm import assemble
from tests.fp_boot_artifacts import artifact_directory, run_artifact
from tests.core_edge_utils import BaseCoreRtl, run_sim


class TestT805FpuRtl(BaseCoreRtl):
    BOOT_LINK = True
    BOOT_LINK_GENERAL = True
    FPU_ENABLED = True
    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def run_controls(self, source):
        return self.run_source(source, len(source.strip().splitlines()))

    def test_fp_error_test_clears_and_pushes_without_cpu_error(self):
        # ACWG G.4 p157: initialise explicitly; reset does not clear the FPU.
        records = self.run_controls(
            'ldc 0x9c\nfpentry\nldc 0x222\nldc 0x111\n'
            'ldc 0x23\nfpentry\nfptesterr\nfptesterr\n'
            'fpchkerror\ntesterr\nstopp\n')
        self.assertEqual(tuple(records[5][r] for r in ('A', 'B')), (0x111, 0x222))
        self.assertEqual(tuple(records[6][r] for r in ('A', 'B', 'C')),
                         (0, 0x111, 0x222))
        self.assertEqual(tuple(records[7][r] for r in ('A', 'B', 'C')),
                         (1, 0, 0x111))
        self.assertEqual(records[9]['A'], 1)

    def test_check_propagates_without_clearing_fp_error(self):
        records = self.run_controls(
            'ldc 0x23\nfpentry\nfpchkerror\ntesterr\n'
            'fpchkerror\ntesterr\nfptesterr\nfpchkerror\n'
            'testerr\nfptesterr\nstopp\n')
        self.assertEqual([records[i]['A'] for i in (3, 5, 6, 8, 9)],
                         [0, 0, 0, 1, 1])
        self.assertEqual(tuple(records[2][r] for r in ('A', 'B', 'C')),
                         tuple(records[1][r] for r in ('A', 'B', 'C')))

    def test_fp_clear_leaves_cpu_error_sticky(self):
        records = self.run_controls(
            'seterr\nldc 0x23\nfpentry\nldc 0x9c\nfpentry\n'
            'fptesterr\ntesterr\nstopp\n')
        self.assertEqual(records[5]['A'], 1)
        self.assertEqual(records[6]['A'], 0)

    def test_start_retains_fp_error(self):
        # A RAM marker routes the second boot to inspection. The first boot
        # sets FP_Error explicitly, so no power-up value enters the assertion.
        records = self.run_source('''ldc 0x80000300
            ldnl 0
            cj first
            fptesterr
            testerr
            stopp
        first:
            ldc 1
            ldc 0x80000300
            stnl 0
            ldc 0x23
            fpentry
            start
            j 0
        ''', 16, boot_runs=2)
        self.assertEqual(self.last_boot_body_records, 15)
        self.assertEqual((records[-1]['fn'], records[-1]['op']), (15, 0x15))
        self.assertEqual(records[-3]['A'], 0)
        self.assertEqual(records[-2]['A'], 1)
        self.assertEqual(sum(record['op'] == 0x1ff and record['fn'] == 0xf
                             for record in records), 1)

    def test_removed_helpers_and_unknown_selector_fail_before_commit(self):
        # POSTNORMSN must fail before its workspace read, as well as before
        # register changes. Unknown selectors cannot silently consume A.
        for opcode in ('unpacksn', 'postnormsn', 'roundsn', 'ldinf', 'cflerr',
                       'fpentry'):
            with self.subTest(opcode=opcode):
                root = artifact_directory(self.id() + '/' + opcode)
                binary = root / 'program.bin'
                trace = root / 'trace.jsonl'
                binary.write_bytes(assemble(f'ldc 0xffffffff\n{opcode}\nstopp\n')[0])
                from cpu_boot import build_link_image
                from scripts.run_link import golden_trace
                program = build_link_image(binary.read_bytes())
                stream = root / 'boot.btl'
                stream.write_bytes(program.stream)
                startup = golden_trace(program, 0)
                result = run_artifact(
                    [self.exe, '--link-stream', str(stream),
                     '--max-instructions', '3', '--max-cycles', '200000',
                     '--trace-out', str(trace)], root)
                self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
                records = [json.loads(line) for line in trace.read_text().splitlines()]
                self.assertEqual(records[:len(startup)], startup)
                records = records[len(startup):]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]['A'], 0xffffffff)
                self.assertTrue(all(not record['writes'] for record in records))
