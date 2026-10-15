"""Optional streaming diagnostics for the selected checks, without extra builds."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import time

from scripts import verilator_cache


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
    if verb == 'sim' or verb.startswith(('Vtb_', 'Vt425_', 'Vt805_', 'longshift_')):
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
    path = Path(path)
    original_run = subprocess.run
    original_build = verilator_cache.build_model
    original_describe = verilator_cache.describe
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
            if active and 'key' not in active[-1]:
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

        subprocess.run = run
        verilator_cache.describe = describe
        verilator_cache.build_model = build
        try:
            yield
        finally:
            subprocess.run = original_run
            verilator_cache.describe = original_describe
            verilator_cache.build_model = original_build
