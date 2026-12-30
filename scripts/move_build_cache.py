"""Immutable executables for the fixed internal-RAM MOVE fixture.

Schema 2 publishes seven roles. Three models share an instrumented production
driver: ``real`` and ``accurate`` physical-time probes plus the ``virtual``
tick probe. ``wake``/``wake_accurate`` and ``reset``/``reset_accurate`` link
the two physical-time models to their matching native drivers. Private
headers, archives and runtime objects never publish. Callers own runtime
artifacts and receive immutable paths for all seven roles.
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
ROLES = ('real', 'accurate', 'virtual', 'wake', 'wake_accurate',
         'reset', 'reset_accurate')
_RUNTIME_OBJECTS = ('verilated.o', 'verilated_dpi.o', 'verilated_threads.o')
_REPLACEMENTS = (
    (
        '#include "Vt425_top.h"',
        (
            '#include "Vt425_top.h"\n'
            '#include "Vt425_top___024root.h"\n'
            '#include "Vt425_top_t425_top.h"'
        ),
    ),
    (
        '    long cur_cycle = 0;',
        (
            '    long cur_cycle = 0;\n'
            '    long move_begin = -1; unsigned move_words = 0;'
        ),
    ),
    (
        '        m->clk_i = 1; m->eval();\n'
        '        if (accepted_byte) ++sent_bytes;\n#ifdef TRACE_FST',
        (
            '        m->tick_i = (cur_cycle % 20) == 0;\n'
            '          m->eval();\n'
            '          auto *r = m->rootp->t425_top;\n'
            '          if (r->core__DOT__state == 1 && r->core__DOT__body_en &&\n'
            '              r->core__DOT__dec_op_ok && r->core__DOT__dfn == 15 &&\n'
            '              r->core__DOT__op_now == 0x4a) {\n'
            '              move_begin = cur_cycle; move_words = 0;\n'
            '          }\n'
            '          m->clk_i = 1; m->eval();\n'
            '          if (accepted_byte) ++sent_bytes;\n'
            '          if (m->wr_copy_word_o) {\n'
            '              move_words++;\n'
            '              fprintf(stderr,"MOVE_WORD cycle=%ld addr=%u data=%u state=%u\\n",\n'
            '                  cur_cycle,m->wr_addr_o,m->wr_data_o,r->core__DOT__state);\n'
            '          }\n'
            '          if (m->trace_valid_o && m->trace_fn_o == 15 && m->trace_op_o == 0x4a)\n'
            '              fprintf(stderr,"MOVE_EDGE begin=%ld end=%ld latency=%ld words=%u\\n",\n'
            '                  move_begin,cur_cycle,cur_cycle-move_begin+1,move_words);\n'
            '  #ifdef TRACE_FST'
        ),
    ),
)


def instrument_source(source):
    """Apply the original byte-for-byte instrumentation, rejecting anchor drift."""
    for anchor, replacement in _REPLACEMENTS:
        if source.count(anchor) != 1:
            raise ValueError('MOVE instrumentation requires exactly one anchor: ' + repr(anchor))
        source = source.replace(anchor, replacement)
    return source


def _model_command(root, virtual, accurate, objects, driver):
    return ['verilator', '--cc', '--exe', '--build', '--public-flat-rw',
            '-j', '1', '-Wno-fatal', '-I' + str(root / 'rtl/t425'),
            '--top-module', 't425_top', f'-GSELF_TICK={int(virtual)}',
            f'-GACCURATE_INSTRUCTION_TIMING={int(accurate)}',
            '-GENABLE_OBSERVATION=1',
            '--Mdir', str(objects), '-o', 'probe_sim',
            *map(str, sorted(all_sources(root))), str(driver), '-CFLAGS', '-O2 -std=c++17']


def _native_command(root, objects, runtime, source, output):
    return ['g++', '-O2', '-std=c++17', '-I' + str(objects),
            '-I' + str(runtime), '-I' + str(runtime / 'vltstd'),
            str(root / 'tb' / source), str(objects / 'Vt425_top__ALL.a'),
            *(str(objects / item) for item in _RUNTIME_OBJECTS),
            '-pthread', '-o', str(output)]


def _native_commands(root, real_objects, accurate_objects, runtime, outputs):
    return {
        'wake': _native_command(root, real_objects, runtime,
                                'tb_t425_move_wake.cpp', outputs / 'wake'),
        'wake_accurate': _native_command(
            root, accurate_objects, runtime, 'tb_t425_move_wake.cpp',
            outputs / 'wake_accurate'),
        'reset': _native_command(root, real_objects, runtime,
                                 'tb_t425_move_reset.cpp', outputs / 'reset'),
        'reset_accurate': _native_command(
            root, accurate_objects, runtime, 'tb_t425_move_reset.cpp',
            outputs / 'reset_accurate'),
    }


def _native_identity():
    executable = shutil.which('g++')
    if not executable:
        raise RuntimeError('MOVE bundles require g++')
    process = subprocess.run(['g++', '--version'], capture_output=True, text=True, check=True)
    return {'path': str(Path(executable).resolve()), 'sha256': cache.digest(executable),
            'version': process.stdout}


def describe_bundle(*, root=ROOT):
    """Fingerprint original/generated inputs and fixed recipes without staging."""
    root = Path(root).resolve()
    original = root / 'tb/tb_t425.cpp'
    generated = instrument_source(original.read_text()).encode()
    models = {}
    recipes = {}
    for name, virtual, accurate in (('real', False, False),
                                    ('accurate', False, True),
                                    ('virtual', True, False)):
        objects = Path('$OBJECTS-' + name)
        _, models[name] = cache.describe(
            _model_command(root, virtual, accurate, objects, original), root)
        recipes[name] = _model_command(
            root, virtual, accurate, objects, Path('$GENERATED/tb_probe.cpp'))
    native = _native_commands(root, Path('$OBJECTS-real'),
                              Path('$OBJECTS-accurate'), Path('$RUNTIME'),
                              Path('$OUTPUTS'))
    normalize = lambda commands: {name: [arg.replace(str(root), '$ROOT') for arg in command]
                                  for name, command in commands.items()}
    inputs = {'schema': 2, 'roles': list(ROLES),
              'implementation_sha256': cache.digest(__file__),
              'original_source_sha256': cache.digest(original),
              'generated_source_sha256': hashlib.sha256(generated).hexdigest(),
              'observer_header_sha256': cache.digest(root / 'tb/fp_observer.h'),
              'models': models, 'model_commands': normalize(recipes),
              'native_commands': normalize(native), 'native_compiler': _native_identity()}
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return key, inputs


def _verified(target, inputs):
    try:
        if target.is_symlink() or {item.name for item in target.iterdir()} != {*ROLES, 'manifest.json'}:
            return False
        metadata_path = target / 'manifest.json'
        if metadata_path.is_symlink():
            return False
        metadata = json.loads(metadata_path.read_text())
        if (not isinstance(metadata, dict) or metadata.get('schema') != 2 or
                metadata.get('inputs') != inputs or
                not isinstance(metadata.get('executables'), dict) or
                set(metadata['executables']) != set(ROLES)):
            return False
        for name in ROLES:
            executable = target / name
            if (executable.is_symlink() or not executable.is_file() or
                    not executable.stat().st_mode & 0o111 or not os.access(executable, os.X_OK) or
                    metadata['executables'][name] != cache.digest(executable)):
                return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _run(command, root, timeout):
    process = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout)
    if process.returncode:
        raise RuntimeError('MOVE bundle build failed:\n' + process.stdout + process.stderr)


def build_bundle(*, root=ROOT, cache_dir=None, timeout=None, allow_build=True):
    """Build or reuse the seven final executables in schema-2 ``ROLES``."""
    root = Path(root).resolve()
    directory = Path(cache_dir).resolve() if cache_dir is not None else root / 'obj/test-cache/move-bundles'
    directory.mkdir(parents=True, exist_ok=True)
    key, inputs = describe_bundle(root=root)
    target = directory / key
    started = time.monotonic()
    with (directory / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if describe_bundle(root=root) != (key, inputs):
            raise RuntimeError('MOVE bundle inputs changed while waiting for the cache lock')
        if _verified(target, inputs):
            print(f'MOVE bundle cache hit {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
            return {name: target / name for name in ROLES}
        if not allow_build or cache.is_cache_only(root):
            raise cache.CacheMiss(key, root)
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)
        with tempfile.TemporaryDirectory(prefix='.build-', dir=directory) as temporary:
            stage = Path(temporary)
            driver = stage / 'tb_probe.cpp'
            driver.write_text(instrument_source((root / 'tb/tb_t425.cpp').read_text()))
            # Quoted includes resolve beside the private generated driver.
            # Stage the shared observer without changing relocation recipes,
            # and verify the exact immutable input snapshot before publication.
            observer_header = stage / 'fp_observer.h'
            shutil.copy2(root / 'tb/fp_observer.h', observer_header)
            if cache.digest(observer_header) != inputs['observer_header_sha256']:
                raise RuntimeError('MOVE bundle observer header changed before compilation')
            if cache.digest(driver) != inputs['generated_source_sha256']:
                raise RuntimeError('MOVE bundle generated source changed before compilation')
            outputs = stage / 'executables'
            outputs.mkdir()
            for name, virtual, accurate in (('real', False, False),
                                            ('accurate', False, True),
                                            ('virtual', True, False)):
                objects = stage / ('objects-' + name)
                _run(_model_command(root, virtual, accurate, objects, driver),
                     root, timeout)
                shutil.copy2(objects / 'probe_sim', outputs / name)
            runtime = Path(inputs['models']['real']['toolchain']['verilator_runtime_root'])
            for command in _native_commands(
                    root, stage / 'objects-real', stage / 'objects-accurate',
                    runtime, outputs).values():
                _run(command, root, timeout)
            if describe_bundle(root=root) != (key, inputs):
                raise RuntimeError('MOVE bundle inputs changed during compilation')
            if cache.digest(driver) != inputs['generated_source_sha256']:
                raise RuntimeError('MOVE bundle private generated source changed during compilation')
            if cache.digest(observer_header) != inputs['observer_header_sha256']:
                raise RuntimeError('MOVE bundle private observer header changed during compilation')
            if ({path.name for path in outputs.iterdir()} != set(ROLES) or
                    any(not (outputs / name).is_file() or (outputs / name).is_symlink() or
                        not (outputs / name).stat().st_mode & 0o111 for name in ROLES)):
                raise RuntimeError('MOVE bundle compiler did not produce a complete executable family')
            metadata = {'schema': 2, 'inputs': inputs,
                        'executables': {name: cache.digest(outputs / name) for name in ROLES}}
            (outputs / 'manifest.json').write_text(json.dumps(metadata, sort_keys=True, indent=2) + '\n')
            if not _verified(outputs, inputs):
                raise RuntimeError('MOVE bundle compiler did not produce a complete executable family')
            outputs.rename(target)
        print(f'MOVE bundle cache build {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
        return {name: target / name for name in ROLES}
