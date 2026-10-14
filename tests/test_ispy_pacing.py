"""Independent pacing adapter checks: no core or external ISPY timeout involved."""
from pathlib import Path
import json
import socket
import struct
import sys
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestIspyPacing(unittest.TestCase):
    def test_age_reset_backpressure_and_zero_delay(self):
        # Compile the wrapper-local adapter alone: source data is deliberately
        # outside this module, so no queue or data reordering can be introduced.
        cpp = r'''#include "Vispy_lane_delay.h"
#include "verilated.h"
#include <cassert>
int main() {
    Vispy_lane_delay m;
    auto tick = [&]() { m.clk_i=0; m.eval(); m.clk_i=1; m.eval();
                       m.clk_i=0; m.eval(); };
    for (unsigned delay : {0u,14u,28u,56u}) {
        m.delay_i=delay; m.valid_i=0; m.ack_i=0; m.rst_i=1; tick();
        m.rst_i=0; m.valid_i=1; m.eval();
        for (unsigned age=0; age<delay; ++age) {
            assert(!m.ready_o); tick();
        }
        assert(m.ready_o);
        // Receiver backpressure must leave the matured byte available.
        for (int i=0;i<7;++i) { tick(); assert(m.ready_o); }
        m.ack_i=1; tick(); m.ack_i=0; m.eval();
        assert(m.ready_o == (delay==0));
        // A continuously valid next byte receives a fresh full delay.
        for (unsigned age=0; age<delay; ++age) {
            assert(!m.ready_o); tick();
        }
        assert(m.ready_o);
        m.rst_i=1; tick(); m.rst_i=0; m.eval();
        assert(m.ready_o == (delay==0));
        m.valid_i=0; tick(); m.valid_i=1; m.eval();
        assert(m.ready_o == (delay==0));
    }
    m.final();
}
'''
        with tempfile.TemporaryDirectory(prefix='ispy-pacing-') as tmp:
            root = Path(tmp)
            harness = root/'check.cpp'
            harness.write_text(cpp.replace('#include <cassert>',
                                           '#include <cassert>\n#include <initializer_list>'))
            obj = root/'obj'
            command = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '2',
                       '--top-module', 'ispy_lane_delay', '-Wno-fatal',
                       '--Mdir', str(obj), str(ROOT/'rtl/simulation/ispy_net.v'),
                       str(harness), '-o', 'check']
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(obj/'check')], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_host_transport_preserves_bytes_at_each_delay(self):
        from tpasm import assemble
        sys.path.insert(0, str(ROOT/'scripts'))
        import run_sim
        executables = {
            'self': run_sim.build('ispy_net',
                genvars=['-GTOPOLOGY=0', '-GNODES=1'], tag='_single'),
            'external': run_sim.build('ispy_net',
                genvars=['-GTOPOLOGY=0', '-GNODES=1', '-GSELF_TICK=0'],
                tag='_single_external_tick'),
        }
        blob, _ = assemble('ldc 0x80000e00\ngajw\nldc 0x80000000\n'
                           'ldc 0x11223344\noutword\nstopp\n')
        stream = bytes([len(blob)]) + blob
        for policy, delay in (('self', 0), ('self', 14), ('self', 28),
                              ('self', 56), ('external', 28)):
            executable = executables[policy]
            with self.subTest(policy=policy, delay=delay), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sock, trace = root/'host.sock', root/'events.jsonl'
                process = subprocess.Popen([str(executable), '--socket', str(sock),
                    '--link-delay', str(delay), '--link-trace-out', str(trace),
                    '--steps', '0', '--max-cycles', '2000000'],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    self.assertTrue(process.stdout.readline().startswith('LISTEN '))
                    with socket.socket(socket.AF_UNIX) as host:
                        host.settimeout(10)
                        host.connect(str(sock))
                        host.sendall(b'D' + struct.pack('<H', len(stream)) + stream)
                        def read_bytes(count):
                            received = b''
                            while len(received) < count:
                                chunk = host.recv(count - len(received))
                                self.assertTrue(chunk, 'transport closed before output')
                                received += chunk
                            return received
                        output = b''
                        while len(output) < 4:
                            header = read_bytes(3)
                            self.assertEqual(header[0], ord('d'))
                            output += read_bytes(struct.unpack('<H', header[1:])[0])
                        self.assertEqual(output, bytes.fromhex('44332211'))
                        host.sendall(b'Q')
                    stdout, stderr = process.communicate(timeout=10)
                    self.assertEqual(process.returncode, 0, stdout + stderr)
                    self.assertIn(f'"timer_policy":"{policy}"', stdout)
                    events = [json.loads(line) for line in trace.read_text().splitlines()]
                    self.assertEqual(bytes(e['byte'] for e in events
                        if e['direction'] == 'host_to_node'), stream)
                    self.assertEqual(bytes(e['byte'] for e in events
                        if e['direction'] == 'node_to_host'), output)
                    cycles = [e['cycle'] for e in events]
                    self.assertEqual(cycles, sorted(cycles))
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
                    process.stdout.close()
                    process.stderr.close()
