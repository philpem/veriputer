"""Reject incomplete, mixed-image and ambiguous board timing captures."""
import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location('benchmark_tn27',
    Path(__file__).resolve().parents[1] / 'scripts/benchmark_tn27.py')
BENCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCH)


class TestTn27Capture(unittest.TestCase):
    def setUp(self):
        self.manifest = dict(iterations=1000, variants={
            'hardware/checked': dict(files={'dhry.btl': 'verified-image'})})
        self.sample = dict(variant='checked', binary_sha256='verified-image',
            board='A5000 test fixture', processor='T805', clock_mhz=20,
            external_memory='documented test setting', capture_method='post-run RAM read',
            body_us=120000, null_us=2000, checks=BENCH.EXPECTED.copy())

    def test_rate_uses_timer_not_assumed_clock(self):
        result = BENCH.hardware_result(self.sample, self.manifest)
        self.assertEqual(result['net_us'], 118000)
        self.assertAlmostEqual(result['dhrystones_per_s'], 1000e6 / 118000)
        self.sample['clock_mhz'] = 30
        self.assertEqual(BENCH.hardware_result(self.sample, self.manifest)['net_us'], 118000)

    def test_wrong_or_incomplete_result_is_rejected(self):
        for key, value in [('checks', []), ('binary_sha256', 'another-image'),
                           ('board', ''), ('external_memory', ''),
                           ('body_us', 1999), ('body_us', 2**31), ('null_us', -1)]:
            with self.subTest(key=key, value=value):
                sample = dict(self.sample, **{key: value})
                with self.assertRaises(ValueError):
                    BENCH.hardware_result(sample, self.manifest)
