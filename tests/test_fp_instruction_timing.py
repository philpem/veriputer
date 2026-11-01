"""Accepted final-decode to architectural FP completion, with real boot/fetch.

INMOS IMS T805 datasheet tables 12.23--12.29 give basic typical/maximum costs;
prefix bytes, initial instruction fetch and memory waits are excluded here.
Dependency waits are reported separately from the accepted instruction's cost.
Known arithmetic overruns are exposed in reports, never called compliant.
"""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cpu_boot import build_link_image
from scripts.rtl_sources import all_sources
from scripts.verilator_cache import build_model
from tests.test_fpu_stack_rtl import BASE, DATA, INITIALISE, seed
from tpasm import assemble

ROOT = Path(__file__).resolve().parents[1]
# Separate reference columns: a typical case must not silently use the maximum.
BUDGETS = {
    'fpint': (5, 6), 'fprtoi32': (7, 9),
    'widen': (3, 4), 'narrow': (6, 9), 'abs': (2, 2),
    'noround': (2, 2), 'check32': (3, 4), 'check64': (3, 4),
    'fpi32tor32': (8, 10), 'fpi32tor64': (8, 10), 'fpb32tor64': (8, 8),
    'fpstnli32': (4, 4),
    'fpadd': (6, 9), 'fpsub': (6, 9),
    'fpmul_sn': (11, 18), 'fpmul_db': (18, 27),
    'fpdiv_sn': (16, 28), 'fpdiv_db': (31, 43),
    'sqrtfirst': (27, 29), 'sqrtstep': (42, 42), 'sqrtlast': (8, 9),
    'fpremfirst': (36, 46), 'fpremstep': (32, 36),
}
SELECTORS = {'widen': 7, 'narrow': 8, 'abs': 11, 'noround': 13,
             'check32': 14, 'check64': 15,
             'sqrtfirst': 1, 'sqrtstep': 2, 'sqrtlast': 3}


def operation(name):
    return (f'ldc {SELECTORS[name]}\n' if name in SELECTORS else '') + \
        ('fpentry\n' if name in SELECTORS else name + '\n')


def measurement(events, pc, budget):
    own = {e['event']: e for e in events if e['pc'] == pc}
    start, accepted = own['decode']['cycle'], own['accept']['cycle']
    end = own.get('complete', own['retire'])['cycle']
    cycles = end - accepted + 1
    return {'cycles': cycles, 'dependency_wait': accepted-start,
            'retire_cycles': own['retire']['cycle']-accepted+1,
            'typical': budget[0], 'maximum': budget[1],
            'exceeds_typical': cycles > budget[0],
            'exceeds_maximum': cycles > budget[1],
            'result': own.get('complete', own['retire'])['fa']}


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestFpInstructionTiming(unittest.TestCase):
    use_dsp = None

    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='fp-instruction-timing-')
        cls.addClassCleanup(cls.directory.cleanup)
        cls.work = Path(cls.directory.name)
        cls.report = []
        cls.sources = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(all_sources(ROOT))}
        cls.exe = build_model([
            'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
            '--public-flat-rw', '-I'+str(ROOT/'rtl/t425'),
            '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
            '-GINCLUDE_T800_OPS=1', '-GINCLUDE_T805_FPU=1',
            *([] if cls.use_dsp is None else ['-GFPU_USE_DSP='+str(cls.use_dsp)]),
            '-GSELF_TICK=0',
            '--Mdir', str(cls.work/'obj'), '-o', 'fp_timing_sim',
            '-CFLAGS', '-std=c++17', *map(str, sorted(all_sources(ROOT))),
            str(ROOT/'tb/tb_t805_fp_timing.cpp')])

    @classmethod
    def tearDownClass(cls):
        # Optional durable report, including exact source and configuration.
        if os.environ.get('FP_TIMING_REPORT'):
            report_path = Path(os.environ['FP_TIMING_REPORT'])
            if cls.use_dsp == 0:
                report_path = report_path.with_name(report_path.stem+'.lut'+report_path.suffix)
            report_path.write_text(json.dumps({
                'sources': cls.sources,
                'configuration': {'INCLUDE_T805_FPU': 1,
                                  'FPU_USE_DSP': 1 if cls.use_dsp is None else cls.use_dsp,
                                  'ACCURATE_INSTRUCTION_TIMING': 0, 'SELF_TICK': 0},
                'reference': 'IMS T805 datasheet, tables 12.23--12.29',
                'measurements': cls.report}, indent=2)+'\n')

    def report_row(self, name, precision, row):
        record = {'name': name, 'precision': precision, **row}
        self.report.append(record)
        print('FP_TIMING '+json.dumps(record))

    def run_program(self, body):
        blob, labels = assemble(INITIALISE+body+'\nstopp\n')
        path = self.work/'program.bin'
        path.write_bytes(blob)
        path.with_suffix('.bin.boot').write_bytes(build_link_image(blob).stream)
        process = subprocess.run([self.exe, str(path)], capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        return [json.loads(line) for line in process.stdout.splitlines()], labels

    def test_converter_budgets_and_short_operations(self):
        cases = [('fpint', 32, 0x40200000, 0x40000000),
                 ('fpint', 64, 0x4004000000000000, 0x4000000000000000),
                 ('fprtoi32', 32, 0xc0200000, 0xc0000000),
                 ('widen', 32, 0x3fc00000, 0x3ff8000000000000),
                 ('narrow', 64, 0x3ff8000000000000, 0x3fc00000),
                 ('abs', 32, 0xbfc00000, 0x3fc00000),
                 ('noround', 64, 0x3ff8000000000000, 0x3fc00000),
                 ('check32', 64, 0x3ff8000000000000, 0x3ff8000000000000),
                 ('check64', 32, 0x3fc00000, 0x3fc00000)]
        for name, precision, bits, expected in cases:
            with self.subTest(name=name, precision=precision):
                words = [bits & 0xffffffff] + ([bits >> 32] if precision == 64 else [])
                prefix = seed(DATA, *words)+f'ldc {DATA}\nfpldnl'+('db' if precision == 64 else 'sn')+'\n'
                # Label only final FPENTRY, excluding selector LDC and prefixes.
                op = operation(name).replace('fpentry', 'target: fpentry') if name in SELECTORS else 'target: '+operation(name)
                events, labels = self.run_program(prefix+op+'dependent: fpdup\n')
                row = measurement(events, BASE+labels['target'], BUDGETS[name])
                self.assertLessEqual(row['cycles'], row['typical'], row)
                self.assertEqual(row['result'], expected)
                dep = measurement(events, BASE+labels['dependent'], (1, 1))
                self.assertLessEqual(dep['cycles'], 1)
                self.report_row(name, precision, row)

    def test_arithmetic_completion_dependency_and_integer_overlap(self):
        for precision, a, b in ((32, 0x3fc00000, 0x40200000),
                                (64, 0x3ff8000000000000, 0x4004000000000000)):
            suffix = 'sn' if precision == 32 else 'db'
            words = [b & 0xffffffff, a & 0xffffffff] if precision == 32 else [b & 0xffffffff, b >> 32, a & 0xffffffff, a >> 32]
            prefix = seed(DATA, *words)+f'ldc {DATA}\nfpldnl{suffix}\nldc {DATA+precision//8}\nfpldnl{suffix}\n'
            for op in ('fpadd', 'fpsub', 'fpmul', 'fpdiv'):
                events, labels = self.run_program(prefix+'target: '+op+'\nldc 42\nmarker: stl 0\ndependent: fpdup\n')
                budget = BUDGETS[op+'_'+suffix] if op in ('fpmul', 'fpdiv') else BUDGETS[op]
                row = measurement(events, BASE+labels['target'], budget)
                expected = ({'fpadd': 0x40800000, 'fpsub': 0x3f800000,
                             'fpmul': 0x40700000, 'fpdiv': 0x3fd55555} if precision == 32 else
                            {'fpadd': 0x4010000000000000, 'fpsub': 0x3ff0000000000000,
                             'fpmul': 0x400e000000000000, 'fpdiv': 0x3ffaaaaaaaaaaaab})
                self.assertEqual(row['result'], expected[op])
                target_complete = next(e['cycle'] for e in events if e['pc'] == BASE+labels['target'] and e['event'] == 'complete')
                marker = next(e['cycle'] for e in events if e['pc'] == BASE+labels['marker'] and e['event'] == 'retire')
                dep = measurement(events, BASE+labels['dependent'], (1, 1))
                self.assertLessEqual(dep['cycles'], 1)
                if op == 'fpdiv':
                    self.assertLess(marker, target_complete)
                    self.assertGreater(dep['dependency_wait'], 0)
                # Source-measured regression ceilings expose current gaps; they
                # are deliberately separate from the INMOS reference columns.
                ceiling = {'fpadd': 9, 'fpsub': 9, 'fpmul': 14 if precision == 32 else 18,
                           'fpdiv': 18 if precision == 32 else 23}[op]
                self.assertLessEqual(row['cycles'], ceiling, row)
                self.report_row(op, precision, {**row, 'regression_ceiling': ceiling,
                    'integer_overlap': marker < target_complete, 'next_fp_wait': dep['dependency_wait']})

    def test_nonfinite_conversion_and_integer_store(self):
        for precision, bits in ((32, 0x7f800000), (32, 0xffc12345),
                                (64, 0x7ff0000000000000), (64, 0xfff8123456789abc)):
            suffix = 'sn' if precision == 32 else 'db'
            words = [bits & 0xffffffff]+([bits >> 32] if precision == 64 else [])
            prefix = seed(DATA, *words)+f'ldc {DATA}\nfpldnl{suffix}\n'
            for name in ('fpint', 'abs', 'check32'):
                op = operation(name).replace('fpentry', 'target: fpentry') if name in SELECTORS else 'target: '+operation(name)
                events, labels = self.run_program(prefix+op+'fpdup\n')
                row = measurement(events, BASE+labels['target'], BUDGETS[name])
                self.assertLessEqual(row['cycles'], row['typical'])
                self.assertEqual(row['result'], bits & ((1 << (precision-1))-1) if name == 'abs' else bits)
                completion = next(e for e in events if e['pc'] == BASE+labels['target'] and e['event'] == 'complete')
                self.assertEqual(completion['error'], 1)
                self.report_row(name+'_nonfinite', precision, row)
            events, labels = self.run_program(prefix+f'ldc {DATA+16}\ntarget: fpstnli32\n')
            row = measurement(events, BASE+labels['target'], BUDGETS['fpstnli32'])
            self.assertLessEqual(row['cycles'], row['typical'])
            self.report_row('fpstnli32_nonfinite', precision, row)

    def test_converter_edge_classes_modes_memory_and_shadow(self):
        from tests.test_fp_convert import exact_value, integral, pack_fraction, MODES
        round_selectors = (0x22, 6, 4, 5)
        for precision, samples in ((32, (0, 0x80000000, 1, 0x3effffff, 0x3f000000, 0x3fffffff, 0x7f7fffff)),
                                   (64, (0, 0x8000000000000000, 1, 0x3fdfffffffffffff,
                                         0x3fe0000000000000, 0x3fffffffffffffff, 0x7fefffffffffffff))):
            suffix = 'sn' if precision == 32 else 'db'
            for bits in samples:
                for mode, selector in zip(MODES, round_selectors):
                    words = [bits & 0xffffffff]+([bits >> 32] if precision == 64 else [])
                    expected = pack_fraction(integral(exact_value(bits, precision), mode), precision,
                                             mode, bits >> (precision-1))[0]
                    body = seed(DATA, *words)+f'ldc {DATA}\nfpldnl{suffix}\nldc {selector}\nfpentry\ntarget: fpint\ndependent: fpdup\n'
                    events, labels = self.run_program(body)
                    row = measurement(events, BASE+labels['target'], BUDGETS['fpint'])
                    self.assertEqual(row['result'], expected, (precision, hex(bits), mode))
                    self.assertLessEqual(row['cycles'], row['typical'])
                    self.report_row('fpint', precision, {**row, 'operand': hex(bits), 'rounding': mode})
        for name, expected in (('fpi32tor32', 0xcf000000), ('fpi32tor64', 0xc1e0000000000000),
                               ('fpb32tor64', 0x41e0000000000000)):
            events, labels = self.run_program(seed(DATA, 0x80000000)+f'ldc {DATA}\ntarget: {name}\ndependent: fpdup\n')
            row = measurement(events, BASE+labels['target'], BUDGETS[name])
            self.assertEqual(row['result'], expected)
            self.assertLessEqual(row['cycles'], row['typical'])
            self.report_row(name, 32 if name.endswith('32') else 64, row)
        # NOROUND retained precision, rounded through the shared integral path.
        events, labels = self.run_program(seed(DATA, 0x10400000, 0x3ff00000)+
            f'ldc {DATA}\nfpldnldb\n'+operation('noround')+'target: fpint\ndependent: fpdup\n')
        row = measurement(events, BASE+labels['target'], BUDGETS['fpint'])
        self.assertEqual(row['result'], 0x3f800000)
        self.assertLessEqual(row['cycles'], row['typical'])
        self.report_row('fpint_shadow', 32, row)

    def test_square_root_and_large_remainder_selector_gaps_are_visible(self):
        for precision, bits, result in ((32, 0x40000000, 0x3fb504f3),
                                        (64, 0x4000000000000000, 0x3ff6a09e667f3bcd)):
            suffix = 'sn' if precision == 32 else 'db'
            words = [bits & 0xffffffff]+([bits >> 32] if precision == 64 else [])
            body = seed(DATA, *words)+f'ldc {DATA}\nfpldnl{suffix}\n'
            body += operation('sqrtfirst').replace('fpentry', 'first: fpentry')
            for step in range(2 if precision == 32 else 5):
                body += operation('sqrtstep').replace('fpentry', f'step{step}: fpentry')
            body += operation('sqrtlast').replace('fpentry', 'last: fpentry')+'fpdup\n'
            events, labels = self.run_program(body)
            for name, label in (('sqrtfirst', 'first'), ('sqrtstep', 'step0'), ('sqrtlast', 'last')):
                row = measurement(events, BASE+labels[label], BUDGETS[name])
                self.assertLessEqual(row['cycles'], 64 if name == 'sqrtlast' else row['typical'])
                if name == 'sqrtlast':
                    self.assertEqual(row['result'], result)
                    self.assertTrue(row['exceeds_maximum'])
                self.report_row(name, precision, row)
        # Exact remainder of 2**70 / 3; first and continuation measured separately.
        events, labels = self.run_program(seed(DATA, 0x62800000, 0x40400000)+
            f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\nfirst: fpremfirst\nstep: fpremstep\nfpdup\n')
        for name, label in (('fpremfirst', 'first'), ('fpremstep', 'step')):
            row = measurement(events, BASE+labels[label], BUDGETS[name])
            self.assertLessEqual(row['cycles'], 110)
            if label == 'step':
                self.assertEqual(row['result'], 0x3f800000)
                self.assertTrue(row['exceeds_maximum'])
            self.report_row(name, 32, row)


class TestFpInstructionTimingLogicTiles(TestFpInstructionTiming):
    use_dsp = 0
