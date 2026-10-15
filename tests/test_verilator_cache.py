"""Exercise build provenance and atomic reuse without invoking HDL tools."""
import multiprocessing
import fcntl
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

    def test_source_header_and_harness_contents_invalidate(self):
        baseline, _ = self.describe()
        for path in (self.source, self.header, self.harness):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'// changed input\n')
                self.assertNotEqual(baseline, self.describe()[0])
                path.write_bytes(original)
                self.assertEqual(baseline, self.describe()[0])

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


if __name__ == '__main__':
    unittest.main()
