"""Exercise build provenance and atomic reuse without invoking HDL tools."""
import multiprocessing
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from scripts import verilator_cache as cache


def concurrent_build(command, root, directory, start, results):
    """Fork inherits the fake compiler and tool identity from the parent."""
    start.wait(10)
    try:
        results.put(('ok', str(cache.build_model(command, root=root, cache_dir=directory))))
    except Exception as error:
        results.put(('error', repr(error)))


class TestVerilatorCache(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='transputer-cache-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'rtl').mkdir()
        (self.root / 'tb').mkdir()
        self.source = self.root / 'rtl' / 'top.v'
        self.header = self.root / 'rtl' / 'selectors.vh'
        self.harness = self.root / 'tb' / 'main.cpp'
        self.source.write_text('module t425_top #(parameter NORM_ALGORITHM = '
                               'NORMALIZER_SERIAL) (); endmodule\n')
        self.header.write_text('localparam integer NORMALIZER_SERIAL = 0;\n')
        self.harness.write_text('int main() { return 0; }\n')
        self.command = ['verilator', '--cc', '--exe', '--build', '-j', '2',
                        '--top-module', 't425_top', '--Mdir', str(self.root / 'output'),
                        str(self.source), str(self.harness)]
        self.directory = self.root / 'cache'
        self.identity = mock.patch.object(cache, 'toolchain', return_value={'version': 'fixture-1'})
        self.toolchain = self.identity.start()
        self.addCleanup(self.identity.stop)

    def describe(self, command=None):
        return cache.describe(command or self.command, self.root)

    def build(self):
        return cache.build_model(self.command, root=self.root, cache_dir=self.directory)

    @staticmethod
    def compiler(command, **kwargs):
        output = Path(command[command.index('--Mdir') + 1])
        output.mkdir(parents=True)
        executable = output / command[command.index('-o') + 1]
        executable.write_text('#!/bin/sh\nexit 0\n')
        executable.chmod(0o755)
        return subprocess.CompletedProcess(command, 0, '', '')

    def test_relative_cache_returns_absolute_executable_for_private_runtime_cwd(self):
        relative = os.path.relpath(self.directory, Path.cwd())
        runtime = self.root / 'private-runtime'
        runtime.mkdir()
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            cold = cache.build_model(self.command, root=self.root, cache_dir=relative)
            warm = cache.build_model(self.command, root=self.root, cache_dir=relative,
                                     allow_build=False)
            self.assertEqual(cold, warm)
            self.assertTrue(cold.is_absolute())
            self.assertEqual(cold.parent.parent, self.directory)
            for executable in (cold, warm):
                with subprocess.Popen([str(executable)], cwd=runtime) as process:
                    self.assertEqual(process.wait(timeout=10), 0)
            self.assertEqual(compiler.call_count, 1)
            command = compiler.call_args.args[0]
            self.assertTrue(Path(command[command.index('--Mdir') + 1]).is_absolute())

    def test_invalid_key_path_shapes_rebuild_without_following_symlinks(self):
        key, _ = self.describe()
        for shape in ('file', 'directory_symlink', 'dangling_symlink'):
            with self.subTest(shape=shape):
                directory = self.directory / shape
                directory.mkdir(parents=True)
                target = directory / key
                outside = self.root / ('outside-' + shape)
                if shape == 'file':
                    target.write_text('invalid entry')
                elif shape == 'directory_symlink':
                    outside.mkdir()
                    (outside / 'sentinel').write_text('preserve')
                    target.symlink_to(outside, target_is_directory=True)
                else:
                    target.symlink_to(outside, target_is_directory=True)
                with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
                    with self.assertRaises(cache.CacheMiss):
                        cache.build_model(self.command, root=self.root, cache_dir=directory,
                                          allow_build=False)
                    compiler.assert_not_called()
                    if shape == 'file':
                        self.assertEqual(target.read_text(), 'invalid entry')
                    else:
                        self.assertEqual(target.readlink(), outside)
                    self.assertFalse(list(directory.glob('.build-*')))
                    executable = cache.build_model(self.command, root=self.root, cache_dir=directory)
                    self.assertFalse(target.is_symlink())
                    self.assertTrue(executable.is_file())
                    self.assertEqual(cache.build_model(self.command, root=self.root,
                                                      cache_dir=directory, allow_build=False), executable)
                    self.assertEqual(compiler.call_count, 1)
                if shape == 'directory_symlink':
                    self.assertEqual({path.name for path in outside.iterdir()}, {'sentinel'})
                    self.assertEqual((outside / 'sentinel').read_text(), 'preserve')
                else:
                    self.assertFalse(outside.exists())
                self.assertFalse(list(directory.glob('.build-*')))

    def test_source_header_and_harness_contents_invalidate(self):
        baseline, _ = self.describe()
        for path in (self.source, self.header, self.harness):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'// changed input\n')
                self.assertNotEqual(baseline, self.describe()[0])
                path.write_bytes(original)
                self.assertEqual(baseline, self.describe()[0])

    def test_cache_only_miss_cannot_compile_or_remove_invalid_entry(self):
        key, _ = self.describe()
        target = self.directory / key
        target.mkdir(parents=True)
        (target / 'manifest.json').write_text('incomplete')
        with mock.patch.object(cache.subprocess, 'run') as compiler:
            with self.assertRaises(cache.CacheMiss) as missing:
                cache.build_model(self.command, root=self.root, cache_dir=self.directory, allow_build=False)
        compiler.assert_not_called()
        self.assertEqual(missing.exception.key, key)
        self.assertTrue((target / 'manifest.json').exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_cache_only_validates_hits_and_refuses_corrupt_executable(self):
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            executable = self.build()
            self.assertEqual(cache.build_model(self.command, root=self.root,
                                              cache_dir=self.directory, allow_build=False), executable)
            executable.write_text('corrupt')
            with self.assertRaises(cache.CacheMiss):
                cache.build_model(self.command, root=self.root, cache_dir=self.directory, allow_build=False)
            self.assertEqual(compiler.call_count, 1)

    def test_inherited_cache_policy_scopes_real_root_and_preserves_fingerprint(self):
        baseline = self.describe()
        with mock.patch.dict(cache.os.environ, {cache.CACHE_ONLY_ENV: '1'}):
            self.assertEqual(self.describe(), baseline)
            # Intentional fake-cache builds remain exercised by CI unit tests.
            with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler):
                self.build()
            self.source.write_text(self.source.read_text() + '// changed\n')
            with mock.patch.object(cache, 'ROOT', self.root), mock.patch.object(cache.subprocess, 'run') as compiler:
                with self.assertRaises(cache.CacheMiss):
                    self.build()
                compiler.assert_not_called()

    def test_flags_parameters_environment_and_toolchain_invalidate(self):
        baseline, _ = self.describe()
        for flag in ('-CFLAGS', '-LDFLAGS', '-Wno-fatal', '-GNORM_ALGORITHM=1'):
            command = self.command + ([flag, '-O3'] if flag in ('-CFLAGS', '-LDFLAGS') else [flag])
            with self.subTest(flag=flag):
                self.assertNotEqual(baseline, self.describe(command)[0])
        for variable in cache.ENVIRONMENT:
            with self.subTest(environment=variable), mock.patch.dict(
                    cache.os.environ, {variable: 'cache-test-distinct-value'}):
                self.assertNotEqual(baseline, self.describe()[0])
        self.toolchain.return_value = {'version': 'fixture-2'}
        self.assertNotEqual(baseline, self.describe()[0])

    def test_explicit_default_shares_omitted_default(self):
        self.assertEqual(self.describe(), self.describe(self.command + ['-GNORM_ALGORITHM=0']))
        self.assertNotEqual(self.describe()[0],
                            self.describe(self.command + ['-GNORM_ALGORITHM=1'])[0])

    def test_output_directory_name_and_job_count_do_not_change_inputs(self):
        changed = self.command[:]
        changed[changed.index('--Mdir') + 1] = str(self.root / 'different-output')
        changed[changed.index('-j') + 1] = '8'
        changed += ['-o', 'different-executable']
        self.assertEqual(self.describe(), self.describe(changed))

    def test_relative_sources_are_resolved_from_build_root(self):
        relative = self.command[:]
        relative[-2:] = ['rtl/top.v', 'tb/main.cpp']
        # Build subprocesses execute in root even when the caller does not.
        self.assertEqual(self.describe(), self.describe(relative))

    def test_external_include_header_is_hashed(self):
        with tempfile.TemporaryDirectory(prefix='transputer-cache-include-') as directory:
            header = Path(directory) / 'external.h'
            header.write_text('#define EXTERNAL 1\n')
            command = self.command + ['-I' + directory]
            baseline, _ = self.describe(command)
            header.write_text('#define EXTERNAL 2\n')
            self.assertNotEqual(baseline, self.describe(command)[0])

    def test_successful_build_reuses_verified_executable(self):
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            executable = self.build()
            self.assertTrue(executable.is_file())
            self.assertTrue(executable.stat().st_mode & 0o111)
            self.assertEqual(executable, self.build())
            self.assertEqual(compiler.call_count, 1)
            self.assertTrue((executable.parent / 'manifest.json').is_file())

    def test_failed_build_never_publishes_and_retry_can_succeed(self):
        key, _ = self.describe()
        failure = subprocess.CompletedProcess(self.command, 1, 'compile failed', 'diagnostic')
        with mock.patch.object(cache.subprocess, 'run', return_value=failure):
            with self.assertRaisesRegex(RuntimeError, 'compile failed.*diagnostic'):
                self.build()
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler):
            self.assertTrue(self.build().is_file())

    def test_inputs_modified_during_compilation_never_publish(self):
        key, _ = self.describe()

        def changing_compiler(command, **kwargs):
            result = self.compiler(command, **kwargs)
            self.header.write_text('localparam integer NORMALIZER_SERIAL = 1;\n')
            return result

        with mock.patch.object(cache.subprocess, 'run', side_effect=changing_compiler):
            with self.assertRaisesRegex(RuntimeError, 'inputs changed during compilation'):
                self.build()
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_corrupt_executable_is_rebuilt(self):
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            executable = self.build()
            expected = executable.read_bytes()
            executable.write_text('corrupted executable')
            self.assertEqual(executable, self.build())
            self.assertEqual(executable.read_bytes(), expected)
            self.assertEqual(compiler.call_count, 2)

    def test_malformed_manifest_is_rebuilt(self):
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            executable = self.build()
            (executable.parent / 'manifest.json').write_text('{interrupted JSON')
            self.assertEqual(executable, self.build())
            self.assertEqual(compiler.call_count, 2)

    def test_non_executable_cache_entry_is_rebuilt(self):
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler) as compiler:
            executable = self.build()
            executable.chmod(0o644)
            self.assertEqual(executable, self.build())
            self.assertTrue(executable.stat().st_mode & 0o111)
            self.assertEqual(compiler.call_count, 2)

    def test_inputs_changed_while_waiting_for_hit_are_rejected(self):
        context = multiprocessing.get_context('fork')
        described = context.Event()
        start = context.Event()
        start.set()
        results = context.Queue()
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler):
            executable = self.build()
        original_describe = cache.describe

        def signal_description(*args, **kwargs):
            description = original_describe(*args, **kwargs)
            described.set()
            return description

        lock_path = self.directory / (executable.parent.name + '.lock')
        with lock_path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with mock.patch.object(cache, 'describe', side_effect=signal_description):
                worker = context.Process(target=concurrent_build,
                         args=(self.command, self.root, self.directory, start, results))
                worker.start()
            try:
                self.assertTrue(described.wait(10))
                self.header.write_text('localparam integer NORMALIZER_SERIAL = 1;\n')
                fcntl.flock(lock, fcntl.LOCK_UN)
                status, detail = results.get(timeout=15)
                worker.join(timeout=15)
                self.assertEqual(worker.exitcode, 0)
                self.assertEqual(status, 'error', detail)
                self.assertIn('changed', detail)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
                if worker.is_alive():
                    worker.terminate()
                worker.join()
                results.close()
                results.join_thread()

    def test_same_key_concurrent_builders_compile_once(self):
        context = multiprocessing.get_context('fork')
        count = context.Value('i', 0)
        start = context.Event()
        results = context.Queue()

        def slow_compiler(command, **kwargs):
            with count.get_lock():
                count.value += 1
            time.sleep(0.15)
            return self.compiler(command, **kwargs)

        with mock.patch.object(cache.subprocess, 'run', side_effect=slow_compiler):
            workers = [context.Process(target=concurrent_build,
                       args=(self.command, self.root, self.directory, start, results))
                       for _ in range(3)]
            try:
                for worker in workers:
                    worker.start()
                start.set()
                observed = [results.get(timeout=15) for _ in workers]
                for worker in workers:
                    worker.join(timeout=15)
                    self.assertEqual(worker.exitcode, 0)
            finally:
                for worker in workers:
                    if worker.is_alive():
                        worker.terminate()
                    worker.join()
                results.close()
                results.join_thread()
        self.assertTrue(all(status == 'ok' for status, _ in observed), observed)
        self.assertEqual(len({path for _, path in observed}), 1)
        self.assertEqual(count.value, 1)
        self.assertFalse(list(self.directory.glob('.build-*')))


class TestGeneratedVerilatorCache(unittest.TestCase):
    """Relocated HDL snapshots retain actual private inputs and provenance."""
    setUp = TestVerilatorCache.setUp
    compiler = staticmethod(TestVerilatorCache.compiler)

    def configure(self, name='fixture'):
        tree = self.root / name
        (tree / 'rtl/nested').mkdir(parents=True)
        (tree / 'rtl/top.v').write_text('`include "nested/local.vh"\n'
                                      '`include "selectors.vh"\n' + self.source.read_text())
        (tree / 'rtl/nested/local.vh').write_text('// local captured header\n')
        (tree / 'rtl/unlisted.v').write_text('module unused; endmodule\n')
        self.native_header = self.harness.with_suffix('.h')
        self.native_header.write_text('// native tracked header\n')
        command = self.command[:-2] + ['-I' + str(self.root / 'rtl'),
                  '-I' + str(tree / 'rtl'), str(tree / 'rtl/top.v'), str(self.harness)]
        return tree, command, cache.GeneratedSources.capture(tree)

    def describe(self, command, snapshot):
        return cache.describe(command, self.root, generated_sources=snapshot)

    def build(self, command, snapshot, **kwargs):
        return cache.build_model(command, root=self.root, cache_dir=self.directory,
                                 generated_sources=snapshot, **kwargs)

    def generated_compiler(self, command, **kwargs):
        result = self.compiler(command, **kwargs)
        output = Path(command[command.index('--Mdir') + 1])
        private = output.parent / 'inputs'
        self.assertTrue(private.is_dir())
        self.assertIn('--MMD', command)
        self.assertIn(str(private / 'rtl/top.v'), command)
        self.assertIn('-I' + str(private / 'rtl'), command)
        self.assertIn(str(self.harness), command)
        self.assertEqual((private / 'rtl/nested/local.vh').read_text(), '// local captured header\n')
        inputs = [*private.rglob('*.v'), *private.rglob('*.vh'), self.header,
                  self.harness, self.native_header]
        (output / 'Vt425_top__ver.d').write_text('model.cpp: ' +
            ' '.join(str(path).replace(' ', '\\ ') for path in inputs) + '\n')
        return result

    def test_equal_relocated_trees_reuse_private_build_and_cache_only_hit(self):
        first, command, snapshot = self.configure()
        second, other, relocated = self.configure('relocated')
        self.assertEqual(self.describe(command, snapshot), self.describe(other, relocated))
        _, manifest = self.describe(command, snapshot)
        self.assertNotIn(str(first), str(manifest))
        self.assertIn('$GENERATED/rtl/unlisted.v', manifest['files'])
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.generated_compiler) as compiler:
            executable = self.build(command, snapshot)
            self.assertEqual(self.build(other, relocated, allow_build=False), executable)
            self.assertEqual(compiler.call_count, 1)
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_source_header_variant_layout_and_order_invalidate(self):
        tree, command, snapshot = self.configure()
        baseline = self.describe(command, snapshot)[0]
        for path in (tree / 'rtl/top.v', tree / 'rtl/nested/local.vh', tree / 'rtl/unlisted.v',
                     self.header, self.native_header):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original + b'// changed\n')
                fresh = cache.GeneratedSources.capture(tree)
                self.assertNotEqual(baseline, self.describe(command, fresh)[0])
                path.write_bytes(original)
        changed = command[:-2] + command[-2:][::-1]
        self.assertNotEqual(baseline, self.describe(changed, snapshot)[0])
        variant = tree / 'slow.v'
        variant.write_bytes((tree / 'rtl/top.v').read_bytes().replace(b'nested/local.vh', b'rtl/nested/local.vh'))
        self.assertNotEqual(baseline, self.describe(command[:-2] + [str(variant), command[-1]],
                            cache.GeneratedSources.capture(tree))[0])

    def test_snapshot_is_immutable_and_original_mutation_is_rejected(self):
        tree, command, snapshot = self.configure()
        with self.assertRaises(AttributeError):
            snapshot.entries += (('extra.v', b'module extra; endmodule'),)
        original = dict(snapshot.entries)['rtl/top.v']
        (tree / 'rtl/top.v').write_bytes(original + b'// changed\n')
        self.assertEqual(dict(snapshot.entries)['rtl/top.v'], original)
        with self.assertRaisesRegex(RuntimeError, 'changed after capture'):
            self.describe(command, snapshot)

    def test_direct_snapshot_construction_copies_mutable_inputs(self):
        tree, command, snapshot = self.configure()
        content = bytearray(b'module isolated; endmodule\n')
        entries = [['isolated.v', content]]
        frozen = cache.GeneratedSources(tree, entries)
        content[:] = b'changed'
        entries.clear()
        self.assertEqual(frozen.entries, (('isolated.v', b'module isolated; endmodule\n'),))

    def test_unused_repository_path_sensitive_sources_stay_conservatively_hashed(self):
        _, command, snapshot = self.configure()
        baseline = self.describe(command, snapshot)[0]
        unused = self.root / 'tb/unused.sv'
        unused.write_text('module unused; initial $readmemh("image", memory); endmodule\n')
        changed = self.describe(command, snapshot)[0]
        self.assertNotEqual(baseline, changed)
        unused.write_text(unused.read_text() + '// changed unused source\n')
        self.assertNotEqual(changed, self.describe(command, snapshot)[0])

    def test_cache_only_miss_does_not_materialize_or_compile(self):
        _, command, snapshot = self.configure()
        with mock.patch.object(cache.GeneratedSources, 'materialize') as materialize, \
             mock.patch.object(cache.subprocess, 'run') as compiler:
            with self.assertRaises(cache.CacheMiss):
                self.build(command, snapshot, allow_build=False)
        compiler.assert_not_called()
        materialize.assert_not_called()
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_mutation_or_failed_build_never_publishes_and_cleans_stage(self):
        tree, command, snapshot = self.configure()
        key = self.describe(command, snapshot)[0]
        for target in ('original', 'private', 'failed', 'undeclared'):
            with self.subTest(target=target):
                original = (tree / 'rtl/top.v').read_bytes()
                def compiler(argv, **kwargs):
                    result = self.generated_compiler(argv, **kwargs)
                    output = Path(argv[argv.index('--Mdir') + 1])
                    if target == 'original':
                        (tree / 'rtl/top.v').write_bytes(original + b'// mutation\n')
                    if target == 'private':
                        (output.parent / 'inputs/rtl/top.v').write_bytes(b'// mutation\n')
                    if target == 'undeclared':
                        extra = self.root / 'unhashed.v'
                        extra.write_text('module hidden; endmodule\n')
                        with (output / 'Vt425_top__ver.d').open('a') as stream:
                            stream.write(str(extra) + '\n')
                    return (subprocess.CompletedProcess(argv, 1, 'failed', '')
                            if target == 'failed' else result)
                with mock.patch.object(cache.subprocess, 'run', side_effect=compiler):
                    with self.assertRaises(RuntimeError):
                        self.build(command, snapshot)
                (tree / 'rtl/top.v').write_bytes(original)
                self.assertFalse((self.directory / key).exists())
                self.assertFalse(list(self.directory.glob('.build-*')))

    def test_original_tree_change_while_waiting_for_lock_is_rejected(self):
        tree, command, snapshot = self.configure()
        def lock(*args):
            (tree / 'rtl/top.v').write_text('// changed while waiting\n')
        with mock.patch.object(cache.fcntl, 'flock', side_effect=lock), \
             mock.patch.object(cache.subprocess, 'run') as compiler:
            with self.assertRaisesRegex(RuntimeError, 'changed after capture'):
                self.build(command, snapshot)
        compiler.assert_not_called()
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_missing_compiler_dependency_output_prevents_publication(self):
        _, command, snapshot = self.configure()
        key = self.describe(command, snapshot)[0]
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler):
            with self.assertRaisesRegex(RuntimeError, '__ver.d'):
                self.build(command, snapshot)
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_source_parent_shadow_header_changes_identity(self):
        tree, command, snapshot = self.configure()
        baseline = self.describe(command, snapshot)[0]
        (tree / 'rtl/selectors.vh').write_bytes(self.header.read_bytes())
        self.assertNotEqual(baseline, self.describe(command, cache.GeneratedSources.capture(tree))[0])

    def test_unsafe_paths_symlinks_collisions_and_generated_native_files_rejected(self):
        tree, command, snapshot = self.configure()
        for name in ('../bad.v', '/bad.v', 'rtl//bad.v', 'rtl/./bad.v', 'bad\\name.v', 'driver.cpp'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                cache.GeneratedSources(tree, ((name, b'content'),))
        with self.assertRaisesRegex(ValueError, 'unique'):
            cache.GeneratedSources(tree, (('same.v', b'a'), ('same.v', b'b')))
        with self.assertRaisesRegex(ValueError, 'collision'):
            cache.GeneratedSources(tree, (('same.v', b'a'), ('same.v/child.v', b'b')))
        (tree / 'driver.cpp').write_text('native source')
        with self.assertRaises(ValueError):
            cache.GeneratedSources.capture(tree)
        (tree / 'driver.cpp').unlink()
        (tree / 'alias.v').symlink_to(tree / 'rtl/top.v')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            cache.GeneratedSources.capture(tree)

    def test_injected_options_and_path_sensitive_hdl_are_rejected(self):
        tree, command, snapshot = self.configure()
        for flags in (['-f', str(tree / 'rtl/top.v')], ['@inputs.rsp'], ['-y', str(tree)],
                      ['-CFLAGS', '-include ' + str(tree / 'rtl/top.v')], ['-I', str(tree)]):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.describe(command + flags, snapshot)
        for variable in ('CPATH', 'CFLAGS'):
            with mock.patch.dict(cache.os.environ, {variable: str(tree)}), self.assertRaises(ValueError):
                self.describe(command, snapshot)
        original = (tree / 'rtl/top.v').read_bytes()
        for directive in ('`include "../outside.vh"', '`include "/absolute.vh"',
                          '`include MACRO', '`__FILE__', '`line 2 "name.v" 0',
                          '$readmemh("file", mem);'):
            with self.subTest(directive=directive):
                (tree / 'rtl/top.v').write_bytes(original + directive.encode() + b'\n')
                with self.assertRaises(ValueError):
                    self.describe(command, cache.GeneratedSources.capture(tree))
        (tree / 'rtl/top.v').write_bytes(original + b'// `__FILE__\n/* `include MACRO */\n')
        self.describe(command, cache.GeneratedSources.capture(tree))


class TestExplicitVerilatorCache(unittest.TestCase):
    """Standalone static HDL builds retain only their proven dependency closure."""
    setUp = TestVerilatorCache.setUp
    compiler = staticmethod(TestVerilatorCache.compiler)

    def configure(self):
        self.command = [arg for arg in self.command
                        if arg not in ('--cc', '--exe', '--build', str(self.harness))]
        self.command.insert(1, '--binary')
        self.command.insert(2, '--timing')
        self.source.write_text('`include "selectors.vh"\n' + self.source.read_text())
        self.nested = self.root / 'rtl' / 'nested' / 'deeper file.vh'
        self.nested.parent.mkdir()
        self.nested.write_text('// nested dependency\n')
        self.header.write_text('`include "nested/deeper file.vh"\n' + self.header.read_text())

    def describe(self, command=None):
        return cache.describe(command or self.command, self.root,
                              dependency_scope='explicit')

    def build(self):
        return cache.build_model(self.command, root=self.root,
                                 cache_dir=self.directory, dependency_scope='explicit')

    @staticmethod
    def make_escape(path):
        return str(path).replace('\\', '\\\\').replace('$', '$$').replace(' ', '\\ ').replace('#', '\\#')

    def explicit_compiler(self, command, **kwargs):
        result = self.compiler(command, **kwargs)
        output = Path(command[command.index('--Mdir') + 1])
        generated = output / 'Vt425_top.cpp'
        generated.write_text('// generated model\n')
        inputs = (self.source, self.header, self.nested, generated)
        (output / 'Vt425_top__ver.d').write_text(
            self.make_escape(output / 'Vt425_top.cpp') + ': ' +
            ' \\\n  '.join(self.make_escape(path) for path in inputs) + '\n')
        return result

    def test_unrelated_sources_do_not_invalidate(self):
        self.configure()
        baseline = self.describe()
        for filename in ('rtl/unrelated.v', 'tb/unrelated.sv', 'tb/unrelated.cpp'):
            path = self.root / filename
            path.write_text('// unrelated input\n')
            self.assertEqual(baseline, self.describe(), filename)
            path.write_text('// changed unrelated input\n')
            self.assertEqual(baseline, self.describe(), filename)

    def test_used_source_header_and_nested_include_invalidate(self):
        self.configure()
        baseline = self.describe()
        for path in (self.source, self.header, self.nested):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'// changed dependency\n')
                self.assertNotEqual(baseline[0], self.describe()[0])
                path.write_bytes(original)
                self.assertEqual(baseline, self.describe())

    def test_parameters_flags_environment_and_toolchain_invalidate(self):
        self.configure()
        baseline = self.describe()[0]
        for flag in ('-GNORM_ALGORITHM=1', '-Wno-fatal'):
            self.assertNotEqual(baseline, self.describe(self.command + [flag])[0])
        for variable in cache.ENVIRONMENT:
            with self.subTest(environment=variable), mock.patch.dict(
                    cache.os.environ, {variable: 'explicit-cache-distinct-value'}):
                if variable in ('CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS', 'LDLIBS',
                                'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH'):
                    with self.assertRaises(ValueError):
                        self.describe()
                else:
                    self.assertNotEqual(baseline, self.describe()[0])
        self.toolchain.return_value = {'version': 'fixture-2'}
        self.assertNotEqual(baseline, self.describe()[0])

    def test_new_include_shadow_invalidates(self):
        self.configure()
        baseline = self.describe()[0]
        # A new root candidate may change Verilator's include resolution.
        (self.root / 'selectors.vh').write_text('// newly shadowing header\n')
        self.assertNotEqual(baseline, self.describe()[0])

    def test_include_directory_header_invalidation(self):
        self.configure()
        include = self.root / 'include'
        include.mkdir()
        header = include / 'external.vh'
        header.write_text('// external header\n')
        self.source.write_text('`include "external.vh"\n' + self.source.read_text())
        command = self.command + ['-I' + str(include)]
        baseline = self.describe(command)[0]
        header.write_text('// external header changed\n')
        self.assertNotEqual(baseline, self.describe(command)[0])

    def test_missing_or_macro_includes_fail_closed(self):
        self.configure()
        original = self.source.read_text()
        for directive in ('`include "missing.vh"', '`include HEADER_MACRO'):
            with self.subTest(directive=directive):
                self.source.write_text(directive + '\n' + original)
                with self.assertRaises(ValueError):
                    self.describe()

    def test_symlink_lookup_fails_closed(self):
        self.configure()
        alias = self.root / 'alias'
        alias.symlink_to(self.source.parent, target_is_directory=True)
        commands = (self.command + ['-I' + str(alias)],
                    [str(alias / self.source.name) if arg == str(self.source) else arg
                     for arg in self.command])
        for command in commands:
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, 'symlink'):
                self.describe(command)
        original = self.nested.read_bytes()
        self.nested.unlink()
        target = self.root / 'target.vh'
        target.write_bytes(original)
        self.nested.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.describe()

    def test_non_static_hdl_build_inputs_fail_closed(self):
        self.configure()
        for command in (self.command + [str(self.harness)],
                        [arg for arg in self.command if arg != '--binary']):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.describe(command)

    def test_injected_native_inputs_fail_closed(self):
        self.configure()
        for options in (['-CFLAGS', '-include /tmp/forced.h'],
                        ['-LDFLAGS', '/tmp/extra.a'], ['--compiler', 'clang'],
                        ['--pipe-filter', '/tmp/filter'], ['--make', 'cmake']):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.describe(self.command + options)
        with mock.patch.dict(cache.os.environ, {'CXX': 'wrapper /tmp/config'}):
            with self.assertRaises(ValueError):
                self.describe()

    def test_dependency_modes_have_distinct_keys(self):
        self.configure()
        self.assertNotEqual(self.describe()[0],
                            cache.describe(self.command, self.root)[0])
        with self.assertRaises(ValueError):
            cache.describe(self.command, self.root, dependency_scope='unknown')

    def test_verified_explicit_build_and_hit(self):
        self.configure()
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.explicit_compiler) as compiler:
            executable = self.build()
            self.assertTrue(executable.is_file())
            self.assertEqual(executable, self.build())
            self.assertEqual(compiler.call_count, 1)
            self.assertTrue((executable.parent / 'manifest.json').is_file())

    def test_missing_dependency_file_never_publishes(self):
        self.configure()
        key = self.describe()[0]
        with mock.patch.object(cache.subprocess, 'run', side_effect=self.compiler):
            with self.assertRaises(RuntimeError):
                self.build()
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_unlisted_discovered_source_never_publishes(self):
        self.configure()
        extra = self.root / 'rtl' / 'auto_discovered.v'
        extra.write_text('module auto_discovered; endmodule\n')
        key = self.describe()[0]

        def discovering_compiler(command, **kwargs):
            result = self.explicit_compiler(command, **kwargs)
            output = Path(command[command.index('--Mdir') + 1])
            with (output / 'Vt425_top__ver.d').open('a') as stream:
                stream.write(self.make_escape(output / 'Vt425_top.cpp') + ': ' +
                             self.make_escape(extra) + '\n')
            return result

        with mock.patch.object(cache.subprocess, 'run', side_effect=discovering_compiler):
            with self.assertRaises(RuntimeError):
                self.build()
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_explicit_inputs_changed_during_build_never_publish(self):
        self.configure()
        key = self.describe()[0]

        def changing_compiler(command, **kwargs):
            result = self.explicit_compiler(command, **kwargs)
            self.nested.write_text('// changed while compiling\n')
            return result

        with mock.patch.object(cache.subprocess, 'run', side_effect=changing_compiler):
            with self.assertRaisesRegex(RuntimeError, 'inputs changed during compilation'):
                self.build()
        self.assertFalse((self.directory / key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))


class TestVerilatorToolchain(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='transputer-toolchain-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.runtime = self.root / 'share/verilator/include'
        self.runtime.mkdir(parents=True)
        (self.runtime / 'verilated.h').write_text('// native runtime\n')
        (self.runtime / 'verilated_std.sv').write_text('// HDL runtime\n')
        self.binaries = self.root / 'bin'
        self.binaries.mkdir()
        for name in ('verilator', 'verilator_bin', 'c++', 'make'):
            (self.binaries / name).write_text(name)
        # Verilator 5.020 reports both its compiled default and an empty
        # environment assignment. This is the hosted Ubuntu failure layout.
        self.version = f'''Verilator 5.020 2024-01-01 rev (Debian 5.020-1)

Summary of configuration:
  Compiled in defaults if not in environment:
    VERILATOR_ROOT     = {self.runtime.parent}
    SystemC system-wide = 1

Environment:
    VERILATOR_BIN      =
    VERILATOR_ROOT     =

Supported features (compiled-in or forced by environment):
    COROUTINES         = 1
'''
        for patcher in (mock.patch.dict(cache.os.environ, {}, clear=True),
                        mock.patch.object(cache.platform, 'platform', return_value='fixture platform'),
                        mock.patch.object(cache.shutil, 'which',
                                          side_effect=lambda name: str(self.binaries / name)),
                        mock.patch.object(cache.subprocess, 'run', side_effect=self.identify)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def identify(self, command, **kwargs):
        return subprocess.CompletedProcess(command, 0,
                                           self.version if command == ['verilator', '-V']
                                           else 'fixture version\n', '')

    def test_empty_environment_assignment_keeps_compiled_runtime_and_hashes(self):
        identity = cache.toolchain()
        self.assertEqual(identity['verilator_runtime_root'], str(self.runtime))
        self.assertEqual(identity['verilator_runtime'], {
            name: cache.digest(self.runtime / name)
            for name in ('verilated.h', 'verilated_std.sv')})
        output = self.root / 'generated'
        output.mkdir()
        runtime_source = self.runtime / 'verilated_std.sv'
        (output / 'Vfixture__ver.d').write_text(f'Vfixture.cpp: {runtime_source}\n')
        manifest = {'files': {}, 'toolchain': identity}
        self.assertEqual(cache.validate_hdl_dependencies(output, self.root, manifest),
                         ['$ROOT/share/verilator/include/verilated_std.sv'])
        runtime_source.write_text('// changed HDL runtime\n')
        self.assertNotEqual(identity['verilator_runtime'], cache.toolchain()['verilator_runtime'])
        with self.assertRaisesRegex(RuntimeError, 'changed'):
            cache.validate_hdl_dependencies(output, self.root, manifest)

    def test_explicit_environment_root_overrides_compiled_default(self):
        override = self.root / 'override/include'
        override.mkdir(parents=True)
        (override / 'verilated.h').write_text('// alternate native runtime\n')
        (override / 'verilated_std.sv').write_text('// alternate HDL runtime\n')
        with mock.patch.dict(cache.os.environ, {'VERILATOR_ROOT': str(override.parent)}):
            identity = cache.toolchain()
        self.assertEqual(identity['verilator_runtime_root'], str(override))
        self.assertEqual(identity['verilator_runtime']['verilated_std.sv'],
                         cache.digest(override / 'verilated_std.sv'))

    def test_invalid_or_unreported_runtime_fails_clearly(self):
        empty = self.root / 'empty/include'
        empty.mkdir(parents=True)
        for root in (self.root / 'missing', empty.parent, empty):
            with self.subTest(root=root), mock.patch.dict(
                    cache.os.environ, {'VERILATOR_ROOT': str(root)}):
                with self.assertRaisesRegex(RuntimeError, 'Invalid Verilator runtime include directory'):
                    cache.toolchain()
        self.version = 'Environment:\n    VERILATOR_ROOT =\n\nSupported features:\n'
        with self.assertRaisesRegex(RuntimeError, 'Cannot determine Verilator runtime root'):
            cache.toolchain()


if __name__ == '__main__':
    unittest.main()
