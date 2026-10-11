"""Independent host demand-read protocol and watchdog checks; no RTL required."""
import ctypes
import os
import re
import sys
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def receive(peer, count):
    data = b''
    while len(data) < count:
        chunk = peer.recv(count - len(data))
        if not chunk:
            raise EOFError('client closed before request completed')
        data += chunk
    return data


def frame(kind, payload):
    return kind + struct.pack('<H', len(payload)) + payload


def request(peer):
    wire = receive(peer, 13)
    if wire[0:1] != b'r':
        raise AssertionError(f'expected read demand, got {wire!r}')
    return struct.unpack('<IQ', wire[1:])


@unittest.skipUnless(shutil.which('gcc'), 'gcc required')
class TestReadLinkTimeout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='readlink-protocol-')
        cls.addClassCleanup(cls.directory.cleanup)
        library = Path(cls.directory.name)/'transport.so'
        result = subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-o', str(library),
            str(ROOT/'tb/verilatorlink.c'), '-I'+str(ROOT/'third_party/INMOS-ispy')],
            capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        cls.link = ctypes.CDLL(str(library), use_errno=True)
        cls.link.OpenLink.argtypes = [ctypes.c_char_p]
        cls.link.OpenLink.restype = ctypes.c_int
        cls.link.CloseLink.argtypes = [ctypes.c_int]
        cls.link.ReadLink.argtypes = [ctypes.c_int, ctypes.c_void_p,
                                     ctypes.c_uint, ctypes.c_int]
        cls.link.ReadLink.restype = ctypes.c_int
        cls.link.TestRead.argtypes = [ctypes.c_int]
        cls.link.TestRead.restype = ctypes.c_int

    def session(self, handler, operation, environment=None, negotiate=True):
        """Real AF_UNIX peer; its scripted expectations do not reuse transport code."""
        with tempfile.TemporaryDirectory(prefix='readlink-peer-') as tmp:
            path = str(Path(tmp)/'host.sock')
            errors = []
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                listener.listen(1)
                def serve():
                    try:
                        with listener.accept()[0] as peer:
                            peer.settimeout(3)
                            if negotiate:
                                self.assertEqual(receive(peer, 1), b'V')
                                peer.sendall(frame(b'v', b'\x01'))
                            handler(peer)
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # Watchdog faults deliberately close the transport.
                    except BaseException as error:
                        errors.append(error)
                server = threading.Thread(target=serve)
                server.start()
                with mock.patch.dict(os.environ, environment or {}):
                    fd = self.link.OpenLink(os.fsencode(path))
                    try:
                        result = operation(fd)
                    finally:
                        if fd >= 0:
                            self.link.CloseLink(fd)
                server.join(4)
                self.assertFalse(server.is_alive(), 'fake server did not finish')
                if errors:
                    raise errors[0]
                return result

    def read(self, fd, count, timeout=1):
        self.assertGreaterEqual(fd, 0)
        buffer = ctypes.create_string_buffer(count)
        got = self.link.ReadLink(fd, buffer, count, timeout)
        return got, buffer.raw[:max(0, got)]

    def test_api_timeout_is_simulated_duration_under_fast_and_slow_peers(self):
        for delay in (0, .2):
            with self.subTest(delay=delay):
                def handler(peer):
                    self.assertEqual(request(peer), (2, 100000))
                    time.sleep(delay)  # Slower than the former 100ms wall timeout.
                    peer.sendall(frame(b'd', b'AB') + frame(b't', b'\0'))
                result = self.session(handler, lambda fd: self.read(fd, 2),
                                      {'T425_READ_TIMEOUT_MS': '1'})
                self.assertEqual(result, (2, b'AB'))

    def test_timeout_default_and_positive_units(self):
        def handler(peer):
            for timeout_us in (10000000, 10000000, 300000):
                self.assertEqual(request(peer), (1, timeout_us))
                peer.sendall(frame(b't', b'\x01'))
        def operation(fd):
            return [self.read(fd, 1, timeout) for timeout in (0, -1, 3)]
        self.assertEqual(self.session(handler, operation), [(0, b'')] * 3)

    def test_partial_and_empty_expiry_are_counts_not_transport_faults(self):
        def handler(peer):
            self.assertEqual(request(peer), (3, 100000))
            peer.sendall(frame(b'd', b'A') + frame(b'd', b'B') + frame(b't', b'\x01'))
            self.assertEqual(request(peer), (1, 100000))
            peer.sendall(frame(b't', b'\x01'))
        self.assertEqual(self.session(handler,
            lambda fd: [self.read(fd, 3), self.read(fd, 1)]), [(2, b'AB'), (0, b'')])

    def test_fragmented_replies_and_completion_marker_drained_between_reads(self):
        def handler(peer):
            self.assertEqual(request(peer), (2, 100000))
            for byte in frame(b'd', b'AB'):
                peer.sendall(bytes([byte]))
            # Client must wait for this marker even though Count bytes arrived.
            time.sleep(.03)
            for byte in frame(b't', b'\0'):
                peer.sendall(bytes([byte]))
            self.assertEqual(request(peer), (1, 100000))
            peer.sendall(frame(b'd', b'C') + frame(b't', b'\0'))
        self.assertEqual(self.session(handler,
            lambda fd: [self.read(fd, 2), self.read(fd, 1)]), [(2, b'AB'), (1, b'C')])

    def test_large_count_uses_multiple_u16_payload_frames(self):
        def handler(peer):
            self.assertEqual(request(peer), (65536, 100000))
            peer.sendall(frame(b'd', b'A' * 65535) + frame(b'd', b'B') +
                         frame(b't', b'\0'))
        self.assertEqual(self.session(handler, lambda fd: self.read(fd, 65536)),
                         (65536, b'A' * 65535 + b'B'))

    def test_testread_peeks_without_consuming_byte(self):
        def handler(peer):
            self.assertEqual(receive(peer, 1), b'P')
            peer.sendall(frame(b'p', b'\x01'))
            self.assertEqual(receive(peer, 1), b'P')
            peer.sendall(frame(b'p', b'\x01'))
            self.assertEqual(request(peer), (1, 100000))
            peer.sendall(frame(b'd', b'Z') + frame(b't', b'\0'))
        def operation(fd):
            return self.link.TestRead(fd), self.link.TestRead(fd), self.read(fd, 1)
        self.assertEqual(self.session(handler, operation), (1, 1, (1, b'Z')))

    def test_wall_watchdog_is_whole_exchange_and_not_simulated_expiry(self):
        def handler(peer):
            self.assertEqual(request(peer), (2, 100000))
            # Every gap is below the watchdog; the whole exchange exceeds it.
            for response in (frame(b'd', b'A'), frame(b'd', b'B'), frame(b't', b'\0')):
                time.sleep(.035)
                peer.sendall(response)
        result = self.session(handler, lambda fd: self.read(fd, 2),
                              {'T425_HOST_WATCHDOG_MS': '60'})
        self.assertLess(result[0], 0)  # Expiry without bytes would return zero.

    def test_malformed_frames_and_closure_are_transport_faults(self):
        for response in (b'', frame(b't', b''), frame(b't', b'\x02'),
                         frame(b't', b'\0'), frame(b'd', b'A') + frame(b't', b'\x01'),
                         frame(b'd', b'AB') + frame(b't', b'\0'),
                         frame(b'x', b'?')):
            with self.subTest(response=response):
                def handler(peer):
                    self.assertEqual(request(peer), (1, 100000))
                    if response:
                        peer.sendall(response)
                self.assertLess(self.session(handler, lambda fd: self.read(fd, 1))[0], 0)

    def test_incompatible_negotiation_fails_before_read(self):
        def handler(peer):
            self.assertEqual(receive(peer, 1), b'V')
            peer.sendall(frame(b'v', b'\x02'))
        self.assertLess(self.session(handler, lambda fd: fd, negotiate=False), 0)

    def test_invalid_watchdog_values_keep_working_default(self):
        for value in ('', '0', '-1', 'garbage', '1ms', ' 1', '+1',
                      '2147483648', '999999999999999999999999'):
            with self.subTest(value=value):
                def handler(peer):
                    self.assertEqual(request(peer), (1, 100000))
                    time.sleep(.02)
                    peer.sendall(frame(b'd', b'X') + frame(b't', b'\0'))
                self.assertEqual(self.session(handler, lambda fd: self.read(fd, 1),
                    {'T425_HOST_WATCHDOG_MS': value}), (1, b'X'))


@unittest.skipUnless(shutil.which('g++'), 'g++ required')
class TestSimulatorReadProtocol(unittest.TestCase):
    def test_cycle_deadlines_and_buffer_ownership(self):
        with tempfile.TemporaryDirectory(prefix='read-protocol-cycles-') as tmp:
            executable = Path(tmp)/'check'
            built = subprocess.run(['g++', '-std=c++17', '-O2', '-pthread',
                '-I'+str(ROOT/'tb'), str(ROOT/'tb/tb_ispy_read_protocol.cpp'),
                '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


@unittest.skipUnless(shutil.which('verilator'), 'verilator required')
class TestRtlDemandReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT/'scripts'))
        import run_sim
        cls.executable = run_sim.build('ispy_net',
            genvars=['-GTOPOLOGY=0', '-GNODES=1'], tag='_single')

    def server(self, operation, clock_mhz=20):
        with tempfile.TemporaryDirectory(prefix='rtl-demand-read-') as tmp:
            path = str(Path(tmp)/'host.sock')
            process = subprocess.Popen([str(self.executable), '--socket', path,
                '--steps', '0', '--max-cycles', '20000000',
                '--clock-mhz', str(clock_mhz)], stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True,
                env={**os.environ, 'ISPYSOCK_DEBUG': '1'})
            try:
                self.assertTrue(process.stdout.readline().startswith('LISTEN '))
                with socket.socket(socket.AF_UNIX) as peer:
                    peer.settimeout(20)
                    peer.connect(path)
                    result = operation(peer)
                    peer.sendall(b'Q')
                stdout, stderr = process.communicate(timeout=20)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                return result, stderr
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
                process.stderr.close()

    def get_frame(self, peer):
        header = receive(peer, 3)
        return header[0:1], receive(peer, struct.unpack('<H', header[1:])[0])

    def negotiate(self, peer):
        peer.sendall(b'V')
        self.assertEqual(self.get_frame(peer), (b'v', b'\x01'))

    def demand(self, peer, count, microseconds):
        peer.sendall(b'r' + struct.pack('<IQ', count, microseconds))
        result = b''
        while True:
            kind, data = self.get_frame(peer)
            if kind == b't':
                return result, data
            self.assertEqual(kind, b'd')
            result += data

    def test_empty_api_100ms_expires_after_exact_two_million_cycles(self):
        def operation(peer):
            self.negotiate(peer)
            return self.demand(peer, 1, 100000)
        result, log = self.server(operation)
        self.assertEqual(result, (b'', b'\x01'))
        start = re.search(r'READ start=(\d+) deadline=(\d+) count=1 clock_mhz=20', log)
        end = re.search(r'READ expired cycle=(\d+) deadline=(\d+) remaining=1', log)
        self.assertIsNotNone(start, log)
        self.assertIsNotNone(end, log)
        self.assertEqual(int(start[2]) - int(start[1]), 2000000)
        self.assertEqual(int(end[1]), int(start[2]))
        self.assertEqual(int(end[2]), int(start[2]))

    def test_reset_pulse_counts_toward_pending_deadline(self):
        def operation(peer):
            self.negotiate(peer)
            # Queue R with the demand so its 32 reset clocks cover deadline20.
            peer.sendall(b'r' + struct.pack('<IQ', 1, 1) + b'R')
            first = self.get_frame(peer)
            second = self.demand(peer, 1, 1)
            return first, second
        result, log = self.server(operation)
        self.assertEqual(result, ((b't', b'\x01'), (b'', b'\x01')))
        starts = re.findall(r'READ start=(\d+) deadline=(\d+) count=1 clock_mhz=20', log)
        ends = re.findall(r'READ expired cycle=(\d+) deadline=(\d+) remaining=1', log)
        self.assertEqual(len(starts), 2, log)
        self.assertEqual(len(ends), 2, log)
        for start, end in zip(starts, ends):
            begin, deadline = map(int, start)
            expired, reported_deadline = map(int, end)
            self.assertEqual(deadline - begin, 20)
            self.assertEqual(expired, deadline)
            self.assertEqual(reported_deadline, deadline)
        self.assertGreater(int(starts[1][0]), int(starts[0][0]))

    def test_nominal_clock_conversion_and_fragmented_request(self):
        for mhz in (1, 20):
            with self.subTest(clock_mhz=mhz):
                def operation(peer):
                    self.negotiate(peer)
                    wire = b'r' + struct.pack('<IQ', 1, 1000)
                    peer.sendall(wire[:6])
                    peer.settimeout(.01)
                    with self.assertRaises(socket.timeout):
                        peer.recv(1)  # No read starts until the request is complete.
                    peer.settimeout(20)
                    peer.sendall(wire[6:])
                    return self.get_frame(peer)
                result, log = self.server(operation, mhz)
                self.assertEqual(result, (b't', b'\x01'))
                start = re.search(r'READ start=(\d+) deadline=(\d+)', log)
                self.assertIsNotNone(start, log)
                self.assertEqual(int(start[2]) - int(start[1]), 1000 * mhz)

    def boot_stream(self):
        sys.path.insert(0, str(ROOT/'tools'))
        from tpasm import assemble
        blob, _ = assemble('ldc 0x80000e00\ngajw\nldc 0x80000000\n'
                           'ldc 0x11223344\noutword\nstopp\n')
        return bytes([len(blob)]) + blob

    def test_output_excess_stays_for_next_read_and_peek_is_nonconsuming(self):
        def operation(peer):
            self.negotiate(peer)
            stream = self.boot_stream()
            peer.sendall(frame(b'D', stream))
            first = self.demand(peer, 2, 100000)
            # Completing Count=2 need not coincide with capture of byte 3.
            # Bound the host readiness poll, then prove both peeks preserve it.
            limit = time.monotonic() + 2
            while True:
                peer.sendall(b'P')
                peek = self.get_frame(peer)
                self.assertEqual(peek[0], b'p')
                if peek[1] == b'\x01':
                    break
                self.assertEqual(peek[1], b'\0')
                self.assertLess(time.monotonic(), limit, 'remaining byte never ready')
                time.sleep(.001)
            peer.sendall(b'P')
            second_peek = self.get_frame(peer)
            second = self.demand(peer, 2, 100000)
            return first, peek, second_peek, second
        result, _ = self.server(operation)
        self.assertEqual(result, ((bytes.fromhex('4433'), b'\0'),
                                 (b'p', b'\x01'), (b'p', b'\x01'),
                                 (bytes.fromhex('2211'), b'\0')))

    def test_legacy_raw_socket_client_still_receives_streamed_bytes(self):
        def operation(peer):
            peer.sendall(frame(b'D', self.boot_stream()))
            output = b''
            while len(output) < 4:
                kind, data = self.get_frame(peer)
                self.assertEqual(kind, b'd')
                output += data
            return output
        result, _ = self.server(operation)
        self.assertEqual(result, bytes.fromhex('44332211'))
