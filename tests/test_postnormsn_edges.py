"""Literal post-normalization RTL results and workspace preservation."""
from scripts.rtl_sources import source_path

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
from tpasm import assemble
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
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode: raise RuntimeError(result.stdout+result.stderr)

    def test_external_workspace_response_stalls(self):
        blob, _ = assemble('ajw -8\nldc 0\nldc 1\nldc 1\npostnormsn\n')
        image = pathlib.Path(self.build.name)/'image.bin'; image.write_bytes(blob)
        for delay in (0, 1, 13):
            with self.subTest(delay=delay):
                result = subprocess.run([self.build.name+'/Vpostnormsn_stall_dut',
                                         str(image), str(delay)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertIn('reads=1', result.stdout)
