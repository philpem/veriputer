"""Protect user configuration and pinned external-tool installation boundaries."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import configure_hindsight, setup_occam


class MaintenanceSetup(unittest.TestCase):
    def test_memory_mapping_preserves_connection_and_other_projects(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'config.json'
            original = {'apiUrl': 'https://memory.example', 'apiToken': 'test-only',
                        'mapPathToBank': {'/other/project': 'other-bank'}}
            path.write_text(json.dumps(original))
            configure_hindsight.configure(path, root / 'checkout')
            actual = json.loads(path.read_text())
            self.assertEqual(actual['apiUrl'], original['apiUrl'])
            self.assertEqual(actual['apiToken'], original['apiToken'])
            self.assertEqual(actual['mapPathToBank']['/other/project'], 'other-bank')
            self.assertEqual(actual['mapPathToBank'][str(root / 'checkout')],
                             'projects::transputer::veriputer')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_invalid_memory_configuration_is_left_intact(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text('{"mapPathToBank": []}')
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                configure_hindsight.configure(path, Path(directory))
            self.assertEqual(path.read_bytes(), before)

    def test_bad_download_never_becomes_an_installed_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 't4lnx64'
            with patch.object(setup_occam.urllib.request, 'urlopen', return_value=io.BytesIO(b'wrong download')):
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    setup_occam.download('t4lnx64', target)
            self.assertFalse(target.exists())

    def test_archive_path_escape_is_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'bad.tar.gz'
            with tarfile.open(archive, 'w:gz') as packed:
                member = tarfile.TarInfo('d7205/../../outside')
                member.size = 1
                packed.addfile(member, io.BytesIO(b'x'))
            with self.assertRaises(ValueError):
                setup_occam.unpack(archive, root / 'extract')
            self.assertFalse((root / 'outside').exists())

    def test_existing_toolchain_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory) / 'd7205'
            existing.mkdir()
            marker = existing / 'keep'
            marker.write_text('user toolchain')
            with patch.object(setup_occam, 'download', side_effect=AssertionError('must not download')):
                with self.assertRaisesRegex(ValueError, 'already exist'):
                    setup_occam.install(Path(directory))
            self.assertEqual(marker.read_text(), 'user toolchain')
