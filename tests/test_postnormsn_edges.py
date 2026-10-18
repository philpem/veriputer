"""Literal post-normalization RTL results and workspace preservation."""
from scripts.rtl_sources import source_path
from scripts.verilator_cache import build_model

from tests.core_edge_utils import BaseCoreRtl
from tests.postnormsn_vectors import VECTORS, source


class TestPostnormsnRtl(BaseCoreRtl):

    def test_vectors(self):
        for w0, exponent, high, low, a, b, c in VECTORS:
            for sticky in (False, True):
                with self.subTest(w0=w0, exponent=exponent, sticky=sticky):
                    rows = self.run_source(source(w0, exponent, high, low, sticky),
                                           10 + int(sticky))
                    pn = 6 + int(sticky)
                    self.assertEqual(rows[pn]['op'], 0x6c)
                    self.assertEqual((rows[pn]['A'], rows[pn]['B'], rows[pn]['C']),
                                     (a, b, c))
                    self.assertEqual(rows[pn+1]['A'], w0 & 0xffffffff)
                    self.assertEqual(rows[pn+2]['A'], int(not sticky))


import pathlib
import shutil
import subprocess
import tempfile
import unittest
from tests.protocol_rom import prepare, check_startup
from tests.fp_boot_artifacts import run_artifact
from tests.core_edge_utils import ROOT


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestPostnormsnStall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='postnormsn-stall-')
        cls.addClassCleanup(cls.build.cleanup)
        cmd = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '1', '-Wno-fatal',
               '--top-module', 'postnormsn_stall_dut', '--Mdir', cls.build.name,
               str(ROOT/'tb/postnormsn_stall_dut.v')]
        cmd += [str(source_path(f'{name}.v', ROOT)) for name in
                ('t425_core', 'core_regs', 't425_div', 't425_mul', 't425_shift', 't425_longshift', 't425_norm', 't425_bitcnt', 't425_crc')]
        cmd += [str(ROOT/'tb/tb_postnormsn_stall.cpp')]
        cls.exe = build_model(cmd)

    def test_external_workspace_response_stalls(self):
        body = 'ajw -8\nldc 0\nldc 1\nldc 1\npostnormsn\n'
        setup = 'ldc 0\nldc 0x80000fe0\nstnl 0\n'
        for delay in (0, 1, 13):
            with self.subTest(delay=delay):
                directory, entry, expected = prepare(self.id() + f'/{delay}', body, setup)
                result = run_artifact([str(self.exe), str(directory / 'rom.bin'),
                                       str(delay), hex(entry), str(directory / 'trace.jsonl')], directory)
                self.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
                self.assertIn('reads=1', result.stdout)
                check_startup(self, directory, entry, expected)
