"""Focused observer checks, independent of CPU and diagnostic execution."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('g++'), 'C++ compiler required')
class TestIspyTraceObserver(unittest.TestCase):
    def test_dma_partial_lanes_copy_words_and_reset_pending_writes(self):
        sources = ['#include <map>\n#include <vector>\n#include <cstdint>\n'
                   '#include <cstdio>\n#include <cassert>\n#include <string>\n']
        for index, name in enumerate(('ispy', 'ispy2', 'ispy_net')):
            source = (ROOT/f'tb/tb_{name}.cpp').read_text()
            start = source.index('struct Trace {')
            end = source.index('\n};', start) + 3
            sources.append(f'namespace probe{index} {{\n'+source[start:end]+'\n}\n')
        sources.append('''
template<class Trace> void check() {
    Trace trace;
    // Real DMA updates the mirror, without creating CPU logical writes.
    trace.note_engine(0x80000024, 15, 0x11223344);
    assert(trace.wa.empty());
    trace.note_byte(0x80000024, 10, 0xaabbccdd);
    assert(trace.mirror[0x80000024] == 0xaa22cc44);
    assert((trace.wa == std::vector<uint32_t>{0x80000025,0x80000027}));
    assert((trace.wo == std::vector<uint32_t>{0x33,0x11}));
    assert((trace.wn == std::vector<uint32_t>{0xcc,0xaa}));
    trace.cancel_pending();
    assert(trace.wa.empty() && trace.wo.empty() && trace.wn.empty());
    assert(trace.mirror[0x80000024] == 0xaa22cc44);
    // Physical MOVE word strobes expand in ascending logical-byte order.
    for(unsigned lane=0;lane<4;lane++)
        trace.note_byte(0x80000024,1u<<lane,0x12345678);
    assert((trace.wo == std::vector<uint32_t>{0x44,0xcc,0x22,0xaa}));
    trace.cancel_pending();
    trace.note_word(0x80000024,0xdeadbeef);
    assert(trace.wo[0] == 0x12345678 && trace.mirror[0x80000024] == 0xdeadbeef);
    trace.cancel_pending();
    trace.note_engine(0x80000024,5,0x00110022);
    assert(trace.mirror[0x80000024] == 0xde11be22 && trace.wa.empty());
}
int main() {
    check<probe0::Trace>();check<probe1::Trace>();check<probe2::Trace>();
}
''')
        with tempfile.TemporaryDirectory(prefix='ispy_trace_') as directory:
            source = Path(directory)/'check.cpp'
            source.write_text(''.join(sources))
            executable = Path(directory)/'check'
            subprocess.run(['g++', '-std=c++17', str(source), '-o', str(executable)],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, capture_output=True, text=True)


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestIspyReservedReset(unittest.TestCase):
    def test_real_boot_poke_on_first_reset_edge_is_observed(self):
        from scripts.rtl_sources import sources_for
        from scripts.verilator_cache import build_model
        command = [
            'verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
            str(ROOT/'tb/ispy_observation.vlt'), '-I'+str(ROOT/'rtl/t425'),
            '--top-module', 't425_top', '--Mdir', 'unused', '-GSELF_TICK=0',
            *map(str, sources_for('t425_top')),
            str(ROOT/'tests/fixtures/ispy-reserved-reset/check.cpp'),
            '-CFLAGS', '-std=c++17 -I'+str(ROOT/'tb'),
        ]
        executable = build_model(command, timeout=120)
        result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn('reserved POKE/reset actual-write observation PASS', result.stdout)
        from tpasm import assemble
        code, _ = assemble('ldc 0x87654321\nldc 0x80000024\nstnl 0\nstopp\n')
        with tempfile.TemporaryDirectory(prefix='ispy_reserved_store_') as directory:
            payload = Path(directory)/'program.bin'
            payload.write_bytes(code)
            result = subprocess.run([str(executable),str(payload)],
                                    capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('reserved CPU STNL/reset cancellation PASS',result.stdout)
        code, _ = assemble('ldc 0x87654321\nldc 0x80000400\nstnl 0\n'
                           'ldc 0x80000400\nldc 0x80000024\nldc 4\nmove\nstopp\n')
        with tempfile.TemporaryDirectory(prefix='ispy_reserved_move_') as directory:
            payload=Path(directory)/'program.bin'
            payload.write_bytes(code)
            result=subprocess.run([str(executable),str(payload),'move'],
                                  capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('reserved CPU MOVE/reset actual-write observation PASS',result.stdout)
