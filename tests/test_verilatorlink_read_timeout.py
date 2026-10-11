"""ReadLink wait override with original socket frames; no simulated core.

"""
import ctypes
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('gcc'), 'gcc required')
class TestReadLinkTimeout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='readlink-timeout-')
        cls.addClassCleanup(cls.directory.cleanup)
        library = Path(cls.directory.name)/'transport.so'
        source = ROOT/'tb/verilatorlink.c'
        build = subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-o', str(library),
            str(source), '-I'+str(ROOT/'third_party/INMOS-ispy')],
            capture_output=True, text=True)
        if build.returncode:
            raise RuntimeError(build.stdout + build.stderr)
        cls.link = ctypes.CDLL(str(library))
        cls.link.OpenLink.argtypes = [ctypes.c_char_p]
        cls.link.OpenLink.restype = ctypes.c_int
        cls.link.CloseLink.argtypes = [ctypes.c_int]
        cls.link.ReadLink.argtypes = [ctypes.c_int, ctypes.c_void_p,
                                     ctypes.c_uint, ctypes.c_int]
        cls.link.ReadLink.restype = ctypes.c_int

    def delayed_read(self, override):
        with tempfile.TemporaryDirectory(prefix='readlink-socket-') as tmp:
            path = str(Path(tmp)/'host.sock')
            errors = []
            ready = threading.Event()
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(path)
                server.listen(1)
                def send_later():
                    try:
                        with server.accept()[0] as peer:
                            ready.set()
                            time.sleep(0.2)
                            try:
                                peer.sendall(b'd\x01\x00\xa5')
                            except BrokenPipeError:
                                pass  # Expected after the short ReadLink timeout.
                    except BaseException as error:
                        errors.append(error)
                sender = threading.Thread(target=send_later)
                sender.start()
                env = {'T425_READ_TIMEOUT_MS': override} if override is not None else {}
                with mock.patch.dict(os.environ, env):
                    if override is None:
                        os.environ.pop('T425_READ_TIMEOUT_MS', None)
                    fd = self.link.OpenLink(os.fsencode(path))
                    self.assertGreaterEqual(fd, 0)
                    try:
                        self.assertTrue(ready.wait(1))
                        data = ctypes.create_string_buffer(1)
                        # LINK API timeout 1 means 100ms, shorter than sender delay.
                        count = self.link.ReadLink(fd, data, 1, 1)
                    finally:
                        self.link.CloseLink(fd)
                sender.join(2)
                self.assertFalse(sender.is_alive())
                self.assertEqual(errors, [])
                return count, data.raw

    def test_default_short_wait_and_opt_in_long_wait(self):
        self.assertLess(self.delayed_read(None)[0], 0)
        self.assertEqual(self.delayed_read('1000'), (1, b'\xa5'))

    def test_invalid_overrides_preserve_api_timeout(self):
        for value in ('', '0', '-1', 'garbage', '1000ms', ' 1000', '+1000',
                      '2147483648', '999999999999999999999999999999'):
            with self.subTest(value=value):
                self.assertLess(self.delayed_read(value)[0], 0)
