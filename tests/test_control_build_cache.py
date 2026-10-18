"""Verify fixed bundle provenance and publication without HDL/native tools."""
import multiprocessing
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from scripts import control_build_cache as bundle


def concurrent_build(root, directory, start, results):
    start.wait(10)
    try:
        result = bundle.build_mode(1, root=root, cache_dir=directory)
        results.put(('ok', str(result['audit'])))
    except Exception as error:
        results.put(('error', repr(error)))


class TestControlBuildCache(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='control-cache-unit-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'rtl/t425').mkdir(parents=True)
        (self.root / 'tb').mkdir()
        self.source = self.root / 'rtl/t425/top.v'
        self.source.write_text('module t425_top; endmodule\n')
        self.header = self.root / 'tb/scoreboard.h'
        self.header.write_text('// tracked transitive header\n')
        for driver in ('tb_control_records.cpp', 'tb_t425.cpp', 'tb_control_record_probe.cpp',
                       'tb_branch_timing.cpp', 'tb_debug_break.cpp', 'tb_debug_controls.cpp'):
            (self.root / 'tb' / driver).write_text('#include "scoreboard.h"\n')
        self.implementation = self.root / 'implementation.py'
        self.implementation.write_text('# bounded recipe implementation\n')
        self.native = self.root / 'g++'
        self.native.write_text('native binary version one\n')
        self.runtime = self.root / 'runtime/include'
        self.runtime.mkdir(parents=True)
        (self.runtime / 'verilated.h').write_text('// runtime header\n')
        self.identity = {'verilator_runtime_root': str(self.runtime),
                         'runtime': 'fixture-runtime-one'}
        self.native_version = 'fixture g++ one\n'
        self.commands = []
        for patch in (mock.patch.object(bundle, 'all_sources', return_value=[self.source]),
                      mock.patch.object(bundle.cache, 'toolchain', side_effect=lambda: dict(self.identity)),
                      mock.patch.object(bundle.shutil, 'which', return_value=str(self.native)),
                      mock.patch.object(bundle, '__file__', str(self.implementation)),
                      mock.patch.object(bundle.subprocess, 'run', side_effect=self.compiler)):
            patch.start()
            self.addCleanup(patch.stop)
        self.directory = self.root / 'cache'

    def compiler(self, command, **kwargs):
        if command == ['g++', '--version']:
            return subprocess.CompletedProcess(command, 0, self.native_version, '')
        self.commands.append((list(command), kwargs))
        output = Path(command[command.index('--Mdir') + 1]) if command[0] == 'verilator' else None
        if output is not None:
            output.mkdir(parents=True)
            for name in ('Vt425_top__ALL.a', 'verilated.o', 'verilated_dpi.o', 'verilated_threads.o'):
                (output / name).write_text('private compiler object\n')
            executable = output / 'audit_sim'
        else:
            self.assertEqual(command[0], 'g++')
            self.assertTrue(Path(command[command.index('-pthread') - 1]).is_file())
            executable = Path(command[command.index('-o') + 1])
        executable.write_text('#!/bin/sh\nexit 0\n')
        executable.chmod(0o755)
        return subprocess.CompletedProcess(command, 0, '', '')

    def build(self, mode=1, **kwargs):
        return bundle.build_mode(mode, root=self.root, cache_dir=self.directory, **kwargs)

    def describe(self, mode=1):
        return bundle.describe_mode(mode, root=self.root)

    def test_relative_cache_returns_absolute_family_for_private_runtime_cwd(self):
        relative = os.path.relpath(self.directory, Path.cwd())
        runtime = self.root / 'private-runtime'
        runtime.mkdir()
        cold = bundle.build_mode(1, root=self.root, cache_dir=relative)
        warm = bundle.build_mode(1, root=self.root, cache_dir=relative, allow_build=False)
        self.assertEqual(cold, warm)
        self.assertEqual(len(self.commands), 6)
        for family in (cold, warm):
            self.assertEqual(set(family), set(bundle._roles(1)))
            for executable in family.values():
                self.assertTrue(executable.is_absolute())
                self.assertEqual(executable.parent.parent, self.directory)
                with subprocess.Popen([str(executable)], cwd=runtime) as process:
                    self.assertEqual(process.wait(timeout=10), 0)
        model = self.commands[0][0]
        self.assertTrue(Path(model[model.index('--Mdir') + 1]).is_absolute())
        for command, _ in self.commands[1:]:
            self.assertTrue(Path(command[command.index('-o') + 1]).is_absolute())

    def test_full_group_publishes_sixteen_executables_and_warm_reuses(self):
        result = bundle.build_all(root=self.root, cache_dir=self.directory)
        self.assertEqual([len(result[mode]) for mode in range(3)], [5, 6, 5])
        self.assertEqual(sum(command[0] == 'verilator' for command, _ in self.commands), 3)
        self.assertEqual(sum(command[0] == 'g++' for command, _ in self.commands), 13)
        for mode, family in result.items():
            self.assertEqual(set(family), set(bundle._roles(mode)))
            self.assertEqual({path.name for path in next(iter(family.values())).parent.iterdir()},
                             {*family, 'manifest.json'})
            self.assertTrue(all(path.is_file() and path.stat().st_mode & 0o111 for path in family.values()))
        self.commands.clear()
        self.assertEqual(bundle.build_all(root=self.root, cache_dir=self.directory, allow_build=False), result)
        self.assertFalse(self.commands)
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_default_namespace_is_inside_existing_ci_archive(self):
        result = bundle.build_mode(0, root=self.root)
        parent = result['audit'].parent
        self.assertEqual(parent.parent, self.root / 'obj/test-cache/control-bundles')
        self.assertEqual(bundle.build_mode(0, root=self.root, allow_build=False), result)

    def test_incomplete_compiler_outputs_never_publish(self):
        for damage in ('missing', 'extra', 'nonexecutable'):
            with self.subTest(damage=damage):
                key = self.describe()[0]
                def compiler(command, **kwargs):
                    result = self.compiler(command, **kwargs)
                    if command != ['g++', '--version'] and command[0] == 'g++':
                        output = Path(command[command.index('-o') + 1])
                        if damage == 'missing': output.unlink()
                        if damage == 'nonexecutable': output.chmod(0o644)
                        if damage == 'extra': (output.parent / 'unexpected.a').write_text('archive')
                    return result
                with mock.patch.object(bundle.subprocess, 'run', side_effect=compiler), \
                     self.assertRaisesRegex(RuntimeError, 'complete executable family'):
                    self.build()
                self.assertFalse((self.directory / key).exists())
                self.assertFalse(list(self.directory.glob('.build-*')))

    def test_exact_recipe_modes_flags_runtime_order_and_unbounded_timeout(self):
        self.build()
        model, options = self.commands[0]
        self.assertEqual(model[:12], ['verilator', '--cc', '--exe', '--build', '--public-flat-rw',
                                     '-j', '2', '-Wno-fatal', '-I' + str(self.root / 'rtl/t425'),
                                     '--top-module', 't425_top', '-GINCLUDE_T800_OPS=1'])
        self.assertFalse(any('ENTRY_WPTR' in flag for flag in model))
        self.assertIn('-GSELF_TICK=0', model)
        self.assertIn('-GACCURATE_INSTRUCTION_TIMING=1', model)
        self.assertEqual(model[-2:], ['-CFLAGS', '-O2 -std=c++17'])
        objects = Path(model[model.index('--Mdir') + 1])
        for command, options in self.commands[1:]:
            self.assertEqual(command[:6], ['g++', '-O2', '-std=c++17', '-I' + str(objects),
                                          '-I' + str(self.runtime), '-I' + str(self.runtime / 'vltstd')])
            self.assertEqual(command[7:11], [str(objects / name) for name in (
                'Vt425_top__ALL.a', 'verilated.o', 'verilated_dpi.o', 'verilated_threads.o')])
        self.assertTrue(all(options['cwd'] == self.root and options['timeout'] is None
                            for _, options in self.commands))
        self.assertIn('-GSELF_TICK=1', bundle._audit_command(2, self.root, objects))
        self.assertIn('-GACCURATE_INSTRUCTION_TIMING=0', bundle._audit_command(0, self.root, objects))

    def test_every_harness_header_rtl_and_implementation_invalidates(self):
        baseline = self.describe()[0]
        for path in (self.source, self.header, self.implementation, *sorted((self.root / 'tb').glob('*.cpp'))):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'// changed\n')
                self.assertNotEqual(baseline, self.describe()[0])
                path.write_bytes(original)
                self.assertEqual(baseline, self.describe()[0])

    def test_environment_tools_and_actual_native_compiler_identity_invalidate(self):
        baseline = self.describe()[0]
        with mock.patch.dict(bundle.os.environ, {'CXX': 'different-cxx'}):
            self.assertNotEqual(baseline, self.describe()[0])
        self.identity['runtime'] = 'changed-runtime'
        self.assertNotEqual(baseline, self.describe()[0])
        self.identity['runtime'] = 'fixture-runtime-one'
        self.native_version = 'different g++ version'
        self.assertNotEqual(baseline, self.describe()[0])
        self.native_version = 'fixture g++ one\n'
        self.native.write_text('changed g++ bytes')
        self.assertNotEqual(baseline, self.describe()[0])
        second = self.root / 'other-g++'
        second.write_bytes(self.native.read_bytes())
        first = self.describe()[0]
        with mock.patch.object(bundle.shutil, 'which', return_value=str(second)):
            self.assertNotEqual(first, self.describe()[0])

    def test_cache_only_missing_corrupt_incomplete_and_extra_entries_are_preserved(self):
        with self.assertRaises(bundle.cache.CacheMiss):
            self.build(allow_build=False)
        self.assertFalse(self.commands)
        for damage in ('bytes', 'missing', 'mode', 'extra', 'manifest'):
            with self.subTest(damage=damage):
                family = self.build()
                target = family['audit'].parent
                if damage == 'bytes': family['probe'].write_text('corrupted')
                if damage == 'missing': family['probe'].unlink()
                if damage == 'mode': family['probe'].chmod(0o644)
                if damage == 'extra': (target / 'unexpected.a').write_text('not an executable')
                if damage == 'manifest': (target / 'manifest.json').write_text('invalid json')
                before = {path.name: (path.read_bytes(), path.stat().st_mode) for path in target.iterdir()}
                self.commands.clear()
                with self.assertRaises(bundle.cache.CacheMiss):
                    self.build(allow_build=False)
                self.assertFalse(self.commands)
                self.assertEqual(before, {path.name: (path.read_bytes(), path.stat().st_mode) for path in target.iterdir()})
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_inherited_cache_only_uses_shared_policy_and_no_staging(self):
        with mock.patch.object(bundle.cache, 'ROOT', self.root), \
             mock.patch.dict(bundle.os.environ, {bundle.cache.CACHE_ONLY_ENV: '1'}), \
             mock.patch.object(bundle.tempfile, 'TemporaryDirectory') as stage:
            with self.assertRaises(bundle.cache.CacheMiss):
                self.build()
        stage.assert_not_called()
        self.assertFalse(self.commands)

    def test_failure_or_input_mutation_does_not_publish_and_cleans_stage(self):
        for failure in ('link', 'input', 'native'):
            with self.subTest(failure=failure):
                key = self.describe()[0]
                source = self.source.read_bytes()
                native = self.native.read_bytes()
                def compiler(command, **kwargs):
                    if command != ['g++', '--version'] and command[0] == 'g++':
                        if failure == 'link': return subprocess.CompletedProcess(command, 1, 'link failed', 'diagnostic')
                        if failure == 'input': self.source.write_bytes(source + b'// mutated\n')
                        if failure == 'native': self.native.write_bytes(native + b'changed\n')
                    return self.compiler(command, **kwargs)
                with mock.patch.object(bundle.subprocess, 'run', side_effect=compiler), self.assertRaises(RuntimeError):
                    self.build()
                self.source.write_bytes(source)
                self.native.write_bytes(native)
                self.assertFalse((self.directory / key).exists())
                self.assertFalse(list(self.directory.glob('.build-*')))

    def test_changed_inputs_after_lock_are_rejected_before_build(self):
        def lock(*args):
            self.header.write_text('// changed while waiting\n')
        with mock.patch.object(bundle.fcntl, 'flock', side_effect=lock), self.assertRaisesRegex(RuntimeError, 'waiting'):
            self.build()
        self.assertFalse(self.commands)
        self.assertFalse(list(self.directory.glob('.build-*')))

    def test_modes_are_bounded_and_recipe_changes_invalidate(self):
        for mode in (-1, 3, True, '1', None):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.build(mode)
        baseline = self.describe()[0]
        original = bundle._native_commands
        def changed(*args):
            commands = original(*args)
            commands['trace'].insert(1, '-DCHANGED=1')
            return commands
        with mock.patch.object(bundle, '_native_commands', side_effect=changed):
            self.assertNotEqual(baseline, self.describe()[0])

    def test_same_key_concurrent_builders_publish_once(self):
        context = multiprocessing.get_context('fork')
        count = context.Value('i', 0)
        start, results = context.Event(), context.Queue()
        def compiler(command, **kwargs):
            if command[0] == 'verilator':
                with count.get_lock(): count.value += 1
                time.sleep(0.1)
            return self.compiler(command, **kwargs)
        with mock.patch.object(bundle.subprocess, 'run', side_effect=compiler):
            workers = [context.Process(target=concurrent_build,
                       args=(self.root, self.directory, start, results)) for _ in range(3)]
            try:
                for worker in workers: worker.start()
                start.set()
                outcomes = [results.get(timeout=15) for _ in workers]
                for worker in workers:
                    worker.join(15)
                    self.assertEqual(worker.exitcode, 0)
                self.assertTrue(all(status == 'ok' for status, _ in outcomes), outcomes)
                self.assertEqual(len({value for _, value in outcomes}), 1)
                self.assertEqual(count.value, 1)
            finally:
                for worker in workers:
                    if worker.is_alive(): worker.terminate()
                    worker.join()
                results.close()
                results.join_thread()
        self.assertFalse(list(self.directory.glob('.build-*')))


if __name__ == '__main__':
    unittest.main()
