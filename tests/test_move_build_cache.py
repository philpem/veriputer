"""Fixed MOVE bundle provenance, generation and publication without compilers."""
import hashlib
import multiprocessing
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from scripts import move_build_cache as bundle

ROOT = Path(__file__).resolve().parents[1]


def concurrent_build(root, directory, start, results):
    start.wait(10)
    try:
        family = bundle.build_bundle(root=root, cache_dir=directory)
        results.put(('ok', str(family['real'])))
    except Exception as error:
        results.put(('error', repr(error)))


class TestMoveBuildCache(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='move-cache-unit-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'rtl/t425').mkdir(parents=True)
        (self.root / 'tb').mkdir()
        self.source = self.root / 'rtl/t425/top.v'
        self.source.write_text('module t425_top; endmodule\n')
        self.driver = self.root / 'tb/tb_t425.cpp'
        self.driver.write_bytes((ROOT / 'tb/tb_t425.cpp').read_bytes())
        self.observer_header = self.root / 'tb/fp_observer.h'
        self.observer_header.write_bytes((ROOT / 'tb/fp_observer.h').read_bytes())
        self.header = self.root / 'tb/scoreboard.h'
        self.header.write_text('// native header\n')
        for name in ('wake', 'reset'):
            (self.root / f'tb/tb_t425_move_{name}.cpp').write_text('#include "scoreboard.h"\n')
        self.native = self.root / 'g++'
        self.native.write_text('fixture g++ bytes')
        self.implementation = self.root / 'implementation.py'
        self.implementation.write_text('# MOVE build implementation\n')
        self.runtime = self.root / 'runtime/include'
        self.runtime.mkdir(parents=True)
        self.identity = {'verilator_runtime_root': str(self.runtime), 'version': 'fixture-one'}
        self.native_version = 'fixture g++ version\n'
        self.commands = []
        for patch in (mock.patch.object(bundle, 'all_sources', return_value=[self.source]),
                      mock.patch.object(bundle.cache, 'toolchain', side_effect=lambda: dict(self.identity)),
                      mock.patch.object(bundle.shutil, 'which', return_value=str(self.native)),
                      mock.patch.object(bundle, '__file__', str(self.implementation)),
                      mock.patch.object(bundle.subprocess, 'run', side_effect=self.compiler)):
            patch.start()
            self.addCleanup(patch.stop)
        self.directory = self.root / 'cache'

    def compiler(self, command, **options):
        if command == ['g++', '--version']:
            return subprocess.CompletedProcess(command, 0, self.native_version, '')
        self.commands.append((list(command), options))
        if command[0] == 'verilator':
            objects = Path(command[command.index('--Mdir')+1])
            objects.mkdir()
            driver = Path(command[-3])
            self.assertEqual(driver.read_text(), bundle.instrument_source(self.driver.read_text()))
            self.assertNotEqual(driver.parent, self.driver.parent)
            self.assertEqual((driver.parent/'fp_observer.h').read_bytes(),
                             self.observer_header.read_bytes())
            for name in ('Vt425_top__ALL.a', 'verilated.o', 'verilated_dpi.o', 'verilated_threads.o'):
                (objects / name).write_text('private model object')
            executable = objects / 'probe_sim'
        else:
            self.assertEqual(command[0], 'g++')
            self.assertTrue('objects-real' in command[3] or
                            'objects-accurate' in command[3])
            self.assertTrue(Path(command[7]).is_file())
            executable = Path(command[command.index('-o')+1])
        executable.write_text('#!/bin/sh\nexit 0\n')
        executable.chmod(0o755)
        return subprocess.CompletedProcess(command, 0, '', '')

    def build(self, **options):
        return bundle.build_bundle(root=self.root, cache_dir=self.directory, **options)

    def describe(self):
        return bundle.describe_bundle(root=self.root)

    def test_exact_seven_roles_reuse_and_no_compiler_artifacts_publish(self):
        result = self.build()
        self.assertEqual(set(result),
                         {'real', 'accurate', 'virtual', 'wake',
                          'wake_accurate', 'reset', 'reset_accurate'})
        self.assertEqual(len(self.commands), 7)
        parent = result['real'].parent
        self.assertEqual({path.name for path in parent.iterdir()}, {*result, 'manifest.json'})
        self.commands.clear()
        self.assertEqual(self.build(allow_build=False), result)
        self.assertFalse(self.commands)
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_relative_cache_returns_absolute_paths_and_fixture_aliases_execute(self):
        from tests import test_move_words as fixture
        relative = bundle.os.path.relpath(self.directory, Path.cwd())
        def build(**options):
            return bundle.build_bundle(root=self.root, cache_dir=relative, **options)
        with mock.patch.object(fixture, 'BUILD', self.root/'legacy-runtime'), \
             mock.patch.object(fixture, 'build_bundle', side_effect=build):
            fixture.MoveWordsTest.setUpClass()
            family = build(allow_build=False)
            self.assertTrue(all(path.is_absolute() for path in family.values()))
            for name, relative_alias in {'real':'obj_real/probe_sim',
                                         'accurate':'obj_accurate/probe_sim',
                                         'virtual':'obj_virtual/probe_sim',
                                         'wake':'wake_probe',
                                         'wake_accurate':'wake_accurate_probe',
                                         'reset':'reset_probe',
                                         'reset_accurate':'reset_accurate_probe'}.items():
                alias = fixture.BUILD/relative_alias
                self.assertTrue(alias.is_symlink())
                self.assertEqual(alias.resolve(), family[name])
                # The tiny shell executable is the fake compiler's output,
                # never an HDL/native compiler or hardware simulation.
                process = subprocess.Popen([str(alias)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, (stdout, stderr))
            self.assertFalse(list(fixture.BUILD.rglob('.move-alias-*')))

    def test_exact_model_and_native_flags_order_and_unbounded_timeout(self):
        self.build()
        for index, virtual, accurate in ((0, 0, 0), (1, 0, 1), (2, 1, 0)):
            command, options = self.commands[index]
            self.assertEqual(command[:8], ['verilator', '--cc', '--exe', '--build', '--public-flat-rw', '-j', '1', '-Wno-fatal'])
            self.assertIn(f'-GSELF_TICK={virtual}', command)
            self.assertEqual([word for word in command if word.startswith('-G')],
                             [f'-GSELF_TICK={virtual}',
                              f'-GACCURATE_INSTRUCTION_TIMING={accurate}',
                              '-GENABLE_OBSERVATION=1'])
            self.assertEqual(command[-2:], ['-CFLAGS', '-O2 -std=c++17'])
        real = Path(self.commands[0][0][self.commands[0][0].index('--Mdir')+1])
        accurate = Path(self.commands[1][0][self.commands[1][0].index('--Mdir')+1])
        linked_objects = [real, accurate, real, accurate]
        for (command, options), objects in zip(self.commands[3:], linked_objects):
            self.assertEqual(command[:6], ['g++', '-O2', '-std=c++17', '-I'+str(objects), '-I'+str(self.runtime), '-I'+str(self.runtime/'vltstd')])
            self.assertEqual(command[7:11], [str(objects/name) for name in ('Vt425_top__ALL.a', 'verilated.o', 'verilated_dpi.o', 'verilated_threads.o')])
            self.assertEqual(command[11], '-pthread')
        self.assertTrue(all(options['timeout'] is None and options['cwd'] == self.root for _, options in self.commands))

    def test_generation_is_exact_and_anchor_drift_fails_closed(self):
        source = self.driver.read_text()
        generated = bundle.instrument_source(source)
        self.assertIn('#include "Vt425_top_t425_top.h"', generated)
        self.assertIn('long move_begin = -1; unsigned move_words = 0;', generated)
        self.assertEqual(generated.count('MOVE_EDGE begin='), 1)
        self.assertEqual(generated.count('MOVE_WORD cycle='), 1)
        for anchor, _ in bundle._REPLACEMENTS:
            for changed in (source.replace(anchor, '', 1), source + '\n' + anchor):
                with self.subTest(anchor=anchor), self.assertRaisesRegex(ValueError, 'exactly one anchor'):
                    bundle.instrument_source(changed)
        self.driver.write_text('// anchors absent')
        with self.assertRaises(ValueError): self.build()
        self.assertFalse(self.commands)
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_describe_never_materializes_generated_native_source(self):
        _, inputs = self.describe()
        generated = bundle.instrument_source(self.driver.read_text()).encode()
        self.assertEqual(inputs['generated_source_sha256'], hashlib.sha256(generated).hexdigest())
        self.assertEqual(inputs['original_source_sha256'], bundle.cache.digest(self.driver))
        self.assertEqual(inputs['observer_header_sha256'], bundle.cache.digest(self.observer_header))
        self.assertFalse(self.commands)
        self.assertFalse(list(self.root.rglob('tb_probe.cpp')))
        self.assertIn('$GENERATED/tb_probe.cpp', inputs['model_commands']['real'])

    def test_rtl_native_header_all_drivers_and_implementation_invalidate(self):
        baseline = self.describe()[0]
        for path in (self.source, self.driver, self.header, self.observer_header, self.implementation,
                     self.root/'tb/tb_t425_move_wake.cpp', self.root/'tb/tb_t425_move_reset.cpp'):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original+b'// changed\n')
                self.assertNotEqual(baseline, self.describe()[0])
                path.write_bytes(original)
                self.assertEqual(baseline, self.describe()[0])

    def test_generated_recipe_environment_runtime_and_native_identity_invalidate(self):
        baseline = self.describe()[0]
        original = bundle.instrument_source
        with mock.patch.object(bundle, 'instrument_source', side_effect=lambda value: original(value)+'// instrumentation changed\n'):
            self.assertNotEqual(baseline, self.describe()[0])
        with mock.patch.dict(bundle.os.environ, {'CXX': 'other-cxx'}):
            self.assertNotEqual(baseline, self.describe()[0])
        self.identity['version'] = 'other-runtime'
        self.assertNotEqual(baseline, self.describe()[0])
        self.identity['version'] = 'fixture-one'
        self.native_version = 'other g++'
        self.assertNotEqual(baseline, self.describe()[0])
        self.native_version = 'fixture g++ version\n'
        self.native.write_text('changed native compiler bytes')
        self.assertNotEqual(baseline, self.describe()[0])
        sibling = self.root / 'different-g++'
        sibling.write_bytes(self.native.read_bytes())
        changed = self.describe()[0]
        with mock.patch.object(bundle.shutil, 'which', return_value=str(sibling)):
            self.assertNotEqual(changed, self.describe()[0])

    def test_cache_only_rejects_missing_corrupt_partial_symlink_and_extra_without_mutation(self):
        with self.assertRaises(bundle.cache.CacheMiss): self.build(allow_build=False)
        self.assertFalse(self.commands)
        for damage in ('bytes', 'missing', 'mode', 'symlink', 'extra', 'manifest'):
            with self.subTest(damage=damage):
                family = self.build()
                target = family['real'].parent
                if damage == 'bytes': family['wake'].write_text('corrupt')
                if damage == 'missing': family['wake'].unlink()
                if damage == 'mode': family['wake'].chmod(0o644)
                if damage == 'symlink':
                    family['wake'].unlink()
                    family['wake'].symlink_to(family['real'])
                if damage == 'extra': (target/'model.a').write_text('archive must not publish')
                if damage == 'manifest': (target/'manifest.json').write_text('invalid')
                before = {path.name:(path.read_bytes(), path.stat().st_mode, path.is_symlink()) for path in target.iterdir()}
                self.commands.clear()
                with self.assertRaises(bundle.cache.CacheMiss): self.build(allow_build=False)
                self.assertFalse(self.commands)
                self.assertEqual(before, {path.name:(path.read_bytes(),path.stat().st_mode,path.is_symlink()) for path in target.iterdir()})
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_policy_default_namespace_and_no_stage_on_miss(self):
        with mock.patch.object(bundle.cache, 'ROOT', self.root), \
             mock.patch.dict(bundle.os.environ, {bundle.cache.CACHE_ONLY_ENV:'1'}), \
             mock.patch.object(bundle.tempfile, 'TemporaryDirectory') as stage:
            with self.assertRaises(bundle.cache.CacheMiss): self.build()
        stage.assert_not_called()
        result = bundle.build_bundle(root=self.root)
        self.assertEqual(result['real'].parent.parent, self.root/'obj/test-cache/move-bundles')

    def test_failures_and_original_or_private_mutations_never_publish(self):
        for failure in ('model', 'link', 'original', 'private', 'private_header', 'native'):
            with self.subTest(failure=failure):
                key = self.describe()[0]
                source, native = self.source.read_bytes(), self.native.read_bytes()
                def compiler(command, **options):
                    if command == ['g++', '--version']: return self.compiler(command, **options)
                    if (failure == 'model' and command[0] == 'verilator') or (failure == 'link' and command[0] == 'g++'):
                        return subprocess.CompletedProcess(command, 1, 'build failed', 'diagnostic')
                    result = self.compiler(command, **options)
                    if command[0] == 'g++':
                        if failure == 'original': self.source.write_bytes(source+b'// mutation\n')
                        if failure == 'native': self.native.write_bytes(native+b'changed')
                        if failure == 'private': (Path(command[3][2:]).parent/'tb_probe.cpp').write_text('// mutation')
                        if failure == 'private_header':
                            (Path(command[3][2:]).parent/'fp_observer.h').write_text('// mutation')
                    return result
                diagnostic = 'private observer header changed' if failure == 'private_header' else '.'
                with mock.patch.object(bundle.subprocess, 'run', side_effect=compiler), \
                        self.assertRaisesRegex(RuntimeError, diagnostic):
                    self.build()
                self.source.write_bytes(source)
                self.native.write_bytes(native)
                self.assertFalse((self.directory/key).exists())
                self.assertFalse(list(self.directory.glob('.build-*')))

    def test_private_observer_header_copy_must_match_snapshot_before_compilation(self):
        original = bundle.shutil.copy2
        def copy(source, target, **options):
            result = original(source, target, **options)
            if Path(target).name == 'fp_observer.h':
                Path(target).write_text('// corrupted private header\n')
            return result
        key = self.describe()[0]
        with mock.patch.object(bundle.shutil, 'copy2', side_effect=copy), \
                self.assertRaisesRegex(RuntimeError, 'header changed before compilation'):
            self.build()
        self.assertFalse(self.commands)
        self.assertFalse((self.directory/key).exists())
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_lock_wait_mutation_fails_before_build(self):
        def lock(*args): self.header.write_text('// changed during lock wait')
        with mock.patch.object(bundle.fcntl, 'flock', side_effect=lock), self.assertRaisesRegex(RuntimeError, 'waiting'):
            self.build()
        self.assertFalse(self.commands)

    def test_concurrent_builders_publish_once(self):
        context = multiprocessing.get_context('fork')
        count = context.Value('i', 0)
        start, results = context.Event(), context.Queue()
        def compiler(command, **options):
            if command[0] == 'verilator':
                with count.get_lock(): count.value += 1
                time.sleep(0.05)
            return self.compiler(command, **options)
        with mock.patch.object(bundle.subprocess, 'run', side_effect=compiler):
            workers = [context.Process(target=concurrent_build,args=(self.root,self.directory,start,results)) for _ in range(3)]
            try:
                for worker in workers: worker.start()
                start.set()
                outcomes = [results.get(timeout=15) for _ in workers]
                for worker in workers:
                    worker.join(15)
                    self.assertEqual(worker.exitcode, 0)
                self.assertTrue(all(status=='ok' for status,_ in outcomes), outcomes)
                self.assertEqual(len({value for _,value in outcomes}), 1)
                self.assertEqual(count.value, 3)
            finally:
                for worker in workers:
                    if worker.is_alive(): worker.terminate()
                    worker.join()
                results.close()
                results.join_thread()
        self.assertFalse(list(self.directory.glob('.build-*')))


if __name__ == '__main__':
    unittest.main()
