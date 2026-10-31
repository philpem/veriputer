"""Package archives retain authenticated provenance without invoking APT."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest import mock

from scripts import setup_hdl_tools as setup

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / '.github/actions/setup-hdl-tools/action.yml'


class TestSetupHdlTools(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='hdl-setup-unit-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.archives = self.root / 'archives with spaces'
        self.archives.mkdir()
        self.report = self.root / 'report.json'
        self.archive = self.archives / 'verilator_5.020-1_amd64.deb'
        self.good = b'authenticated archive bytes'
        self.good_hash = hashlib.sha256(self.good).hexdigest()
        self.metadata = subprocess.CompletedProcess([], 0, 'Package: verilator\nVersion: 5.020-1\nArchitecture: amd64\nSHA256: ' + self.good_hash + '\n', '')
        self.calls = []
        self.updated = False
        self.install_error = False

    def command(self, command, **options):
        self.calls.append((command, options))
        if command[:3] == ['sudo', 'apt-get', 'update']:
            self.updated = True
        elif command[:2] == ['apt-cache', 'show']:
            self.assertTrue(self.updated, 'Metadata must be refreshed before archive verification')
            return self.metadata
        else:
            self.assertEqual(command[:3], ['sudo', 'apt-get', '-y'])
            self.assertTrue(self.updated)
            self.assertIn('Dir::Cache::archives=' + str(self.archives), command)
            self.assertIn('APT::Keep-Downloaded-Packages=true', command)
            self.assertEqual(command[-4:], ['install', 'verilator', 'yosys', 'iverilog'])
            self.assertNotIn('--no-install-recommends', command)
            self.assertNotIn('--allow-unauthenticated', command)
            if self.install_error:
                raise subprocess.CalledProcessError(42, command)
            self.archive.write_bytes(self.good)
        return subprocess.CompletedProcess(command, 0, '', '')

    def provision(self):
        with mock.patch.object(setup.subprocess, 'run', side_effect=self.command), \
             mock.patch.object(setup, 'identify', return_value=({'fingerprint': 'installed'}, {}, [])):
            return setup.provision(self.archives, self.report)

    def test_cold_and_valid_cached_install_preserve_normal_package_contract(self):
        for cached in (False, True):
            with self.subTest(cached=cached):
                self.calls.clear()
                self.updated = False
                if cached:
                    self.archive.write_bytes(self.good)
                report = self.provision()
                self.assertTrue(report['success'])
                self.assertEqual(report['packages'], ['verilator', 'yosys', 'iverilog'])
                self.assertEqual(report['archives_before'], {self.archive.name: self.good_hash} if cached else {})
                self.assertEqual(report['archives_after'], {self.archive.name: self.good_hash})
                self.assertEqual(report['removed_archives'], [])
                self.assertEqual(self.calls[0][0], ['sudo', 'apt-get', 'update', '-o', 'APT::Update::Error-Mode=any'])
                self.assertEqual(len(self.calls), 3 if cached else 2)
                self.assertTrue(self.calls[-1][1]['check'])
                self.assertEqual(json.loads(self.report.read_text()), report)

    def test_same_length_corruption_is_removed_before_install_and_replaced(self):
        corrupted = b'X' + self.good[1:]
        self.assertEqual(len(corrupted), len(self.good))
        self.archive.write_bytes(corrupted)
        original = self.command
        def command(words, **options):
            if words[:3] == ['sudo', 'apt-get', '-y']:
                self.assertFalse(self.archive.exists())
            return original(words, **options)
        with mock.patch.object(setup.subprocess, 'run', side_effect=command), \
             mock.patch.object(setup, 'identify', return_value=({}, {}, [])):
            report = setup.provision(self.archives, self.report)
        self.assertEqual(report['archives_after'][self.archive.name], self.good_hash)
        self.assertEqual(len(report['removed_archives']), 1)

    def test_older_indexed_version_is_accepted_and_missing_package_is_removed(self):
        self.archive.write_bytes(self.good)
        self.metadata = subprocess.CompletedProcess([], 0, 'Package: verilator\nVersion: 5.021-1\nArchitecture: amd64\nSHA256: ' + 'a' * 64 + '\n\nPackage: verilator\nVersion: 5.020-1\nArchitecture: amd64\nSHA256: ' + self.good_hash + '\n', '')
        self.assertEqual(self.provision()['removed_archives'], [])
        self.metadata = subprocess.CompletedProcess([], 100, '', 'N: Unable to locate package verilator\nE: No packages found\n')
        self.assertEqual(len(self.provision()['removed_archives']), 1)

    def test_indexed_bytes_under_wrong_version_or_architecture_filename_are_removed(self):
        self.archive.write_bytes(self.good)
        for version, architecture in (('5.019-1', 'amd64'), ('5.020-1', 'arm64')):
            with self.subTest(version=version, architecture=architecture):
                self.archive.write_bytes(self.good)
                self.metadata = subprocess.CompletedProcess([], 0,
                    'Package: verilator\nVersion: ' + version + '\nArchitecture: ' + architecture +
                    '\nSHA256: ' + self.good_hash + '\n', '')
                report = self.provision()
                self.assertEqual(len(report['removed_archives']), 1)

    def test_epoch_in_archive_filename_is_decoded_for_exact_metadata_match(self):
        archive = self.archives / 'verilator_1%3a5.020-1_amd64.deb'
        archive.write_bytes(self.good)
        metadata = 'Package: verilator\nVersion: 1:5.020-1\nArchitecture: amd64\nSHA256: ' + self.good_hash + '\n'
        with mock.patch.object(setup.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, metadata, '')):
            self.assertEqual(setup.verify_archives(self.archives), [])
        self.assertEqual(archive.read_bytes(), self.good)

    def test_batch_query_retains_valid_metadata_and_removes_unknown_or_wrong_identity(self):
        self.archive.write_bytes(self.good)
        unknown = self.archives / 'obsolete_1_amd64.deb'
        unknown.write_bytes(self.good)
        wrong = self.archives / 'yosys_2_amd64.deb'
        wrong.write_bytes(self.good)
        metadata = self.metadata.stdout + '\nPackage: yosys\nVersion: 1\nArchitecture: amd64\nSHA256: ' + self.good_hash + '\n'
        result = subprocess.CompletedProcess([], 100, metadata,
                                             'N: Unable to locate package obsolete\nE: No packages found\n')
        with mock.patch.object(setup.subprocess, 'run', return_value=result) as query:
            removed = setup.verify_archives(self.archives)
        query.assert_called_once_with(['apt-cache', 'show', 'obsolete', 'verilator', 'yosys'],
                                      capture_output=True, text=True)
        self.assertEqual({item['file'] for item in removed}, {unknown.name, wrong.name})
        self.assertEqual(self.archive.read_bytes(), self.good)
        result.stderr += 'E: Package cache is corrupt\n'
        with mock.patch.object(setup.subprocess, 'run', return_value=result):
            with self.assertRaises(subprocess.CalledProcessError):
                setup.verify_archives(self.archives)
        self.assertTrue(self.archive.exists())

    def test_query_errors_fail_before_install_and_failure_report_survives(self):
        self.archive.write_bytes(self.good)
        for code, error in ((100, 'E: Package cache is corrupt\n'), (1, 'E: No packages found\n')):
            with self.subTest(code=code, error=error):
                self.calls.clear()
                self.metadata = subprocess.CompletedProcess([], code, '', error)
                with self.assertRaises(subprocess.CalledProcessError):
                    self.provision()
                self.assertEqual(len(self.calls), 2)
                self.assertTrue(self.archive.exists())
                report = json.loads(self.report.read_text())
                self.assertFalse(report['success'])
                self.assertEqual(report['phase'], 'verify')

    def test_update_and_install_failures_propagate_without_weaker_retry(self):
        with mock.patch.object(setup.subprocess, 'run', side_effect=subprocess.CalledProcessError(7, ['apt-get'])), \
             mock.patch.object(setup, 'identify') as identify:
            with self.assertRaises(subprocess.CalledProcessError):
                setup.provision(self.archives, self.report)
            identify.assert_not_called()
        self.assertFalse(json.loads(self.report.read_text())['success'])
        self.calls.clear()
        self.install_error = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.provision()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(json.loads(self.report.read_text())['phase'], 'install')

    def test_symlink_and_malformed_names_are_not_queried_or_followed(self):
        outside = self.root / 'outside'
        outside.write_text('private')
        (self.archives / 'bad.deb').write_text('invalid name')
        link = self.archives / 'yosys_1_amd64.deb'
        link.symlink_to(outside)
        with mock.patch.object(setup, 'indexed_hashes') as lookup:
            removed = setup.verify_archives(self.archives)
        lookup.assert_not_called()
        self.assertEqual(len(removed), 2)
        self.assertEqual(outside.read_text(), 'private')
        self.assertFalse(link.exists())

    def test_identity_records_actual_tool_binary_bytes_and_dpkg_versions(self):
        binary = self.root / 'tool'
        binary.write_bytes(b'installed tool')
        def run(command, **options):
            output = ('verilator\t5.020-1\tamd64\tinstalled\nold\t1\tamd64\tconfig-files\n'
                      if command[0] == 'dpkg-query' else command[0] + ' actual version\n')
            # vvp reports its version on stderr, unlike the other tools.
            return subprocess.CompletedProcess(command, 0,
                                               '' if command[0] == 'vvp' else output,
                                               output if command[0] == 'vvp' else '')
        with mock.patch.object(setup.verilator_cache, 'toolchain', return_value={'exact': 'fingerprint'}), \
             mock.patch.object(setup.shutil, 'which', return_value=str(binary)), \
             mock.patch.object(setup.subprocess, 'run', side_effect=run):
            identity, tools, packages = setup.identify()
        self.assertEqual(identity, {'exact': 'fingerprint'})
        self.assertEqual(set(tools), {'verilator', 'yosys', 'iverilog', 'vvp', 'g++', 'make'})
        self.assertEqual(tools['vvp']['version'], 'vvp actual version\n')
        self.assertTrue(all(value['sha256'] == hashlib.sha256(binary.read_bytes()).hexdigest()
                            for value in tools.values()))
        self.assertEqual(packages, [{'name': 'verilator', 'version': '5.020-1', 'architecture': 'amd64'}])


class TestSetupActionIdentity(unittest.TestCase):
    def identity_command(self):
        action = ACTION.read_text()
        block = action.split('      run: |\n', 1)[1].split('    - name:', 1)[0]
        return textwrap.dedent(block)

    def execute(self, directory, *, script_suffix=b'', **changes):
        workspace = directory / 'workspace with spaces'
        action = workspace / '.github/actions/setup-hdl-tools'
        action.mkdir(parents=True)
        (workspace / 'scripts').mkdir()
        (action / 'action.yml').write_bytes(ACTION.read_bytes())
        (workspace / 'scripts/setup_hdl_tools.py').write_bytes((ROOT / 'scripts/setup_hdl_tools.py').read_bytes() + script_suffix)
        output = directory / 'output'
        environment = dict(os.environ, CACHE_MODE='normal', CACHE_GENERATION='', EXPECTED_CACHE_KEY='',
                           RUNNER_OS='Linux', ImageOS='ubuntu24',
                           ImageVersion='20261012.1.0', RUNNER_ARCH='X64',
                           GITHUB_ACTION_PATH=str(action), GITHUB_WORKSPACE=str(workspace),
                           RUNNER_TEMP=str(directory / 'runtime temp'), GITHUB_OUTPUT=str(output))
        environment.update(changes)
        process = subprocess.run(['/bin/bash', '-c', self.identity_command()], env=environment,
                                 capture_output=True, text=True)
        values = dict(line.split('=', 1) for line in output.read_text().splitlines()) if output.exists() else {}
        return process, values

    def test_actual_action_key_is_portable_and_image_arch_and_mode_guarded(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            one, a = self.execute(root / 'a')
            two, b = self.execute(root / 'b')
            three, c = self.execute(root / 'c', RUNNER_ARCH='ARM64')
            self.assertEqual((one.returncode, two.returncode, three.returncode), (0, 0, 0))
            self.assertEqual(a['cache-key'], b['cache-key'])
            self.assertNotEqual(a['cache-key'], c['cache-key'])
            changed, changed_key = self.execute(root / 'changed', script_suffix=b'\n# changed installer\n')
            self.assertEqual(changed.returncode, 0)
            self.assertNotEqual(a['cache-key'], changed_key['cache-key'])
            restored, restored_key = self.execute(root / 'restored', CACHE_MODE='restored')
            self.assertEqual(restored.returncode, 0)
            self.assertEqual(a['cache-key'], restored_key['cache-key'])
            self.assertRegex(a['cache-key'], r'^t425-apt-v1-Linux-ubuntu24-20261012\.1\.0-X64-\d{4}-\d{2}-[0-9a-f]{64}$')
            for changes in ({'ImageVersion': ''}, {'CACHE_MODE': 'unsupported'}):
                process, values = self.execute(root / ('bad' + str(len(changes))+str(changes)), **changes)
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(values, {})

    def test_actual_action_generation_and_expected_key_bind_the_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cold, cold_values = self.execute(root / 'cold', CACHE_MODE='cold', CACHE_GENERATION='run-123-1')
            self.assertEqual(cold.returncode, 0, cold.stderr)
            key = cold_values['cache-key']
            warm, warm_values = self.execute(root / 'warm', CACHE_MODE='restored',
                                            CACHE_GENERATION='run-123-1', EXPECTED_CACHE_KEY=key)
            self.assertEqual(warm.returncode, 0, warm.stderr)
            self.assertEqual(warm_values['cache-key'], key)
            other, other_values = self.execute(root / 'other', CACHE_GENERATION='run-123-2')
            self.assertEqual(other.returncode, 0, other.stderr)
            self.assertNotEqual(other_values['cache-key'], key)
            for index, changes in enumerate(({'CACHE_GENERATION': 'run-123-2'},
                                              {'CACHE_GENERATION': 'run-123-1', 'RUNNER_ARCH': 'ARM64'},
                                              {'CACHE_GENERATION': 'invalid/generation'},
                                              {'CACHE_GENERATION': 'bad\noutput=value'})):
                failed, values = self.execute(root / ('failed-' + str(index)),
                                              EXPECTED_CACHE_KEY=key, **changes)
                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(values, {})
                self.assertFalse((root / ('failed-' + str(index)) / 'runtime temp').exists())

    def test_action_only_archives_debs_and_requires_exact_restored_hit(self):
        action = ACTION.read_text()
        self.assertEqual(action.count('path: ${{ steps.identity.outputs.archive-dir }}/*.deb'), 2)
        self.assertNotIn('restore-keys:', action)
        self.assertIn("fail-on-cache-miss: ${{ inputs.cache-mode == 'restored' }}", action)
        self.assertIn("if: ${{ success() && steps.restore.outputs.cache-hit != 'true' }}", action)


if __name__ == '__main__':
    unittest.main()
