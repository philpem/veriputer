"""Installed tools failing to build must fail the regression gate."""
import unittest
from unittest.mock import patch

from tests import test_occam_btl, test_throughput


class TestRequiredBuilds(unittest.TestCase):
    def test_rtl_build_failure_is_an_error(self):
        with patch.object(test_throughput, 'build',
                          side_effect=RuntimeError('cpu_link_boot build failed')) as build:
            with self.assertRaisesRegex(RuntimeError, 'cpu_link_boot build failed'):
                test_throughput.TestThroughput.setUpClass()
        build.assert_called_once_with('cpu_link_boot')

    def test_occam_build_failure_is_an_error(self):
        with patch.object(test_occam_btl, 'build_btl', return_value=None):
            for name in ('TestOccamBtlEndToEnd', 'TestOccamBtlVsEmulator'):
                cls = getattr(test_occam_btl, name)
                with self.subTest(test_class=name):
                    with self.assertRaisesRegex(RuntimeError, 'build_occam.sh'):
                        cls.setUpClass()
