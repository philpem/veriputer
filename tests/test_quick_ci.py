"""Required quick coverage may defer cache construction, never test failures."""
import hashlib
import itertools
import json
from pathlib import Path
import tempfile
import unittest

from scripts import quick_ci


class QuickRouting(unittest.TestCase):
    def evidence(self, directory, deferred=False):
        selection = dict(head='head', base='base', tests=['tests.test_fixture'],
                         programs=['asm/smoke.asm'], broad_trace=False)
        workload = {key: selection[key] for key in ('tests', 'programs', 'broad_trace')}
        selection['selection_sha256'] = hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest()
        result = dict(selection, passed=not deferred, deferred=deferred,
                      cache_misses=[dict(key='key', root='/repo')] if deferred else [],
                      failures=0, errors=int(deferred), skipped=0, unexpected_successes=0)
        (directory / 'selection.json').write_text(json.dumps(selection))
        (directory / 'results.json').write_text(json.dumps(result))
        return result

    def test_only_verified_success_or_explicit_miss_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.evidence(directory)
            self.assertEqual(quick_ci.route(directory, 0, 'head'), 'complete')
            self.evidence(directory, deferred=True)
            self.assertEqual(quick_ci.route(directory, 75, 'head'), 'deferred')
            for status in (0, 1, 2, 124, 137):
                with self.subTest(status=status), self.assertRaises(ValueError):
                    quick_ci.route(directory, status, 'head')

    def test_missing_mismatched_and_semantically_failed_evidence_cannot_defer(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with self.assertRaises(FileNotFoundError):
                quick_ci.route(directory, 75, 'head')
            baseline = self.evidence(directory, deferred=True)
            for key, changed in (('head', 'different'), ('selection_sha256', 'bad'),
                                 ('passed', True), ('failures', 1), ('errors', 2),
                                 ('skipped', 1), ('cache_misses', []), ('deferred', False),
                                 ('unexpected_successes', 1)):
                result = dict(baseline, **{key: changed})
                (directory / 'results.json').write_text(json.dumps(result))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    quick_ci.route(directory, 75, 'head')

    def test_required_check_accepts_only_the_two_completed_coverage_paths(self):
        for warm, route, cold, cold_route in itertools.product(
                ('success', 'failure', 'cancelled', 'skipped'), ('complete', 'deferred', ''),
                ('success', 'failure', 'cancelled', 'skipped'), ('complete', 'deferred', '')):
            expected = ((warm, route, cold, cold_route) in
                        (('success', 'complete', 'skipped', ''),
                         ('success', 'deferred', 'success', 'complete')))
            self.assertEqual(quick_ci.accepted(warm, route, cold, cold_route), expected)
