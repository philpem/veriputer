"""Optional streaming diagnostics for the selected checks, without extra builds."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import time

from scripts import control_build_cache, verilator_cache


def category(command):
    """Classify requests; a build request can be an incremental no-op."""
    if not isinstance(command, (list, tuple)):
        return 'other'
    words = list(map(str, command))
    verb = Path(words[0]).name if words else ''
    if '--version' in words or (verb == 'verilator' and '-V' in words):
        return 'tool_identity'
    if verb == 'verilator':
        return 'build_request' if '--build' in words or '--binary' in words else 'lint'
    if verb in ('make', 'gcc', 'g++', 'c++'):
        return 'build_request'
    if (verb in ('sim', 'probe_sim', 'wake_probe', 'reset_probe') or
            verb.startswith(('Vtb_', 'Vt425_', 'Vt805_', 'longshift_'))):
        return 'simulator'
    if verb.startswith('python'):
        return 'python_driver'
    return 'other'


@contextmanager
def record(path):
    """Stream timed requests; nested cache/subprocess durations overlap.

    Direct Popen calls and work inside Python child drivers are
    not intercepted. Build requests include incremental checks, not just actual
    compiler work. Cache request duration includes fingerprinting and any build.
    Load fixture modules inside this context to observe imported build aliases.
    """
    from scripts import move_build_cache

    path = Path(path)
    original_run = subprocess.run
    original_build = verilator_cache.build_model
    original_describe = verilator_cache.describe
    original_bundle_build = control_build_cache.build_mode
    original_bundle_describe = control_build_cache.describe_mode
    original_move_build = move_build_cache.build_bundle
    original_move_describe = move_build_cache.describe_bundle
    active = []
    builds = 0
    with path.open('w', buffering=1) as stream:
        def emit(event):
            stream.write(json.dumps(event, sort_keys=True) + '\n')

        emit({'kind': 'scope', 'notes': record.__doc__})

        def run(*args, **kwargs):
            nonlocal builds
            command = args[0] if args else kwargs.get('args', [])
            kind = category(command)
            if kind == 'build_request':
                builds += 1
            started = time.perf_counter()
            result = None
            try:
                result = original_run(*args, **kwargs)
                return result
            except subprocess.CalledProcessError as error:
                result = error
                raise
            finally:
                emit({'kind': 'subprocess_run', 'category': kind,
                      'seconds': time.perf_counter() - started,
                      'returncode': getattr(result, 'returncode', None)})

        def describe(*args, **kwargs):
            value = original_describe(*args, **kwargs)
            if active and active[-1]['kind'] == 'cache_request' and 'key' not in active[-1]:
                event = active[-1]
                key, manifest = value
                cache = event.pop('cache')
                event.update(key=key, dependency_scope=manifest['dependency_scope'],
                             executable_present=(cache / key / 'sim').is_file())
            return value

        def build(command, **kwargs):
            root = Path(kwargs.get('root', verilator_cache.ROOT)).resolve()
            event = {'kind': 'cache_request', 'root': str(root),
                     'cache': Path(kwargs.get('cache_dir') or root / 'obj/test-cache')}
            active.append(event)
            started, before = time.perf_counter(), builds
            succeeded = False
            try:
                value = original_build(command, **kwargs)
                succeeded = True
                return value
            finally:
                active.pop()
                event.pop('cache', None)
                event.update(seconds=time.perf_counter() - started, succeeded=succeeded,
                             build_requests=builds - before)
                event['outcome'] = ('failed' if not succeeded else 'build' if builds > before
                                    else 'hit' if event.get('executable_present') else 'unobserved')
                emit(event)

        def bundle_describe(*args, **kwargs):
            value = original_bundle_describe(*args, **kwargs)
            if active and active[-1]['kind'] == 'control_bundle_request' and 'key' not in active[-1]:
                event = active[-1]
                key, inputs = value
                directory = event.pop('cache') / key
                event.update(key=key, roles=inputs['roles'],
                             executables_present=all((directory / role).is_file()
                                                     for role in inputs['roles']))
            return value

        def bundle_build(mode, **kwargs):
            root = Path(kwargs.get('root', control_build_cache.ROOT)).resolve()
            directory = Path(kwargs.get('cache_dir') or root / 'obj/test-cache/control-bundles')
            event = {'kind': 'control_bundle_request', 'root': str(root),
                     'mode': mode, 'cache': directory}
            active.append(event)
            started, before = time.perf_counter(), builds
            succeeded, missing = False, False
            try:
                value = original_bundle_build(mode, **kwargs)
                succeeded = True
                # The build helper has already validated these manifest hashes.
                # Read its publication without repeating fingerprint/tool calls.
                try:
                    metadata = json.loads((next(iter(value.values())).parent / 'manifest.json').read_text())
                    event['executable_hashes'] = metadata['executables']
                except (OSError, ValueError, KeyError, TypeError, StopIteration):
                    event['executable_hashes_unavailable'] = True
                return value
            except verilator_cache.CacheMiss:
                missing = True
                raise
            finally:
                active.pop()
                event.pop('cache', None)
                event.update(seconds=time.perf_counter() - started, succeeded=succeeded,
                             build_requests=builds - before)
                event['outcome'] = ('miss' if missing else 'failed' if not succeeded
                                    else 'build' if builds > before
                                    else 'hit' if event.get('executables_present') else 'unobserved')
                emit(event)

        def move_describe(*args, **kwargs):
            value = original_move_describe(*args, **kwargs)
            if active and active[-1]['kind'] == 'move_bundle_request' and 'key' not in active[-1]:
                event = active[-1]
                key, inputs = value
                directory = event.pop('cache') / key
                event.update(key=key, roles=inputs['roles'],
                             executables_present=all((directory / role).is_file()
                                                     for role in inputs['roles']))
            return value

        def move_build(**kwargs):
            root = Path(kwargs.get('root', move_build_cache.ROOT)).resolve()
            directory = Path(kwargs.get('cache_dir') or root / 'obj/test-cache/move-bundles')
            event = {'kind': 'move_bundle_request', 'root': str(root),
                     'cache': directory}
            active.append(event)
            started, before = time.perf_counter(), builds
            succeeded, missing = False, False
            try:
                value = original_move_build(**kwargs)
                succeeded = True
                # The build helper has already validated these manifest hashes.
                # Read its publication without repeating fingerprint/tool calls.
                try:
                    metadata = json.loads((next(iter(value.values())).parent / 'manifest.json').read_text())
                    event['executable_hashes'] = metadata['executables']
                except (OSError, ValueError, KeyError, TypeError, StopIteration):
                    event['executable_hashes_unavailable'] = True
                return value
            except verilator_cache.CacheMiss:
                missing = True
                raise
            finally:
                active.pop()
                event.pop('cache', None)
                event.update(seconds=time.perf_counter() - started, succeeded=succeeded,
                             build_requests=builds - before)
                event['outcome'] = ('miss' if missing else 'failed' if not succeeded
                                    else 'build' if builds > before
                                    else 'hit' if event.get('executables_present') else 'unobserved')
                emit(event)

        subprocess.run = run
        verilator_cache.describe = describe
        verilator_cache.build_model = build
        control_build_cache.describe_mode = bundle_describe
        control_build_cache.build_mode = bundle_build
        move_build_cache.describe_bundle = move_describe
        move_build_cache.build_bundle = move_build
        try:
            yield
        finally:
            subprocess.run = original_run
            verilator_cache.describe = original_describe
            verilator_cache.build_model = original_build
            control_build_cache.describe_mode = original_bundle_describe
            control_build_cache.build_mode = original_bundle_build
            move_build_cache.describe_bundle = original_move_describe
            move_build_cache.build_bundle = original_move_build
