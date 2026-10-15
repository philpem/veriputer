"""Content-addressed executable builds for regression fixtures.

Each caller keeps its own temporary run directory. Only completed executables
are shared; generated makefiles contain absolute temporary paths and are never
reused. A per-key flock serialises builders, and rename publishes the executable
and manifest together. The cache is disposable (``make clean`` removes it).
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = ('CXX', 'CC', 'AR', 'CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS',
               'LDLIBS', 'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH',
               'LIBRARY_PATH', 'LD_LIBRARY_PATH', 'VERILATOR_ROOT',
               'MAKEFLAGS', 'MAKE', 'PERL', 'PYTHON3', 'VERILATOR_BIN',
               'OPT_FAST', 'OPT_SLOW', 'SYSTEMC', 'SYSTEMC_ARCH',
               'SYSTEMC_INCLUDE', 'SYSTEMC_LIBDIR')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def toolchain():
    """Read the installed tools each time; a changed tool must invalidate hits."""
    result = {'platform': platform.platform(), 'machine': platform.machine()}
    for name, command in (
            ('verilator', ['verilator', '-V']),
            ('compiler', [*shlex.split(os.environ.get('CXX', 'c++')), '--version']),
            ('make', ['make', '--version'])):
        process = subprocess.run(command, capture_output=True, text=True, check=True)
        executable = shutil.which(command[0])
        result[name] = [process.stdout, digest(executable)]
    binary = os.environ.get('VERILATOR_BIN') or shutil.which('verilator_bin')
    result['verilator_binary'] = digest(binary)
    configured = re.findall(r'^\s*VERILATOR_ROOT\s*=\s*(\S+)', result['verilator'][0], re.M)
    runtime = Path(os.environ.get('VERILATOR_ROOT') or configured[-1]) / 'include'
    result['verilator_runtime'] = {str(p.relative_to(runtime)): digest(p)
                                   for p in sorted(runtime.rglob('*')) if p.is_file()}
    return result


def describe(command, root=ROOT):
    """Return portable build inputs, excluding only output names and job count.

    Hash all repository RTL and testbench inputs conservatively, including
    headers. This also covers includes not listed on the command line. External
    include directories are hashed recursively; response files are unsupported.
    """
    root = Path(root).resolve()
    command = list(map(str, command))
    top = command[command.index('--top-module') + 1]

    def resolve(arg):
        path = Path(arg)
        return path if path.is_absolute() else root / path

    sources = [resolve(arg) for arg in command[1:] if resolve(arg).is_file()]
    # Resolve simple numeric and selector defaults from the actual source.
    # Unrecognised expressions stay distinct rather than guessing equivalence.
    constants = {}
    for header in (root / 'rtl').rglob('*.vh'):
        constants.update(re.findall(r'localparam\s+integer\s+(\w+)\s*=\s*(\d+)\s*;', header.read_text()))
    defaults = {}
    for source in sources:
        if source.suffix not in ('.v', '.sv'):
            continue
        match = re.search(r'\bmodule\s+' + re.escape(top) + r'\s*#\s*\((.*?)\)\s*\(',
                          re.sub(r'//[^\n]*', '', source.read_text()), re.S)
        if match:
            for name, value in re.findall(r'parameter\s+(?:integer\s+)?(\w+)\s*=\s*(\w+)\s*(?=,|$)', match[1]):
                defaults[name] = constants.get(value, value)
    args, parameters = [], {}
    includes = []
    index = 1
    while index < len(command):
        arg = command[index]
        if arg in ('--Mdir', '-o', '-j'):
            index += 2
            continue
        if arg in ('-f', '-F') or arg.startswith('@'):
            raise ValueError('cached builds require explicit inputs, not response files')
        if arg.startswith('-G') and '=' in arg:
            name, value = arg[2:].split('=', 1)
            parameters[name] = value
        else:
            if resolve(arg).is_file():
                arg = str(resolve(arg))
            if arg.startswith('-I'):
                arg = '-I' + str(resolve(arg[2:]))
            args.append(arg.replace(str(root), '$ROOT'))
        if arg.startswith('-I'):
            includes.append(Path(arg[2:]))
        if arg in ('-CFLAGS', '-LDFLAGS'):
            flags = shlex.split(command[index + 1])
            for position, flag in enumerate(flags):
                if flag in ('-I', '-isystem', '-iquote'):
                    includes.append(resolve(flags[position + 1]))
                elif flag.startswith('-I'):
                    includes.append(resolve(flag[2:]))
        index += 1
    parameters = {key: value for key, value in parameters.items()
                  if defaults.get(key) != value}
    files = set(sources)
    for source in sources:
        files.update(p for p in source.parent.iterdir() if p.is_file() and
                     p.suffix in ('.h', '.hpp', '.vh', '.svh'))
    for variable in ('CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH'):
        includes.extend(resolve(path) for path in os.environ.get(variable, '').split(os.pathsep) if path)
    for folder in (root / 'rtl', root / 'tb', *includes):
        if folder.is_dir():
            files.update(p for p in folder.rglob('*') if p.is_file() and
                         p.suffix in ('.v', '.sv', '.vh', '.svh', '.cpp', '.cc', '.h', '.hpp'))
    files.add(Path(__file__))
    manifest = {
        'schema': 1, 'arguments': args, 'parameters': parameters,
        'files': {str(p.resolve()).replace(str(root), '$ROOT'): digest(p)
                  for p in sorted(files)},
        'environment': {key: os.environ.get(key) for key in ENVIRONMENT},
        'toolchain': toolchain(),
    }
    key = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return key, manifest


def build_model(command, *, root=ROOT, cache_dir=None, timeout=300):
    """Build or reuse an immutable executable; raise on failed/stale builds."""
    root = Path(root).resolve()
    command = list(map(str, command))
    cache = Path(cache_dir) if cache_dir else root / 'obj' / 'test-cache'
    cache.mkdir(parents=True, exist_ok=True)
    key, manifest = describe(command, root)
    target = cache / key
    started = time.monotonic()
    with (cache / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if describe(command, root) != (key, manifest):
            raise RuntimeError('Verilator inputs changed while waiting for the cache lock; rerun the build')
        executable = target / 'sim'
        metadata = target / 'manifest.json'
        if executable.is_file() and os.access(executable, os.X_OK) and metadata.is_file():
            try:
                saved = json.loads(metadata.read_text())
            except (ValueError, OSError):
                saved = {}
            if (isinstance(saved, dict) and saved.get('inputs') == manifest and
                    saved.get('executable_sha256') == digest(executable)):
                print(f'Verilator cache hit {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
                return executable
        # An interrupted/invalid publication is disposable under the lock.
        if target.exists():
            shutil.rmtree(target)
        with tempfile.TemporaryDirectory(prefix='.build-', dir=cache) as temporary:
            stage = Path(temporary)
            output = stage / 'generated'
            build = command[:]
            build[build.index('--Mdir') + 1] = str(output)
            if '-o' in build:
                build[build.index('-o') + 1] = 'sim'
            else:
                build += ['-o', 'sim']
            process = subprocess.run(build, cwd=root, capture_output=True, text=True, timeout=timeout)
            if process.returncode:
                raise RuntimeError(process.stdout + process.stderr)
            if describe(command, root) != (key, manifest):
                raise RuntimeError('Verilator inputs changed during compilation; rerun the build')
            publish = stage / 'publish'
            publish.mkdir()
            shutil.copy2(output / 'sim', publish / 'sim')
            metadata_content = {'inputs': manifest, 'executable_sha256': digest(publish / 'sim')}
            (publish / 'manifest.json').write_text(json.dumps(metadata_content, sort_keys=True, indent=2) + '\n')
            publish.rename(target)
        print(f'Verilator cache build {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
        return executable
