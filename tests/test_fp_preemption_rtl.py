"""Original CPU programs exercising complete FPU auxiliary-bank restoration.

The shared fixture compares every CPU instruction/write and every completed
FP frame. Both priorities explicitly initialise the live registers they use;
retained undefined stack tails remain shared implementation policies.
"""
from tests.core_edge_utils import BaseCoreRtl, run_sim
from tests import test_fpu_stack_rtl as fixtures
from tests.test_fpu_stack_rtl import BASE, DATA, OUTPUT, seed, readback


HIGH_WS, HIGH2_WS = 0x80000c00, 0x80000e00


def entry(code):
    return f'ldc {code}\nfpentry\n'


def register_process(label, workspace):
    return f'ldc {label}+{BASE}\nldc {workspace-4}\nstnl 0\n'


def initialise_high(suffix='sn', rounding=6):
    return ('fpldzero'+suffix+'\n')*3 + entry(0x9c) + entry(rounding)


def raw_words(bits, precision):
    return tuple((bits >> shift) & 0xffffffff for shift in range(0, precision, 32))


class TestFpPreemptionRtl(BaseCoreRtl):
    run_fp = fixtures.TestFpuStackRtl.run_fp
    assert_readback = fixtures.TestFpuStackRtl.assert_readback

    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def test_runp_high_to_high_preserves_low_tags_rounding_and_error(self):
        # Low FC is an SN payload, FB is DB 2.5, FA is SN 0.5. Round-positive
        # and set FP_Error must survive two explicitly clobbering high tasks.
        body = register_process('high_one', HIGH_WS)
        body += register_process('high_two', HIGH2_WS)
        body += seed(DATA, 0xffc00035, 0, 0x40040000, 0x3f000000)
        body += (f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnldb\n'
                 f'ldc {DATA+12}\nfpldnlsn\n')
        body += entry(0x23) + entry(4) + f'ldc {HIGH_WS}\nrunp\n'
        body += (f'fpint\nldc {OUTPUT}\nfpstnlsn\n'
                 f'ldc {OUTPUT+4}\nfpstnldb\nldc {OUTPUT+12}\nfpstnlsn\n')
        body += f'fptesterr\nldc {OUTPUT+16}\nstnl 0\n'
        body += readback(OUTPUT, 5) + 'j fixture_done\n'
        body += 'high_one:\n' + f'ldc {HIGH2_WS}\nrunp\n'
        body += initialise_high('sn', 6) + 'stopp\n'
        body += 'high_two:\n' + initialise_high('db', 5) + 'stopp\nfixture_done:\n'
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels, (0x3f800000, 0, 0x40040000, 0xffc00035, 0))
        rounded = next(frame for frame in fp if frame['op'] == 0xa1)
        self.assertTrue(rounded['error'])
        self.assertEqual([value['precision'] for value in rounded['stack']], [32, 64, 32])
        self.assertFalse(fp[-1]['error'])  # The final test explicitly clears it.

    def test_low_partial_sqrt_survives_high_own_sqrt(self):
        for precision, operand, result in ((32, 0x42a20000, 0x41100000),
                                            (64, 0x4054400000000000, 0x4022000000000000)):
            suffix = 'sn' if precision == 32 else 'db'
            count = precision//32
            high_data = DATA + precision//8
            high_output = OUTPUT + precision//8
            body = register_process('high_sqrt', HIGH_WS)
            body += seed(DATA, *raw_words(operand, precision), 0x40800000)
            body += f'ldc {DATA}\nfpldnl{suffix}\n' + entry(1) + entry(2)
            body += f'ldc {HIGH_WS}\nrunp\n'
            body += entry(2)*(1 if precision == 32 else 4) + entry(3)
            body += f'ldc {OUTPUT}\nfpstnl{suffix}\n'
            body += readback(OUTPUT, count+1) + 'j fixture_done\n'
            body += 'high_sqrt:\n' + initialise_high()
            body += f'ldc {high_data}\nfpldnlsn\n'
            body += entry(1) + entry(2)*2 + entry(3)
            body += f'ldc {high_output}\nfpstnlsn\nstopp\nfixture_done:\n'
            with self.subTest(precision=precision):
                cpu, fp, labels = self.run_fp(body)
                self.assert_readback(cpu, labels, raw_words(result, precision)+(0x40000000,))
                self.assertFalse(fp[-1]['error'])

    def test_low_remainder_continuation_survives_high_restart(self):
        # 2**70 REM 3 = 1; the exponent gap uses a continuation under the
        # model's declared iteration policy. The high task starts its own
        # invalid remainder and clears its error before returning.
        body = register_process('high_rem', HIGH_WS)
        body += seed(DATA, 0, 0x44500000, 0, 0x40080000)
        body += f'ldc {DATA}\nfpldnldb\nldc {DATA+8}\nfpldnldb\nfpremfirst\n'
        body += f'ldc {HIGH_WS}\nrunp\nfpremstep\n'
        body += f'ldc {OUTPUT}\nfpstnldb\nldc {OUTPUT+8}\nfpstnldb\n'
        body += readback(OUTPUT, 4) + 'j fixture_done\n'
        body += 'high_rem:\n' + initialise_high()
        body += 'fpremfirst\n' + entry(0x9c) + 'stopp\nfixture_done:\n'
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels, (0, 0x3ff00000, 0x55555555, 0x44355555))
        self.assertFalse(fp[-1]['error'])
        self.assertEqual(sum(frame['op'] == 0x90 for frame in fp), 1)

    def test_noround_hidden_significands_survive_high_overwrite(self):
        # ACWG p64 conversion, original integer 2**62 + 2**38 + 1. Both
        # differently scaled exact halves are tagged SN before preemption.
        # Restoring only visible SN bits would lose the midpoint bit.
        body = register_process('high_noround', HIGH_WS)
        body += seed(DATA, 1, 0x40000040)
        body += f'ldc {DATA}\ndup\nfpb32tor64\n' + entry(0x0d)
        body += 'ldnlp 1\nfpi32tor64\n' + entry(0x0a) + entry(0x0d)
        body += entry(0x23) + entry(0x22) + f'ldc {HIGH_WS}\nrunp\n'
        body += f'fpadd\nldc {OUTPUT}\nfpstnlsn\nfptesterr\nldc {OUTPUT+4}\nstnl 0\n'
        body += readback(OUTPUT, 2) + 'j fixture_done\n'
        body += 'high_noround:\n' + initialise_high('db', 6) + 'stopp\nfixture_done:\n'
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels, (0x5e800001, 0))
        addition = next(frame for frame in fp if frame['op'] == 0x87)
        self.assertTrue(addition['error'])
        self.assertFalse(fp[-1]['error'])

    def test_high_timer_wakeup_restores_low_rounding_and_error(self):
        # The first high activation parks in TIN. Its later timer wakeup
        # interrupts the low loop, clobbers every live FP value/control and
        # stops. Both low resumes must restore the same pending FP state.
        flag = OUTPUT+8
        body = register_process('timer_high', HIGH_WS)
        body += seed(DATA, 0x3f000000) + seed(flag, 0)
        body += f'ldc {DATA}\nfpldnlsn\n' + entry(0x23) + entry(4)
        body += f'ldc {HIGH_WS}\nrunp\n'
        body += f'''timer_wait:
ldc {flag}
ldnl 0
eqc 0
cj timer_resumed
j timer_wait
timer_resumed:
fpint
ldc {OUTPUT}
fpstnlsn
fptesterr
ldc {OUTPUT+4}
stnl 0
'''
        body += readback(OUTPUT, 3) + 'j fixture_done\n'
        body += 'timer_high:\nldtimer\nadc 20\ntin\n'
        body += initialise_high('db', 6)
        body += f'ldc 1\nldc {flag}\nstnl 0\nstopp\nfixture_done:\n'
        cpu, fp, labels = self.run_fp(body)
        self.assert_readback(cpu, labels, (0x3f800000, 0, 1))
        rounded = next(frame for frame in fp if frame['op'] == 0xa1)
        self.assertTrue(rounded['error'])
        self.assertFalse(fp[-1]['error'])
