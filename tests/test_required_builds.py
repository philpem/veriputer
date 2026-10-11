"""Installed tools failing to build must fail the regression gate."""
import subprocess
import unittest
from unittest.mock import patch

from tests import test_occam_btl, test_throughput


class TestRequiredBuilds(unittest.TestCase):
    def test_rtl_build_failure_is_an_error(self):
        failed = subprocess.CompletedProcess([], 1, 'build output', 'build error')
        with patch.object(test_throughput.subprocess, 'run', return_value=failed):
            with self.assertRaisesRegex(RuntimeError, 't425_top build failed'):
                test_throughput.TestThroughput.setUpClass()

    def test_occam_build_failure_is_an_error(self):
        with patch.object(test_occam_btl, 'build_btl', return_value=None):
            for name in ('TestOccamBtlEndToEnd', 'TestOccamBtlVsEmulator'):
                cls = getattr(test_occam_btl, name)
                with self.subTest(test_class=name):
                    with self.assertRaisesRegex(RuntimeError, 'build_occam.sh'):
                        cls.setUpClass()
