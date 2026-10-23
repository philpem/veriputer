"""Exercise the fixed executable-bundle recipe with a tiny real model."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import control_build_cache as bundle
from scripts import verilator_cache as cache


@unittest.skipUnless(all(shutil.which(tool) for tool in ('verilator', 'g++', 'c++', 'make')),
                     'Verilator, C++ compilers and make required')
class TestControlBundleIntegration(unittest.TestCase):
    def test_complete_family_reuse_corruption_and_native_header_invalidation(self):
        with tempfile.TemporaryDirectory(prefix='control-bundle-real-') as temporary:
            root = Path(temporary)
            (root / 'rtl/t425').mkdir(parents=True)
            (root / 'tb').mkdir()
            source = root / 'rtl/t425/tiny.v'
            source.write_text(
                'module t425_top #(\n'
                ' parameter integer ENABLE_OBSERVATION=0,\n'
                ' parameter integer INCLUDE_T800_OPS=0,\n'
                ' parameter integer SELF_TICK=0, ACCURATE_INSTRUCTION_TIMING=0\n'
                ')(output wire [31:0] value_o);\n'
                " assign value_o = 32'd7 + SELF_TICK + ACCURATE_INSTRUCTION_TIMING;\n"
                'endmodule\n')
            header = root / 'tb/fixture_native.h'
            header.write_text('#define NATIVE_OFFSET 3\n')
            drivers = {
                'audit': 'tb_control_records.cpp',
                'trace': 'tb_t425.cpp',
                'probe': 'tb_control_record_probe.cpp',
                'branch_probe': 'tb_branch_timing.cpp',
                'debug_break': 'tb_debug_break.cpp',
                'debug_controls': 'tb_debug_controls.cpp',
            }
            for role, filename in drivers.items():
                (root / 'tb' / filename).write_text(
                    '#include "Vt425_top.h"\n'
                    '#include "fixture_native.h"\n'
                    '#include <cstdio>\n'
                    'int main() { Vt425_top model; model.eval();\n'
                    f' std::printf("{role}:%u\\n", unsigned(model.value_o) + NATIVE_OFFSET);\n'
                    ' return 0; }\n')

            def build(**options):
                return bundle.build_mode(1, root=root, timeout=None, **options)

            def check_outputs(executables, expected):
                self.assertEqual(set(executables), set(drivers))
                for role, executable in executables.items():
                    with self.subTest(role=role), tempfile.TemporaryDirectory(dir=root) as run:
                        result = subprocess.run([str(executable)], cwd=run,
                                                capture_output=True, text=True,
                                                check=True, timeout=10)
                    self.assertEqual(result.stdout.strip(), f'{role}:{expected}')

            # Only inventory lookup is replaced. Original audit/native recipes,
            # tool identities, generated headers/archive/runtime objects and
            # all six publication roles execute through the production code.
            with mock.patch.object(bundle, 'all_sources', return_value=[source]):
                first = build()
                check_outputs(first, 11)
                target = first['audit'].parent
                hashes = {role: cache.digest(path) for role, path in first.items()}
                manifest_hash = cache.digest(target / 'manifest.json')
                original_run = subprocess.run

                def forbid_compile(command, *arguments, **options):
                    if '--build' in command or (command[0] == 'g++' and '--version' not in command):
                        self.fail('Warm or cache-only lookup unexpectedly invoked compilation')
                    return original_run(command, *arguments, **options)

                output = io.StringIO()
                with mock.patch.object(bundle.subprocess, 'run', side_effect=forbid_compile), \
                        redirect_stdout(output):
                    warm = build(allow_build=False)
                self.assertEqual(warm, first)
                self.assertIn('Control bundle cache hit ', output.getvalue())
                self.assertEqual({role: cache.digest(path) for role, path in warm.items()}, hashes)
                self.assertEqual(cache.digest(target / 'manifest.json'), manifest_hash)

                corrupt = first['probe']
                original_bytes = corrupt.read_bytes()
                corrupt.write_bytes(b'corrupt executable\n')
                with mock.patch.object(bundle.subprocess, 'run', side_effect=forbid_compile):
                    with self.assertRaises(cache.CacheMiss) as missing:
                        build(allow_build=False)
                self.assertEqual(missing.exception.key, target.name)
                self.assertEqual(corrupt.read_bytes(), b'corrupt executable\n')
                self.assertEqual(cache.digest(target / 'manifest.json'), manifest_hash)
                self.assertFalse(list(target.parent.glob('.build-*')))
                corrupt.write_bytes(original_bytes)

                header.write_text('#define NATIVE_OFFSET 8\n')
                changed = build()
                self.assertNotEqual(changed['audit'].parent, target)
                check_outputs(changed, 16)
                self.assertTrue(all(cache.digest(changed[role]) != hashes[role] for role in drivers))


if __name__ == '__main__':
    unittest.main()
