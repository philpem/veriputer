"""Phase 7f step 1 gate: Unix-socket host-link transport.

`tb/tb_ispy.cpp` exposes the simulated T425's Link0 parallel byte lane (the
same lane tb_boot drives, not the bit-serial link_serial layer) over an
AF_UNIX SOCK_STREAM socket. This test drives that transport exactly as a
host link tool would:

  * reset the core ('R');
  * poke a word through the boot receiver and peek it back ('D' control 0/1),
    proving both directions of the lane carry bytes intact;
  * count-load a tiny program and observe the core boot from MemStart
    (0x80000070) by reading the commit trace;
  * quit ('Q') and check a clean exit.

The socket protocol (multi-byte fields little-endian) is:
  'D' host->DUT  u16 len + payload (Link0 input lane bytes)
  'd' DUT->host  u16 len + payload (Link0 output lane bytes)
  'R' reset      'A' pulse Analyse      'E' query Error pin -> 'e' + 1 byte
  'Q' quit
"""

import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
EXE = os.path.join(ROOT, 'obj', 't425_top_ispy', 'ispy_sim')

FRAME_D = ord('D')
FRAME_d = ord('d')
FRAME_R = ord('R')
FRAME_A = ord('A')
FRAME_E = ord('E')
FRAME_e = ord('e')
FRAME_Q = ord('Q')


def verilator_available():
    return shutil.which('verilator') is not None


class LinkClient:
    """Framed client for the ispy transport socket."""

    def __init__(self, sock):
        self.s = sock
        self.buf = b''

    def send(self, ftype, payload=b''):
        if ftype in (FRAME_R, FRAME_A, FRAME_Q):
            self.s.sendall(bytes([ftype]))
        else:
            self.s.sendall(bytes([ftype]) +
                           struct.pack('<H', len(payload)) + payload)

    def _fill(self, timeout):
        self.s.settimeout(timeout)
        b = self.s.recv(4096)
        if not b:
            raise EOFError('server closed the socket')
        self.buf += b

    def read_frame(self, timeout=10):
        deadline = time.time() + timeout
        while True:
            if len(self.buf) >= 1:
                t = self.buf[0]
                if t in (FRAME_d, FRAME_e):
                    if len(self.buf) >= 3:
                        ln = self.buf[1] | (self.buf[2] << 8)
                        if len(self.buf) >= 3 + ln:
                            payload = self.buf[3:3 + ln]
                            self.buf = self.buf[3 + ln:]
                            return t, payload
                else:
                    self.buf = self.buf[1:]   # unknown byte: drop
                    continue
            if time.time() > deadline:
                raise TimeoutError('timed out waiting for a frame')
            self._fill(min(10, max(0.1, deadline - time.time())))

    def read_bytes(self, n, timeout=10):
        out = b''
        deadline = time.time() + timeout
        while len(out) < n:
            t, payload = self.read_frame(max(0.1, deadline - time.time()))
            if t == FRAME_d:
                out += payload
        return out


@unittest.skipUnless(verilator_available(), 'verilator not installed')
class TestIspyTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not verilator_available():
            raise unittest.SkipTest('verilator not installed')
        cls.bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(cls.bindir, exist_ok=True)

        # assemble the minimal count-loaded image explicitly (tests/ispy is
        # not part of the trace corpus).
        cls.prog_bin = os.path.join(cls.bindir, 'ispy_boot.bin')
        subprocess.run(
            [sys.executable, os.path.join(TOOLS, 'tpasm.py'),
             os.path.join(ROOT, 'tests', 'ispy', 'ispy_boot.asm'),
             '-o', cls.prog_bin, '-l', cls.prog_bin + '.lst'],
            check=True, cwd=ROOT,
            env={**os.environ, 'PYTHONPATH': TOOLS})

        # build the ispy model (fixed object dir: obj/t425_top_ispy)
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'ispy', '--build-only'],
            capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            raise RuntimeError(f'ispy build failed:\n{r.stdout}\n{r.stderr}')
        cls.exe = EXE
        assert os.path.exists(cls.exe), f'missing {cls.exe}'

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ispy_')
        self.sock_path = os.path.join(self.tmp, 'ispy.sock')
        self.trace_path = os.path.join(self.tmp, 'trace.jsonl')
        self.mem_path = os.path.join(self.tmp, 'memory.json')
        self.client_sock = None
        self.proc = subprocess.Popen(
            [self.exe, '--socket', self.sock_path, '--entry', '0x80000070',
             '--trace-out', self.trace_path, '--mem-out', self.mem_path, '--steps', '64',
             '--max-cycles', '3000000', '--timeout-secs', '10'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def tearDown(self):
        if self.client_sock is not None:
            self.client_sock.close()
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for pipe in (self.proc.stdout, self.proc.stderr):
            if pipe:
                pipe.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connect(self):
        line = self.proc.stdout.readline()
        self.assertTrue(line.startswith('LISTEN '),
                        f'unexpected readiness line: {line!r}')
        self.assertEqual(line.split()[1], self.sock_path)
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.settimeout(10)
        c.connect(self.sock_path)
        self.client_sock = c
        return LinkClient(c)

    def assemble(self, name):
        out = os.path.join(ROOT, 'sim', 'build', name + '.bin')
        subprocess.run(
            [sys.executable, os.path.join(TOOLS, 'tpasm.py'),
             os.path.join(ROOT, 'tests', 'ispy', name + '.asm'),
             '-o', out, '-l', out + '.lst'],
            check=True, cwd=ROOT, env={**os.environ, 'PYTHONPATH': TOOLS})
        with open(out, 'rb') as f:
            return f.read()

    def test_poke_peek_and_boot(self):
        cli = self.connect()

        # reset the core, then poke a word and read it back. Frames are
        # serviced in order, so the peek reply (read_bytes) is the sync point
        # for both the reset and the poke.
        cli.send(FRAME_R)
        addr, data = 0x80000FF0, 0xDEADBEEF
        cli.send(FRAME_D, bytes([0x00]) + struct.pack('<I', addr) +
                 struct.pack('<I', data))
        cli.send(FRAME_D, bytes([0x01]) + struct.pack('<I', addr))
        reply = cli.read_bytes(4)
        self.assertEqual(struct.unpack('<I', reply)[0], data,
                         f'peek reply {reply.hex()}')

        # count-load the tiny program; the core boots from MemStart
        with open(self.prog_bin, 'rb') as f:
            prog = f.read()
        self.assertGreater(len(prog), 1)
        cli.send(FRAME_D, bytes([len(prog)]) + prog)

        # wait for the first commit record to be flushed, then quit
        deadline = time.time() + 10
        first = None
        while time.time() < deadline:
            if os.path.exists(self.trace_path):
                with open(self.trace_path) as f:
                    lines = [ln for ln in f if ln.strip()]
                if lines:
                    first = json.loads(lines[0])
                    break
            time.sleep(0.02)
        self.assertIsNotNone(first, 'no commit trace appeared after boot')
        self.assertEqual(first['pc'], 0x80000070,
                         f"first record pc = {first['pc']:#x}")

        cli.send(FRAME_Q)
        self.proc.wait(timeout=10)
        self.assertEqual(self.proc.returncode, 0,
                         f'harness exit {self.proc.returncode}: '
                         f'{self.proc.stderr.read()}')

    def test_reset_retains_real_boot_pokes_and_observed_memory(self):
        cli = self.connect()

        def peek(address):
            cli.send(FRAME_D, bytes([1]) + struct.pack('<I', address))
            return struct.unpack('<I', cli.read_bytes(4))[0]

        # Cold RAM/register values are not privately seeded by the harness.
        for address in (0x80000024, 0x80000028):
            self.assertEqual(peek(address), 0)
        values = {0x80000024: 0x80000b00, 0x80000028: 0x80000b80,
                  0x80000e40: 0x12345678}
        for address, value in values.items():
            cli.send(FRAME_D, bytes([0]) + struct.pack('<II', address, value))
            self.assertEqual(peek(address), value)
        cli.send(FRAME_R)
        for address, value in values.items():
            self.assertEqual(peek(address), value)
        cli.send(FRAME_Q)
        self.proc.wait(timeout=10)
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr.read())
        with open(self.mem_path) as stream:
            memory = json.load(stream)
        for address, value in values.items():
            self.assertEqual(memory[f'{address:08x}'], value)

    def test_boot_rearm_drops_stale_rx_byte(self):
        """FINDINGS F43: a wire byte buffered by link_port's in-channel just
        before `start` re-arms the boot receiver must be discarded, not
        delivered to the next stage's first `in`.

        Stage 1 (`reboot_p1`) inputs one byte and then executes `start`. The
        next byte on the lane is stage 2's bootstrap control byte; it is
        already queued, so stage 1's in-channel buffers it while idle. On the
        pre-fix RTL that buffered byte survived the re-arm and was delivered
        to stage 2's `in` instead of the byte the host actually queued.
        """
        p1 = self.assemble('reboot_p1')
        p2 = self.assemble('reboot_p2')
        cli = self.connect()
        cli.send(FRAME_D, bytes([len(p1)]) + p1)     # stage 1 count-load
        cli.send(FRAME_D, bytes([0xAB]))             # consumed by stage 1 in
        cli.send(FRAME_D, bytes([len(p2)]) + p2)     # stage 2 bootstrap
        cli.send(FRAME_D, bytes([0xCD]))             # consumed by stage 2 in

        deadline = time.time() + 10
        got = None
        while time.time() < deadline:
            if os.path.exists(self.trace_path):
                with open(self.trace_path) as f:
                    for line in f:
                        if not line.strip():
                            continue
                        for w in json.loads(line)['writes']:
                            if w[0] == 0x80000F08:
                                got = w[2]
            if got is not None:
                break
            time.sleep(0.02)
        self.assertEqual(got, 0xCD, f'stage 2 read {got!r}, expected 0xCD')
        cli.send(FRAME_Q)
        self.proc.wait(timeout=10)
        self.assertEqual(self.proc.returncode, 0,
                         f'harness exit {self.proc.returncode}')

    def test_error_pin_query(self):
        cli = self.connect()
        cli.send(FRAME_E)
        t, payload = cli.read_frame()
        self.assertEqual(t, FRAME_e)
        self.assertEqual(len(payload), 1)
        self.assertIn(payload[0], (0, 1))
        cli.send(FRAME_Q)
        self.proc.wait(timeout=10)
        self.assertEqual(self.proc.returncode, 0)


if __name__ == '__main__':
    unittest.main()
