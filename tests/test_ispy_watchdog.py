"""Discovery watchdog separates slow clock progress from a stalled process."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.test_ispy_topologies import _progress_cycle, _wait_for_check


class TestIspyWatchdog(unittest.TestCase):
    def test_partial_heartbeat_is_not_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.txt'
            self.assertEqual(_progress_cycle(path), -1)
            path.write_text('32\n65536\n131')
            self.assertEqual(_progress_cycle(path), 65536)
            path.write_text('32\n65536\n131072\n')
            self.assertEqual(_progress_cycle(path), 131072)

    def run_client(self, cycles, finish=False):
        # Each failed communicate consumes one host second. A slow run can
        # exceed the entire watchdog many times while its RTL clock advances.
        now = [0]
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.txt'
            path.write_text('32\n')

            class Client:
                def communicate(self, timeout):
                    calls.append(timeout)
                    now[0] += timeout
                    if cycles:
                        with path.open('a') as stream:
                            stream.write(str(cycles.pop(0)) + '\n')
                    elif finish:
                        return 'complete discovery map', None
                    raise subprocess.TimeoutExpired('check', timeout, output='partial map')

            with patch('tests.test_ispy_topologies.time.monotonic', side_effect=lambda: now[0]):
                try:
                    result = _wait_for_check(Client(), path, stall_seconds=3)
                except subprocess.TimeoutExpired as error:
                    return now[0], calls, error
            return now[0], calls, result

    def test_slow_but_advancing_run_completes(self):
        elapsed, _, result = self.run_client(list(range(64, 640, 64)), finish=True)
        self.assertGreater(elapsed, 3)
        self.assertEqual(result, ('complete discovery map', None))

    def test_no_progress_expires_and_preserves_output(self):
        elapsed, _, result = self.run_client([])
        self.assertEqual(elapsed, 3)
        self.assertIsInstance(result, subprocess.TimeoutExpired)
        self.assertEqual(result.output, 'partial map')

    def test_repeated_or_decreasing_cycles_do_not_renew_watchdog(self):
        elapsed, _, result = self.run_client([32, 31, 32, 32])
        self.assertEqual(elapsed, 3)
        self.assertIsInstance(result, subprocess.TimeoutExpired)

    def test_progress_then_stall_still_expires(self):
        elapsed, _, result = self.run_client([65536, 131072])
        self.assertEqual(elapsed, 5)
        self.assertIsInstance(result, subprocess.TimeoutExpired)
