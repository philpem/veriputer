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
# Routing policy is deliberately absent from ENVIRONMENT: it changes whether a
# miss may compile, never the executable's inputs. Children inherit the policy.
CACHE_ONLY_ENV = 'T425_CACHE_ONLY'
ENVIRONMENT = ('CXX', 'CC', 'AR', 'CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS',
               'LDLIBS', 'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH',
               'LIBRARY_PATH', 'LD_LIBRARY_PATH', 'VERILATOR_ROOT',
               'MAKEFLAGS', 'MAKE', 'PERL', 'PYTHON3', 'VERILATOR_BIN',
               'OPT_FAST', 'OPT_SLOW', 'SYSTEMC', 'SYSTEMC_ARCH',
               'SYSTEMC_INCLUDE', 'SYSTEMC_LIBDIR')


class CacheMiss(RuntimeError):
    """A validated executable is unavailable and compilation is forbidden."""
    def __init__(self, key, root):
        self.key = key
        self.root = str(root)
        super().__init__('Validated Verilator executable unavailable: ' + key)


def is_cache_only(root=ROOT):
    """Apply inherited CI policy only to real repository builds, not test roots."""
    return os.environ.get(CACHE_ONLY_ENV) == '1' and Path(root).resolve() == ROOT.resolve()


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
    # Older -V output repeats this setting in an Environment section even
    # when it is unset. Horizontal whitespace must not consume the following
    # section heading as the value of that empty assignment.
    configured = [value.strip() for value in re.findall(
        r'^[ \t]*VERILATOR_ROOT[ \t]*=[ \t]*([^\r\n]*)',
        result['verilator'][0], re.M) if value.strip()]
    runtime_root = os.environ.get('VERILATOR_ROOT') or (configured[-1] if configured else None)
    if not runtime_root:
        raise RuntimeError('Cannot determine Verilator runtime root from VERILATOR_ROOT or verilator -V')
    runtime = Path(runtime_root) / 'include'
    if not runtime.is_dir() or not (runtime / 'verilated.h').is_file():
        raise RuntimeError('Invalid Verilator runtime include directory (verilated.h required): ' + str(runtime))
    result['verilator_binary_path'] = str(Path(binary).resolve())
    result['verilator_runtime_root'] = str(runtime.resolve())
    result['verilator_runtime'] = {str(p.relative_to(runtime)): digest(p)
                                   for p in sorted(runtime.rglob('*')) if p.is_file()}
    return result


def explicit_hdl_inputs(sources, includes, root):
    """Resolve every literal include candidate for audited HDL-only fixtures.

    Include lookup policy differs with Verilator flags. Hash all existing
    candidates in the source directory, build root and -I directories so that
    adding a higher-priority header also invalidates the key. Actual compiler
    dependencies are checked before publishing; implicit module lookup cannot
    silently introduce an unhashed source. Macro includes use repository scope.
    """
    def checked_path(path):
        logical = Path(os.path.abspath(path))
        if logical != logical.resolve():
            raise ValueError('explicit dependency scope does not support symlink lookup: ' + str(path))
        return logical

    includes = [checked_path(folder) for folder in includes]
    files = set()
    pending = list(sources)
    while pending:
        source = checked_path(pending.pop())
        if source in files:
            continue
        if source.suffix not in ('.v', '.sv', '.vh', '.svh', '.vlt'):
            raise ValueError('explicit dependency scope requires HDL-only inputs')
        files.add(source)
        contents = re.sub(r'/\*.*?\*/|//[^\n]*', '', source.read_text(), flags=re.S)
        for directive in re.findall(r'^\s*`include\s+([^\n]+)', contents, re.M):
            literal = re.fullmatch(r'"([^"]+)"\s*', directive)
            if not literal:
                raise ValueError('explicit dependency scope requires literal includes: ' + str(source))
            candidates = {checked_path(path) for folder in (source.parent, root, *includes)
                          if (path := folder / literal[1]).is_file()}
            if not candidates:
                raise ValueError('unresolved explicit HDL include: ' + literal[1])
            pending.extend(candidates - files)
    return files


def validate_hdl_dependencies(output, root, manifest):
    """Check Verilator's consumed input list against the pre-build fingerprint."""
    depfiles = list(output.glob('*__ver.d'))
    if not depfiles:
        raise RuntimeError('explicit dependency validation requires Verilator __ver.d output')
    known = {Path(name.replace('$ROOT', str(root))).resolve(): value
             for name, value in manifest['files'].items()}
    identity = manifest['toolchain']
    binary = identity.get('verilator_binary_path')
    runtime = identity.get('verilator_runtime_root')
    consumed = set()
    for depfile in depfiles:
        text = depfile.read_text().replace('\\\n', '')
        rule = re.split(r'(?<!\\):\s', text, maxsplit=1)
        if len(rule) != 2:
            raise RuntimeError('invalid Verilator dependency rule: ' + str(depfile))
        for name in shlex.split(rule[1]):
            path = Path(name)
            path = (path if path.is_absolute() else root / path).resolve()
            if path.is_relative_to(output.resolve()):
                continue  # Generated files derive from the checked HDL inputs.
            expected = known.get(path)
            if expected is None and binary and path == Path(binary):
                expected = identity['verilator_binary']
            if expected is None and runtime and path.is_relative_to(Path(runtime)):
                expected = identity['verilator_runtime'].get(str(path.relative_to(runtime)))
            if expected is None:
                raise RuntimeError('undeclared Verilator dependency: ' + str(path))
            if not path.is_file() or digest(path) != expected:
                raise RuntimeError('Verilator dependency changed during compilation: ' + str(path))
            consumed.add(str(path).replace(str(root), '$ROOT'))
    return sorted(consumed)


def describe(command, root=ROOT, *, dependency_scope='repository'):
    """Return portable build inputs, excluding only output names and job count.

    Repository scope conservatively hashes RTL/testbench trees. Explicit scope
    supports HDL-only --binary fixtures with listed sources and literal includes;
    it verifies compiler dependency output on publication. Response files and
    macro includes are not supported by explicit scope.
    """
    root = Path(root).resolve()
    if dependency_scope not in ('repository', 'explicit'):
        raise ValueError('unknown dependency scope: ' + dependency_scope)
    command = list(map(str, command))
    if dependency_scope == 'explicit' and '--binary' not in command:
        raise ValueError('explicit dependency scope requires an HDL --binary fixture')
    if dependency_scope == 'explicit':
        native_environment = ('CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS', 'LDLIBS',
                              'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH')
        if any(os.environ.get(name) for name in native_environment):
            raise ValueError('explicit dependency scope does not support injected native inputs')
        if len(shlex.split(os.environ.get('CXX', 'c++'))) != 1:
            raise ValueError('explicit dependency scope requires a bare CXX executable')
    top = command[command.index('--top-module') + 1]

    def resolve(arg):
        path = Path(arg)
        return path if path.is_absolute() else root / path

    if dependency_scope == 'explicit':
        # Keep this audited HDL-only interface narrow: arbitrary Verilator
        # options can inject native inputs or external preprocessing tools
        # that its HDL dependency file cannot describe.
        cursor = 1
        while cursor < len(command):
            option = command[cursor]
            if option in ('--Mdir', '-o', '-j', '--top-module'):
                cursor += 2
                continue
            if not (option in ('--binary', '--timing') or
                    option.startswith(('-Wno-', '-G')) or
                    (option.startswith('-I') and len(option) > 2) or
                    resolve(option).is_file()):
                raise ValueError('unsupported option in explicit dependency scope: ' + option)
            cursor += 1

    sources = [resolve(arg) for arg in command[1:] if resolve(arg).is_file()]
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
    for variable in ('CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH'):
        includes.extend(resolve(path) for path in os.environ.get(variable, '').split(os.pathsep) if path)
    if dependency_scope == 'explicit':
        files = explicit_hdl_inputs(sources, includes, root)
    else:
        files = set(sources)
        for source in sources:
            files.update(p for p in source.parent.iterdir() if p.is_file() and
                         p.suffix in ('.h', '.hpp', '.vh', '.svh'))
        for folder in (root / 'rtl', root / 'tb', *includes):
            if folder.is_dir():
                files.update(p for p in folder.rglob('*') if p.is_file() and
                             p.suffix in ('.v', '.sv', '.vh', '.svh', '.cpp', '.cc', '.h', '.hpp'))
    # Only hashed headers can influence default normalisation. Ambiguous
    # selector names and expressions stay distinct rather than being guessed.
    constants = {}
    for header in sorted(files):
        if header.suffix not in ('.vh', '.svh'):
            continue
        for name, value in re.findall(r'localparam\s+integer\s+(\w+)\s*=\s*(\d+)\s*;', header.read_text()):
            constants.setdefault(name, set()).add(value)
    defaults = {}
    for source in sources:
        if source.suffix not in ('.v', '.sv'):
            continue
        match = re.search(r'\bmodule\s+' + re.escape(top) + r'\s*#\s*\((.*?)\)\s*\(',
                          re.sub(r'//[^\n]*', '', source.read_text()), re.S)
        if match:
            for name, value in re.findall(r'parameter\s+(?:integer\s+)?(\w+)\s*=\s*(\w+)\s*(?=,|$)', match[1]):
                values = constants.get(value, set())
                if value.isdigit() or len(values) == 1:
                    defaults[name] = value if value.isdigit() else next(iter(values))
    parameters = {key: value for key, value in parameters.items()
                  if defaults.get(key) != value}
    files.add(Path(__file__))
    manifest = {
        'schema': 2, 'dependency_scope': dependency_scope,
        'arguments': args, 'parameters': parameters,
        'files': {str(p.resolve()).replace(str(root), '$ROOT'): digest(p)
                  for p in sorted(files)},
        'environment': {key: os.environ.get(key) for key in ENVIRONMENT},
        'toolchain': toolchain(),
    }
    key = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return key, manifest


def build_model(command, *, root=ROOT, cache_dir=None, timeout=300,
                dependency_scope='repository', allow_build=True):
    """Build or reuse an immutable executable; raise on failed/stale builds."""
    root = Path(root).resolve()
    command = list(map(str, command))
    cache = Path(cache_dir) if cache_dir else root / 'obj' / 'test-cache'
    cache.mkdir(parents=True, exist_ok=True)
    def inputs():
        return describe(command, root, dependency_scope=dependency_scope)

    key, manifest = inputs()
    target = cache / key
    started = time.monotonic()
    with (cache / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if inputs() != (key, manifest):
            raise RuntimeError('Verilator inputs changed while waiting for the cache lock; rerun the build')
        executable = target / 'sim'
        metadata = target / 'manifest.json'
        if executable.is_file() and os.access(executable, os.X_OK) and metadata.is_file():
            try:
                saved = json.loads(metadata.read_text())
            except (ValueError, OSError):
                saved = {}
            if (isinstance(saved, dict) and saved.get('inputs') == manifest and
                    (dependency_scope != 'explicit' or saved.get('validated_dependencies')) and
                    saved.get('executable_sha256') == digest(executable)):
                print(f'Verilator cache hit {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
                return executable
        if not allow_build or is_cache_only(root):
            raise CacheMiss(key, root)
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
            if dependency_scope == 'explicit':
                build += ['--MMD']
            process = subprocess.run(build, cwd=root, capture_output=True, text=True, timeout=timeout)
            if process.returncode:
                raise RuntimeError(process.stdout + process.stderr)
            if inputs() != (key, manifest):
                raise RuntimeError('Verilator inputs changed during compilation; rerun the build')
            validated = (validate_hdl_dependencies(output, root, manifest)
                         if dependency_scope == 'explicit' else None)
            publish = stage / 'publish'
            publish.mkdir()
            shutil.copy2(output / 'sim', publish / 'sim')
            metadata_content = {'inputs': manifest, 'executable_sha256': digest(publish / 'sim'),
                                'validated_dependencies': validated}
            (publish / 'manifest.json').write_text(json.dumps(metadata_content, sort_keys=True, indent=2) + '\n')
            publish.rename(target)
        print(f'Verilator cache build {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
        return executable
