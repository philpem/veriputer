"""Content-addressed executable builds for regression fixtures.

Each caller keeps its own temporary run directory. Only completed executables
are shared; generated makefiles contain absolute temporary paths and are never
reused. A per-key flock serialises builders, and rename publishes the executable
and manifest together. The cache is disposable (``make clean`` removes it).
"""
from dataclasses import dataclass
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


_HDLS = frozenset(('.v', '.sv', '.vh', '.svh'))


def _generated_name(name):
    if (not name or '\\' in name or '\x00' in name or '$' in name or
            any(part in ('', '.', '..') for part in name.split('/')) or
            Path(name).is_absolute() or Path(name).suffix not in _HDLS):
        raise ValueError('unsupported generated HDL path: ' + repr(name))
    return name


@dataclass(frozen=True)
class GeneratedSources:
    """Immutable HDL bytes bound to an unchanged physical fixture tree.

    Capture before creating compiler outputs. Only source operands and joined
    -I directories inside this tree may be relocated. Original files are
    conservatively revalidated even though frozen bytes define the build.
    Native sources remain ordinary repository operands. Macro/absolute includes,
    filename directives and external file I/O are outside this narrow contract.
    """
    root: Path
    entries: tuple

    def __post_init__(self):
        root = Path(os.path.abspath(self.root))
        if root != root.resolve():
            raise ValueError('generated HDL root must not contain symlinks')
        entries = []
        names = set()
        for name, content in self.entries:
            _generated_name(name)
            if not isinstance(content, (bytes, bytearray)) or name in names:
                raise ValueError('generated HDL entries must have unique names and bytes values')
            names.add(name)
            entries.append((name, bytes(content)))
        if not entries:
            raise ValueError('generated HDL tree is empty')
        if any(parent.as_posix() in names for name in names for parent in Path(name).parents):
            raise ValueError('generated HDL file/directory collision')
        object.__setattr__(self, 'root', root)
        object.__setattr__(self, 'entries', tuple(sorted(entries)))

    @classmethod
    def capture(cls, directory):
        root = Path(os.path.abspath(directory))
        if root != root.resolve() or not root.is_dir():
            raise ValueError('generated HDL root must be a real directory without symlinks')
        entries = []
        for path in sorted(root.rglob('*')):
            if path.is_symlink():
                raise ValueError('generated HDL symlinks are unsupported: ' + str(path))
            if path.is_dir():
                continue
            name = _generated_name(path.relative_to(root).as_posix())
            if not path.is_file():
                raise ValueError('generated HDL requires regular files: ' + name)
            entries.append((name, path.read_bytes()))
        if not entries:
            raise ValueError('generated HDL tree is empty')
        return cls(root, tuple(entries))

    def validate(self):
        try:
            current = GeneratedSources.capture(self.root)
        except (OSError, ValueError) as error:
            raise RuntimeError('generated HDL inputs changed after capture') from error
        if current != self:
            raise RuntimeError('generated HDL inputs changed after capture')

    def name(self, path):
        path = Path(os.path.abspath(path))
        if path.is_relative_to(self.root):
            return '$GENERATED/' + path.relative_to(self.root).as_posix()
        return None

    def materialize(self, directory):
        for name, content in self.entries:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def validate_materialized(self, directory):
        try:
            current = GeneratedSources.capture(directory).entries
        except (OSError, ValueError) as error:
            raise RuntimeError('materialized generated HDL changed during compilation') from error
        if current != self.entries:
            raise RuntimeError('materialized generated HDL changed during compilation')


def _generated_operands(command, root, snapshot):
    """Audit the narrow generated-HDL command interface; return relocations."""
    snapshot.validate()
    if any(snapshot.name(root / name) is not None for name in ('rtl', 'tb')):
        raise ValueError('generated tree cannot contain repository RTL/testbench roots')
    relocations = {}
    entries = dict(snapshot.entries)
    values = ('--Mdir', '-o', '-j', '--top-module', '--prefix', '-CFLAGS')
    switches = ('--cc', '--exe', '--build', '--binary', '--timing', '--MMD')
    def checked(path):
        if '..' in Path(path).parts:
            raise ValueError('generated build paths must not contain parent traversal')
        path = Path(os.path.abspath(path if Path(path).is_absolute() else root / path))
        if path != path.resolve():
            raise ValueError('generated builds do not support symlink paths: ' + str(path))
        return path
    index = 1
    while index < len(command):
        arg = command[index]
        if arg in values:
            if index + 1 >= len(command):
                raise ValueError('missing cached build option value: ' + arg)
            value = command[index + 1]
            if arg not in ('--Mdir', '-o') and str(snapshot.root) in value:
                raise ValueError('generated paths must be complete source operands or joined -I')
            if arg == '-CFLAGS' and value not in ('-std=c++17', '-O2 -std=c++17'):
                raise ValueError('unsupported generated HDL native flags: ' + value)
            index += 2
            continue
        if arg in switches or arg.startswith(('-Wno-', '-G')):
            if str(snapshot.root) in arg:
                raise ValueError('embedded generated path is unsupported')
        elif arg.startswith('-I') and len(arg) > 2:
            path = checked(arg[2:])
            logical = snapshot.name(path)
            if logical is not None:
                relative = path.relative_to(snapshot.root).as_posix()
                if not path.is_dir() or not any(name.startswith(relative + '/') or relative == '.' for name in entries):
                    raise ValueError('generated include directory has no captured inputs')
                relocations[index] = ('-I', path.relative_to(snapshot.root))
            elif not path.is_relative_to(root) or not path.is_dir():
                raise ValueError('generated builds require repository or captured include directories')
        elif not arg.startswith('-'):
            path = checked(arg)
            logical = snapshot.name(path)
            if logical is not None:
                name = path.relative_to(snapshot.root).as_posix()
                if name not in entries:
                    raise ValueError('uncaptured generated source: ' + str(path))
                relocations[index] = ('', Path(name))
            elif not path.is_relative_to(root) or not path.is_file() or path.suffix not in (*_HDLS, '.cpp', '.cc'):
                raise ValueError('generated builds require tracked repository or captured source operands')
        else:
            raise ValueError('unsupported generated HDL build option: ' + arg)
        index += 1
    if not any(not prefix for prefix, name in relocations.values()):
        raise ValueError('generated build requires a captured source operand')
    for variable in ('CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS', 'LDLIBS',
                     'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH'):
        if os.environ.get(variable):
            raise ValueError('generated builds do not support injected native inputs: ' + variable)
    if len(shlex.split(os.environ.get('CXX', 'c++'))) != 1:
        raise ValueError('generated builds require a bare CXX executable')
    return relocations


def _check_generated_hdl(files, sources, includes, root, snapshot):
    """Reject path-sensitive HDL and unhashed/implicit include dependencies."""
    known = set(files)
    pending = list(sources) + [snapshot.root / name for name, content in snapshot.entries]
    visited = set()
    while pending:
        source = pending.pop()
        if source in visited:
            continue
        visited.add(source)
        if source.suffix not in _HDLS:
            continue
        name = snapshot.name(source)
        contents = (dict(snapshot.entries)[source.relative_to(snapshot.root).as_posix()].decode()
                    if name else source.read_text())
        contents = re.sub(r'/\*.*?\*/|//[^\n]*', '', contents, flags=re.S)
        if re.search(r'`(?:__FILE__|line)\b|\$(?:readmem[hb]|fopen)\b', contents):
            raise ValueError('path-sensitive HDL is unsupported in generated builds: ' + str(source))
        for directive in re.findall(r'^\s*`include\s+([^\n]+)', contents, re.M):
            literal = re.fullmatch(r'"([^"\\]+)"\s*', directive)
            if not literal:
                raise ValueError('generated builds require literal HDL includes: ' + str(source))
            name = literal[1]
            if Path(name).is_absolute() or any(part in ('', '.', '..') for part in name.split('/')):
                raise ValueError('unsafe generated HDL include: ' + name)
            candidates = [folder / name for folder in (source.parent, root, *includes)
                          if (folder / name).is_file()]
            if not candidates or any(path not in known or path != path.resolve() for path in candidates):
                raise ValueError('unhashed generated HDL include: ' + name)
            pending.extend(candidates)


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


def validate_hdl_dependencies(output, root, manifest, generated_directory=None):
    """Check Verilator's consumed input list against the pre-build fingerprint."""
    depfiles = list(output.glob('*__ver.d'))
    if not depfiles:
        raise RuntimeError('explicit dependency validation requires Verilator __ver.d output')
    def physical(name):
        if name.startswith('$GENERATED/'):
            return generated_directory / name[len('$GENERATED/'):]
        return Path(name.replace('$ROOT', str(root)))
    known = {physical(name).resolve(): value for name, value in manifest['files'].items()}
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
            logical = ('$GENERATED/' + path.relative_to(generated_directory).as_posix()
                       if generated_directory is not None and path.is_relative_to(generated_directory)
                       else str(path).replace(str(root), '$ROOT'))
            consumed.add(logical)
    return sorted(consumed)


def describe(command, root=ROOT, *, dependency_scope='repository', generated_sources=None):
    """Return portable build inputs, excluding only output names and job count.

    Repository scope conservatively hashes RTL/testbench trees. Explicit scope
    supports HDL-only --binary fixtures with listed sources and literal includes;
    it verifies compiler dependency output on publication. Response files and
    macro includes are not supported by explicit scope. GeneratedSources adds
    immutable HDL snapshots in repository scope; its original tree must remain
    unchanged. Path-sensitive HDL and generated native sources are unsupported.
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
    if generated_sources is not None:
        if dependency_scope != 'repository' or not isinstance(generated_sources, GeneratedSources):
            raise ValueError('generated HDL requires a GeneratedSources snapshot and repository scope')
        _generated_operands(command, root, generated_sources)
    def identity(path):
        return ((generated_sources.name(path) if generated_sources is not None else None)
                or str(path).replace(str(root), '$ROOT'))
    def contents(path):
        if generated_sources is not None and generated_sources.name(path) is not None:
            return dict(generated_sources.entries)[path.relative_to(generated_sources.root).as_posix()]
        return path.read_bytes()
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
            args.append('-I' + identity(Path(arg[2:])) if arg.startswith('-I')
                        else identity(Path(arg)) if resolve(arg).is_file()
                        else arg.replace(str(root), '$ROOT'))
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
    if generated_sources is not None:
        files.update(generated_sources.root / name for name, content in generated_sources.entries)
        _check_generated_hdl(files, sources, includes, root, generated_sources)
    # Only hashed headers can influence default normalisation. Ambiguous
    # selector names and expressions stay distinct rather than being guessed.
    constants = {}
    for header in sorted(files):
        if header.suffix not in ('.vh', '.svh'):
            continue
        for name, value in re.findall(r'localparam\s+integer\s+(\w+)\s*=\s*(\d+)\s*;', contents(header).decode()):
            constants.setdefault(name, set()).add(value)
    defaults = {}
    for source in sources:
        if source.suffix not in ('.v', '.sv'):
            continue
        match = re.search(r'\bmodule\s+' + re.escape(top) + r'\s*#\s*\((.*?)\)\s*\(',
                          re.sub(r'//[^\n]*', '', contents(source).decode()), re.S)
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
        'files': {identity(p.resolve()): hashlib.sha256(contents(p)).hexdigest()
                  for p in sorted(files)},
        'environment': {key: os.environ.get(key) for key in ENVIRONMENT},
        'toolchain': toolchain(),
    }
    if generated_sources is not None:
        manifest['generated_sources'] = {'schema': 1, 'files': {name: hashlib.sha256(content).hexdigest()
                                          for name, content in generated_sources.entries}}
    key = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return key, manifest


def build_model(command, *, root=ROOT, cache_dir=None, timeout=300,
                dependency_scope='repository', allow_build=True, generated_sources=None):
    """Build or reuse an immutable executable; raise on failed/stale builds."""
    root = Path(root).resolve()
    command = list(map(str, command))
    cache = Path(cache_dir).resolve() if cache_dir else root / 'obj' / 'test-cache'
    cache.mkdir(parents=True, exist_ok=True)
    def inputs():
        return describe(command, root, dependency_scope=dependency_scope,
                        generated_sources=generated_sources)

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
                    ((dependency_scope != 'explicit' and generated_sources is None) or
                     saved.get('validated_dependencies')) and
                    saved.get('executable_sha256') == digest(executable)):
                print(f'Verilator cache hit {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
                return executable
        if not allow_build or is_cache_only(root):
            raise CacheMiss(key, root)
        # An interrupted/invalid publication is disposable under the lock.
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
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
            generated_directory = None
            if generated_sources is not None:
                relocations = _generated_operands(command, root, generated_sources)
                generated_directory = stage / 'inputs'
                generated_sources.materialize(generated_directory)
                for index, (prefix, name) in relocations.items():
                    build[index] = prefix + str(generated_directory / name)
            if dependency_scope == 'explicit' or generated_sources is not None:
                build += ['--MMD']
            process = subprocess.run(build, cwd=root, capture_output=True, text=True, timeout=timeout)
            if process.returncode:
                raise RuntimeError(process.stdout + process.stderr)
            if inputs() != (key, manifest):
                raise RuntimeError('Verilator inputs changed during compilation; rerun the build')
            if generated_sources is not None:
                generated_sources.validate_materialized(generated_directory)
            validated = (validate_hdl_dependencies(output, root, manifest, generated_directory)
                         if dependency_scope == 'explicit' or generated_sources is not None else None)
            publish = stage / 'publish'
            publish.mkdir()
            shutil.copy2(output / 'sim', publish / 'sim')
            metadata_content = {'inputs': manifest, 'executable_sha256': digest(publish / 'sim'),
                                'validated_dependencies': validated}
            (publish / 'manifest.json').write_text(json.dumps(metadata_content, sort_keys=True, indent=2) + '\n')
            publish.rename(target)
        print(f'Verilator cache build {key[:12]} ({time.monotonic()-started:.3f}s)', flush=True)
        return executable
