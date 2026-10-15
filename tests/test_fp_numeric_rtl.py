"""Original numerical FP instruction fixtures, with complete CPU/FP traces."""
from tests.core_edge_utils import BaseCoreRtl, run_sim
from tests import test_fpu_stack_rtl as fixtures
from tests.test_fpu_stack_rtl import DATA, OUTPUT, seed, readback


class TestFpNumericRtl(BaseCoreRtl):
    run_fp = fixtures.TestFpuStackRtl.run_fp
    assert_readback = fixtures.TestFpuStackRtl.assert_readback

    @classmethod
    def setUpClass(cls):
        cls.exe = run_sim.build('t425_top', genvars=['-GINCLUDE_T800_OPS=1'],
                                include_t805_fpu=True)

    def test_arithmetic_precision_and_complete_observations(self):
        for suffix, two, three, expected in (
                ('sn', (0x40000000,), (0x40400000,),
                 {'fpadd':0x40a00000,'fpsub':0xbf800000,'fpmul':0x40c00000,'fpdiv':0x3f2aaaab}),
                ('db', (0,0x40000000), (0,0x40080000),
                 {'fpadd':0x4014000000000000,'fpsub':0xbff0000000000000,
                  'fpmul':0x4018000000000000,'fpdiv':0x3fe5555555555555})):
            width = 4*len(two)
            for operation,bits in expected.items():
                with self.subTest(suffix=suffix, operation=operation):
                    body=seed(DATA,*two,*three)
                    body+=f'ldc {DATA}\nfpldnl{suffix}\nldc {DATA+width}\nfpldnl{suffix}\n{operation}\n'
                    body+=f'ldc {OUTPUT}\nfpstnl{suffix}\n'+readback(OUTPUT,len(two))
                    cpu,fp,labels=self.run_fp(body)
                    self.assert_readback(cpu,labels,tuple((bits>>(32*i))&0xffffffff for i in range(len(two))))
                    self.assertFalse(fp[-1]['error'])

    def test_integer_loads_conversion_selectors_and_truncating_store(self):
        for operation,expected in [('fpi32tor32',0xcf000000),
                                   ('fpi32tor64',0xc1e0000000000000),
                                   ('fpb32tor64',0x41e0000000000000)]:
            with self.subTest(operation=operation):
                suffix='sn' if operation.endswith('32') else 'db'
                count=1 if suffix=='sn' else 2
                body=seed(DATA,0x80000000)+f'ldc {DATA}\n{operation}\nldc {OUTPUT}\nfpstnl{suffix}\n'
                body+=readback(OUTPUT,count)
                cpu,_,labels=self.run_fp(body)
                self.assert_readback(cpu,labels,tuple((expected>>(32*i))&0xffffffff for i in range(count)))
        # -2.5 -> nearest integral -2.0, then exact widen/narrow and store int.
        body=seed(DATA,0xc0200000)+f'ldc {DATA}\nfpldnlsn\nfpint\nldc 7\nfpentry\nldc 8\nfpentry\nldc {OUTPUT}\nfpstnli32\n'
        cpu,_,labels=self.run_fp(body+readback(OUTPUT,1))
        self.assert_readback(cpu,labels,(0xfffffffe,))

    def test_combined_memory_arithmetic_and_scale(self):
        for operation,expected in [('fpldnladddb',0x4014000000000000),
                                   ('fpldnlmuldb',0x4018000000000000)]:
            body=seed(DATA,0,0x40000000,0,0x40080000)
            body+=f'ldc {DATA}\nfpldnldb\nldc {DATA+8}\n{operation}\nldc 0x11\nfpentry\nldc 0x12\nfpentry\n'
            body+=f'ldc {OUTPUT}\nfpstnldb\n'+readback(OUTPUT,2)
            cpu,_,labels=self.run_fp(body)
            self.assert_readback(cpu,labels,(expected&0xffffffff,expected>>32))

    def test_invalid_nan_and_overflow_error_is_sticky(self):
        for left,right,operation,expected in [(0x7f800000,0xff800000,'fpadd',0x7f880000),
                                              (0x7f7fffff,0x40000000,'fpmul',0x7f800000),
                                              (0,0,'fpdiv',0x7fc00000)]:
            body=seed(DATA,left,right)+f'ldc {DATA}\nfpldnlsn\nldc {DATA+4}\nfpldnlsn\n{operation}\n'
            body+=f'ldc {OUTPUT}\nfpstnlsn\n'+readback(OUTPUT,1)
            cpu,fp,labels=self.run_fp(body)
            self.assert_readback(cpu,labels,(expected,))
            self.assertTrue(fp[-1]['error'])
