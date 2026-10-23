"""Immutable final executables for the fixed control-record fixture family.

Only these three model recipes and their five/six native drivers are supported.
Generated model headers, archives and runtime objects stay in private staging;
callers own runtime images/traces and receive only verified executable paths.
This separate cache does not change the general Verilator cache fingerprint.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from scripts import verilator_cache as cache
from scripts.rtl_sources import all_sources

ROOT = Path(__file__).resolve().parents[1]
_DRIVERS = {
    'trace': 'tb_t425.cpp',
    'probe': 'tb_control_record_probe.cpp',
    'branch_probe': 'tb_branch_timing.cpp',
    'debug_break': 'tb_debug_break.cpp',
}
_RUNTIME_OBJECTS = ('verilated.o', 'verilated_dpi.o', 'verilated_threads.o')


def _roles(mode):
    if type(mode) is not int or mode not in range(3):
        raise ValueError('control bundle mode must be 0, 1 or 2')
    return ('audit', *_DRIVERS, *(('debug_controls',) if mode == 1 else ()))


def _audit_command(mode, root, objects):
    return ['verilator', '--cc', '--exe', '--build', '--public-flat-rw',
            '-j', '2', '-Wno-fatal', '-I' + str(root / 'rtl/t425'),
            '--top-module', 't425_top', '-GINCLUDE_T800_OPS=1',
            '-GENABLE_OBSERVATION=1',
            f'-GSELF_TICK={int(mode == 2)}',
            f'-GACCURATE_INSTRUCTION_TIMING={int(mode == 1)}',
            '--Mdir', str(objects), '-o', 'audit_sim',
            *map(str, sorted(all_sources(root))),
            str(root / 'tb/tb_control_records.cpp'), '-CFLAGS', '-O2 -std=c++17']


def _native_commands(mode, root, objects, runtime, outputs):
    drivers = dict(_DRIVERS)
    if mode == 1:
        drivers['debug_controls'] = 'tb_debug_controls.cpp'
    return {name: ['g++', '-O2', '-std=c++17', '-I' + str(objects),
                   '-I' + str(runtime), '-I' + str(runtime / 'vltstd'),
                   str(root / 'tb' / driver), str(objects / 'Vt425_top__ALL.a'),
                   *(str(objects / item) for item in _RUNTIME_OBJECTS),
                   '-pthread', '-o', str(outputs / name)]
            for name, driver in drivers.items()}


def _native_identity():
    executable = shutil.which('g++')
    if not executable:
        raise RuntimeError('control bundles require g++')
    process = subprocess.run(['g++', '--version'], capture_output=True,
                             text=True, check=True)
    return {'path': str(Path(executable).resolve()), 'sha256': cache.digest(executable),
            'version': process.stdout}


def describe_mode(mode, *, root=ROOT):
    """Return the bundle key and complete inputs without building anything."""
    roles = _roles(mode)
    root = Path(root).resolve()
    _, model_inputs = cache.describe(_audit_command(mode, root, Path('$OBJECTS')), root)
    recipes = _native_commands(mode, root, Path('$OBJECTS'), Path('$RUNTIME'), Path('$OUTPUTS'))
    inputs = {
        'schema': 1, 'mode': mode, 'roles': list(roles),
        'implementation_sha256': cache.digest(__file__),
        'model': model_inputs,
        'native_commands': {name: [value.replace(str(root), '$ROOT') for value in command]
                            for name, command in recipes.items()},
        'native_compiler': _native_identity(),
    }
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return key, inputs


def _verified(target, inputs, roles):
    """An entry is usable only as a complete, hash-checked executable family."""
    try:
        if target.is_symlink() or {item.name for item in target.iterdir()} != {*roles, 'manifest.json'}:
            return False
        metadata_path = target / 'manifest.json'
        if metadata_path.is_symlink():
            return False
        metadata = json.loads(metadata_path.read_text())
        if (not isinstance(metadata, dict) or metadata.get('schema') != 1 or
                metadata.get('inputs') != inputs or
                not isinstance(metadata.get('executables'), dict) or
                set(metadata['executables']) != set(roles)):
            return False
        for name in roles:
            executable = target / name
            if (executable.is_symlink() or not executable.is_file() or
                    not executable.stat().st_mode & 0o111 or not os.access(executable, os.X_OK) or
                    metadata['executables'][name] != cache.digest(executable)):
                return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _run(command, root, timeout):
    process = subprocess.run(command, cwd=root, capture_output=True,
                             text=True, timeout=timeout)
    if process.returncode:
        raise RuntimeError('Control bundle build failed:\n' + process.stdout + process.stderr)


def build_mode(mode, *, root=ROOT, cache_dir=None, timeout=None, allow_build=True):
    """Build/reuse one fixed five/six-executable family, never model archives."""
    roles = _roles(mode)
    root = Path(root).resolve()
    directory = Path(cache_dir).resolve() if cache_dir is not None else root / 'obj/test-cache/control-bundles'
    directory.mkdir(parents=True, exist_ok=True)
    key, inputs = describe_mode(mode, root=root)
    target = directory / key
    started = time.monotonic()
    with (directory / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if describe_mode(mode, root=root) != (key, inputs):
            raise RuntimeError('Control bundle inputs changed while waiting for the cache lock')
        if _verified(target, inputs, roles):
            print(f'Control bundle cache hit {key[:12]} (mode {mode}, {time.monotonic()-started:.3f}s)', flush=True)
            return {name: target / name for name in roles}
        if not allow_build or cache.is_cache_only(root):
            raise cache.CacheMiss(key, root)
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)
        with tempfile.TemporaryDirectory(prefix='.build-', dir=directory) as temporary:
            stage = Path(temporary)
            objects = stage / 'objects'
            outputs = stage / 'executables'
            outputs.mkdir()
            _run(_audit_command(mode, root, objects), root, timeout)
            runtime = Path(inputs['model']['toolchain']['verilator_runtime_root'])
            for command in _native_commands(mode, root, objects, runtime, outputs).values():
                _run(command, root, timeout)
            shutil.copy2(objects / 'audit_sim', outputs / 'audit')
            if describe_mode(mode, root=root) != (key, inputs):
                raise RuntimeError('Control bundle inputs changed during compilation')
            if ({path.name for path in outputs.iterdir()} != set(roles) or
                    any(not (outputs / name).is_file() or (outputs / name).is_symlink() or
                        not (outputs / name).stat().st_mode & 0o111 for name in roles)):
                raise RuntimeError('Control bundle compiler did not produce a complete executable family')
            metadata = {'schema': 1, 'inputs': inputs,
                        'executables': {name: cache.digest(outputs / name) for name in roles}}
            (outputs / 'manifest.json').write_text(json.dumps(metadata, sort_keys=True, indent=2) + '\n')
            if not _verified(outputs, inputs, roles):
                raise RuntimeError('Control bundle compiler did not produce a complete executable family')
            outputs.rename(target)
        print(f'Control bundle cache build {key[:12]} (mode {mode}, {time.monotonic()-started:.3f}s)', flush=True)
        return {name: target / name for name in roles}


def build_all(*, root=ROOT, cache_dir=None, timeout=None, allow_build=True):
    """Eagerly request all sixteen executables used by the fixture group."""
    return {mode: build_mode(mode, root=root, cache_dir=cache_dir, timeout=timeout,
                             allow_build=allow_build) for mode in range(3)}
