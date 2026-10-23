"""ENDP record/code aliases preserve semantics through early reads and padding."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import json
import shutil
import subprocess
import unittest

from tests.test_scheduler_matrix import check_semantics

ROOT = next(p for p in Path(__file__).resolve().parents
            if (p / 'rtl/t425/core/t425_core.v').is_file())


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestSchedulerAlias(unittest.TestCase):
    def test_code_aliases_use_current_memory_and_preserve_ordered_writes(self):
        build = ROOT / 'sim/build/scheduler-alias'
        build.mkdir(parents=True, exist_ok=True)
        for accurate in (0, 1):
            with self.subTest(accurate=accurate):
                obj = build / f'obj{accurate}'
                command = [
                    'verilator', '--cc', '--exe', '--build', '-j', '2',
                    '-Wno-fatal', '--public-flat-rw',
                    '-I' + str(ROOT / 'rtl/t425'), '--top-module', 't425_top', '-GENABLE_OBSERVATION=1',
                    '-GSELF_TICK=0',
                    f'-GACCURATE_INSTRUCTION_TIMING={accurate}',
                    '--Mdir', str(obj), '-o', 'scheduler-alias',
                    '-CFLAGS', '-std=c++17',
                ]
                command += [str(p) for p in sorted(all_sources(ROOT))]
                command += [str(ROOT / 'tb/tb_scheduler_alias.cpp')]
                result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                        text=True, timeout=180)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = subprocess.run([str(obj / 'scheduler-alias'), str(accurate)],
                                        cwd=ROOT, capture_output=True, text=True,
                                        timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                rows = [json.loads(line) for line in result.stdout.splitlines()]
                (build / f'results{accurate}.jsonl').write_text(result.stdout)
                self.assertEqual(len(rows), 18)
                self.assertEqual({row['alias'] for row in rows}, {1, 2, 3})
                prefetched = [row for row in rows if row['alias'] == 2
                              and row['overlapping_prefetch']]
                self.assertEqual(len(prefetched), 6)
                for case in rows:
                    check_semantics(case)
                    self.assertGreater(case['successor'], case['accepted'])
                    # Aliased fetch/write arbitration is meaningful semantic
                    # coverage, not a claim of the clean aligned timing budget.


if __name__ == '__main__':
    unittest.main()
