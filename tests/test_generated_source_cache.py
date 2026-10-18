"""Compile a tiny mixed generated/tracked fixture to verify reusable identity."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import verilator_cache as cache


def have_tools():
    compiler = shlex.split(os.environ.get('CXX', 'c++'))
    return (compiler and shutil.which(compiler[0]) and
            shutil.which('verilator') and shutil.which('make'))


@unittest.skipUnless(have_tools(), 'Verilator, C++ compiler and make required')
class TestGeneratedSourceCache(unittest.TestCase):
    def test_relocated_snapshot_reuses_and_all_input_classes_invalidate(self):
        # A fake repository keeps this real-compiler witness independent of
        # inherited cache-only policy for the production repository.
        with tempfile.TemporaryDirectory(prefix='generated-cache-real-') as temporary:
            directory = Path(temporary)
            root = directory / 'repo'
            (root / 'rtl').mkdir(parents=True)
            (root / 'tb').mkdir()
            tracked_hdl = root / 'rtl' / 'tracked_value.vh'
            native_header = root / 'tb' / 'fixture_native.h'
            tracked_hdl.write_text("`define TRACKED_VALUE 8'd5\n")
            native_header.write_text('#define NATIVE_OFFSET 3\n')
            harness = root / 'tb' / 'main.cpp'
            harness.write_text(
                '#include "Vfixture.h"\n'
                '#include "fixture_native.h"\n'
                '#include <cstdio>\n'
                'int main() { Vfixture model; model.eval();\n'
                '  std::printf("%u\\n", unsigned(model.value_o) + NATIVE_OFFSET);\n'
                '  return 0; }\n')
            first = directory / 'source-a'
            (first / 'nested').mkdir(parents=True)
            top = first / 'tiny.v'
            top.write_text(
                '`include "nested/value.vh"\n'
                '`include "tracked_value.vh"\n'
                'module tiny(output wire [7:0] value_o);\n'
                '  assign value_o = `GENERATED_VALUE + `TRACKED_VALUE;\n'
                'endmodule\n')
            (first / 'nested' / 'value.vh').write_text("`define GENERATED_VALUE 8'd11\n")

            def build(tree):
                snapshot = cache.GeneratedSources.capture(tree)
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '--top-module', 'tiny', '--prefix', 'Vfixture',
                    '-I' + str(tree), '-I' + str(root / 'rtl'),
                    '--Mdir', str(tree / 'unused-output'), '-o', 'fixture',
                    '-CFLAGS', '-std=c++17', str(tree / 'tiny.v'), str(harness),
                ]
                return cache.build_model(command, generated_sources=snapshot,
                                         root=root, timeout=None)

            def observe(executable):
                # Runtime outputs belong to a private directory, even on hits.
                with tempfile.TemporaryDirectory(dir=directory, prefix='run-') as run:
                    result = subprocess.run([str(executable)], cwd=run,
                                            capture_output=True, text=True,
                                            check=True, timeout=10)
                return result.stdout.strip()

            baseline = build(first)
            self.assertEqual(observe(baseline), '19')
            manifest_hash = cache.digest(baseline.parent / 'manifest.json')
            second = directory / 'different-source-location'
            shutil.copytree(first, second)
            original_run = subprocess.run

            def forbid_compile(command, *arguments, **options):
                # Tool identity commands must still run during warm lookup.
                if '--build' in command:
                    self.fail('Relocation unexpectedly invoked compilation')
                return original_run(command, *arguments, **options)

            diagnostics = io.StringIO()
            with mock.patch.object(cache.subprocess, 'run', side_effect=forbid_compile), \
                    redirect_stdout(diagnostics):
                relocated = build(second)
            self.assertEqual(relocated, baseline)
            self.assertEqual(cache.digest(relocated.parent / 'manifest.json'), manifest_hash)
            self.assertIn('Verilator cache hit ', diagnostics.getvalue())
            self.assertEqual(observe(relocated), '19')

            # Each capture intentionally freezes the new physical tree. This
            # tests invalidation, not mutation of an already captured snapshot.
            seen = {baseline}
            mutations = [
                (second / 'tiny.v', lambda text: text.replace(
                    '`GENERATED_VALUE + `TRACKED_VALUE;',
                    "`GENERATED_VALUE + `TRACKED_VALUE + 8'd1;"), '20'),
                (second / 'nested' / 'value.vh', lambda text: text.replace('11', '12'), '21'),
                (tracked_hdl, lambda text: text.replace('5', '7'), '23'),
                (native_header, lambda text: text.replace('3', '8'), '28'),
            ]
            for path, mutate, expected in mutations:
                with self.subTest(input=path.name):
                    before = path.read_text()
                    after = mutate(before)
                    self.assertNotEqual(before, after)
                    path.write_text(after)
                    executable = build(second)
                    self.assertNotIn(executable, seen)
                    seen.add(executable)
                    self.assertEqual(observe(executable), expected)


if __name__ == '__main__':
    unittest.main()
