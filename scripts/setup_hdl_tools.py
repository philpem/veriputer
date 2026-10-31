#!/usr/bin/env python3
"""Install the normal HDL package set, reusing authenticated package archives."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import verilator_cache

PACKAGES = ('verilator', 'yosys', 'iverilog')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(directory):
    return {path.name: digest(path) if path.is_file() and not path.is_symlink() else None
            for path in sorted(directory.glob('*.deb'))}


def indexed_hashes(packages):
    """Query metadata refreshed/authenticated by the preceding APT update."""
    command = ['apt-cache', 'show', *packages]
    process = subprocess.run(command, capture_output=True, text=True)
    if process.returncode:
        lines = [line.strip() for line in process.stderr.splitlines() if line.strip()]
        missing_lines = {'N: Unable to locate package ' + package for package in packages}
        missing = (process.returncode == 100 and bool(lines) and
                   all(line == 'E: No packages found' or line in missing_lines for line in lines))
        if not missing:
            raise subprocess.CalledProcessError(process.returncode, command,
                                                output=process.stdout, stderr=process.stderr)
    hashes = {}
    for stanza in re.split(r'\n\s*\n', process.stdout.strip()):
        fields = {}
        for line in stanza.splitlines():
            if line[:1].isspace():
                continue
            name, separator, value = line.partition(':')
            if separator:
                fields[name] = value.strip()
        if (fields.get('Package') in packages and fields.get('Version') and
                fields.get('Architecture') and re.fullmatch(r'[0-9a-f]{64}', fields.get('SHA256', ''))):
            identity = (fields['Package'], fields['Version'], fields['Architecture'])
            hashes.setdefault(identity, set()).add(fields['SHA256'])
    return hashes


def verify_archives(directory):
    """Discard archives whose bytes lack a current authenticated index hash."""
    candidates, removed = [], []
    for path in sorted(directory.glob('*.deb')):
        if path.is_symlink():
            path.unlink()
            removed.append({'file': path.name, 'reason': 'symlink'})
            continue
        if not path.is_file():
            raise ValueError('APT archive must be a regular file: ' + str(path))
        match = re.fullmatch(r'([a-z0-9][a-z0-9+.-]*)_([^/_]+)_([a-z0-9-]+)\.deb', path.name)
        if not match:
            reason = 'invalid archive filename'
        else:
            candidates.append((path, (match[1], unquote(match[2]), match[3])))
            continue
        if reason:
            path.unlink()
            removed.append({'file': path.name, 'reason': reason})
    if candidates:
        known = indexed_hashes(sorted({identity[0] for _, identity in candidates}))
        for path, identity in candidates:
            if digest(path) not in known.get(identity, set()):
                path.unlink()
                removed.append({'file': path.name,
                                'reason': 'not matching current package/version/architecture metadata'})
    return removed


def checked(command, *, capture=False):
    return subprocess.run(command, check=True, text=True, capture_output=capture)


def identify():
    toolchain = verilator_cache.toolchain()
    tools = {}
    for name, command in (('verilator', ['verilator', '-V']), ('yosys', ['yosys', '-V']),
                          ('iverilog', ['iverilog', '-V']), ('vvp', ['vvp', '-V']),
                          ('g++', ['g++', '--version']), ('make', ['make', '--version'])):
        path = shutil.which(name)
        if not path:
            raise RuntimeError('Installed tool unavailable: ' + name)
        process = checked(command, capture=True)
        output = process.stdout + process.stderr
        tools[name] = {'path': str(Path(path).resolve()), 'sha256': digest(Path(path)),
                       'version': output}
    packages = checked(['dpkg-query', '-W',
                        '-f=${binary:Package}\t${Version}\t${Architecture}\t${db:Status-Status}\n'],
                       capture=True).stdout
    installed = []
    for line in packages.splitlines():
        name, version, architecture, status = line.split('\t')
        if status == 'installed':
            installed.append({'name': name, 'version': version, 'architecture': architecture})
    return toolchain, tools, installed


def provision(directory, report_path):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o755)
    report = {'schema': 1, 'packages': list(PACKAGES), 'success': False,
              'archives_before': inventory(directory), 'timings': {},
              'runner': {key: os.environ.get(key) for key in
                         ('ImageOS', 'ImageVersion', 'RUNNER_OS', 'RUNNER_ARCH')}}
    started = time.monotonic()

    def phase(name, operation):
        report['phase'] = name
        begin = time.monotonic()
        try:
            return operation()
        finally:
            report['timings'][name] = time.monotonic() - begin

    try:
        # Fail on any index-acquisition error: verification must not silently
        # rely on stale indexes after a partially successful network update.
        phase('update', lambda: checked(['sudo', 'apt-get', 'update',
                                        '-o', 'APT::Update::Error-Mode=any']))
        report['removed_archives'] = phase('verify', lambda: verify_archives(directory))
        phase('install', lambda: checked([
            'sudo', 'apt-get', '-y', '-o', 'Dir::Cache::archives=' + str(directory),
            '-o', 'APT::Keep-Downloaded-Packages=true', 'install', *PACKAGES]))
        report['toolchain'], report['tools'], report['installed_packages'] = phase('identify', identify)
        report['success'] = True
        report['phase'] = 'complete'
        return report
    finally:
        report['archives_after'] = inventory(directory)
        report['timings']['total'] = time.monotonic() - started
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-dir', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    provision(args.archive_dir, args.report)


if __name__ == '__main__':
    main()
