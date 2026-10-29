#!/usr/bin/env python3
"""Install a pinned Linux x86-64 t4/D7205A toolchain outside the checkout."""
import argparse
import hashlib
from pathlib import Path
import platform
import shlex
import shutil
import tarfile
import tempfile
import urllib.request

REVISION = '2f1bade58941c8e8f810a260d933b77714288bae'
BASE = f'https://raw.githubusercontent.com/pahihu/t4/{REVISION}'
DOWNLOADS = {
    't4lnx64': ('bin/t4lnx64', 'a67e88952b66a202e592acf95a0aca431902bd40d483213ecbda80c35c86ab2a'),
    'd7205a.tar.gz': ('itools/d7205/d7205a.tar.gz', '6bc0ac126b0a3014ef310b2662bc5db333c7ba1c69e699c46d213baa8bfe31b7'),
}


def download(name, destination):
    relative, expected = DOWNLOADS[name]
    with urllib.request.urlopen(BASE + '/' + relative, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('download checksum mismatch: ' + name)
    destination.write_bytes(data)


def unpack(archive, destination):
    with tarfile.open(archive) as packed:
        for member in packed.getmembers():
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'd7205':
                raise ValueError('unexpected toolchain archive member: ' + member.name)
        packed.extractall(destination, filter='data')


def install(root):
    root = root.expanduser().resolve()
    emulator = root / '.local/opt/t4'
    compiler = root / 'd7205'
    environment = root / '.local/opt/t4-env.sh'
    targets = (emulator, compiler, environment)
    if any(path.exists() for path in targets):
        raise ValueError('installation paths already exist; keep the existing toolchain or choose --root')
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.occam-install-', dir=root) as temporary:
        stage = Path(temporary)
        download('t4lnx64', stage / 't4lnx64')
        download('d7205a.tar.gz', stage / 'd7205a.tar.gz')
        unpack(stage / 'd7205a.tar.gz', stage)
        for name in ('oc', 'ilink', 'occonf', 'icollect'):
            if not (stage / 'd7205/itools' / (name + '.btl')).is_file():
                raise ValueError('incomplete D7205A toolset: ' + name)
        emulator.parent.mkdir(parents=True, exist_ok=True)
        emulator.mkdir()
        (emulator / 'bin').mkdir()
        shutil.move(stage / 't4lnx64', emulator / 'bin/t4lnx64')
        (emulator / 'bin/t4lnx64').chmod(0o755)
        (emulator / 'bin/t4').symlink_to('t4lnx64')
        shutil.move(stage / 'd7205', compiler)
        for name in ('oc', 'ilink', 'occonf', 'icollect', 'ilibr', 'ilist', 'imakef', 'isim'):
            wrapper = compiler / 'itools' / name
            wrapper.write_text('#!/bin/sh\nexec "$T4HOME/bin/t4lnx64" -se -sb "$D7205/itools/' + name + '.btl" "$@"\n')
            wrapper.chmod(0o755)
        environment.write_text(
            'export T4HOME=' + shlex.quote(str(emulator)) + '\n' +
            'export D7205=' + shlex.quote(str(compiler)) + '\n' +
            'export PATH="$D7205/itools:$T4HOME/bin:$PATH"\n' +
            'export ISEARCH="$D7205/libs/"\nexport IBOARDSIZE="#200000"\n' +
            'export ITERM="$D7205/iterms/ansi.itm"\n')
    return environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.home(), help='installation home (default: your home)')
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
        parser.error('this pinned executable requires Linux x86-64')
    try:
        print('Installed; source ' + str(install(args.root)))
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
