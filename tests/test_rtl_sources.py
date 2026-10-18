"""Source inventories must cover exports and preserve old-side change selection."""
import contextlib
import io
import re
from pathlib import Path
import unittest
from unittest import mock

from scripts import rtl_sources as sources, run_sim, run_tvs1, run_quick_checks

ROOT = Path(__file__).resolve().parents[1]


class SourceInventory(unittest.TestCase):
    def test_inventory_covers_each_hdl_file_once(self):
        actual = set(ROOT.glob('rtl/**/*.v'))
        inventory = sources.all_sources() + sources.sources_for('tb_stub')
        self.assertEqual(set(inventory), actual)
        self.assertEqual(len(inventory), len(actual))
        self.assertEqual(set(ROOT.glob('rtl/**/*.vh')),
                         {ROOT / path for path in sources.HEADERS})

    def test_fusesoc_filesets_cover_the_exported_hardware(self):
        manifest = (ROOT / 'rtl/t425/t425.core').read_text().split('parameters:')[0]
        files = re.findall(r'^      - ([^ :]+\.v[h]?)', manifest, re.M)
        exported = {(ROOT / 'rtl/t425' / path).resolve() for path in files}
        expected = set(sources.sources_for('t425_memory_top'))
        expected.update(sources.sources_for('t425_hw'))
        expected.update(sources.sources_for('c012_parallel'))
        expected.update(ROOT / path for path in sources.HEADERS)
        self.assertEqual(exported, expected)
        self.assertTrue(all(path.is_file() for path in exported))

    def test_processor_runners_compile_their_complete_top_inventory(self):
        for top in (*sources.ALIASES, 't425_top', 'ispy2', 'ispy_net', 'soc2', 'rom_boot', 'cpu_link_boot'):
            with self.subTest(top=top), mock.patch.object(run_sim.verilator_cache, 'build_model', return_value=ROOT / 'obj/fixture/sim') as build, \
                 mock.patch.object(run_sim, 'publish_executable'), contextlib.redirect_stdout(io.StringIO()):
                run_sim.build(top)
                command = build.call_args.args[0]
                actual = [Path(item) for item in command if item.endswith('.v')]
                expected = sources.sources_for(top)
                if top == 'boot_serial':
                    expected += [ROOT / 'tb/tb_boot_serial.v']
                self.assertEqual(actual, expected)
                self.assertTrue(all(path.is_file() for path in actual))
                self.assertIn('-I' + str(ROOT / 'rtl/t425'), command)

    def test_tvs_evidence_covers_relocated_adaptors_and_simulation(self):
        evidence = run_tvs1.model_sources()
        expected = {str(path.relative_to(ROOT))
                    for path in sources.all_sources(headers=True)}
        expected.update(('tb/tb_tvs1.cpp', 'scripts/rtl_sources.py', 'tools/device_ids.py'))
        self.assertEqual(set(evidence), expected)
        for path in expected:
            self.assertEqual(evidence[path], run_tvs1.digest(ROOT / path))

    def test_old_and_new_rename_sides_select_equivalent_checks(self):
        for path in ('rtl/t425/core/t425_core.v',
                     'rtl/t425/arithmetic/t425_crc.v',
                     'rtl/t425/memory/mem_t425bus.v',
                     'rtl/t425/wrappers/t425_top.v'):
            old = 'rtl/t425/' + Path(path).name
            before, after = (run_quick_checks.plan_changes([name])
                             for name in (old, path))
            self.assertEqual(before['tests'], after['tests'])
            self.assertEqual(before['programs'], after['programs'])
            self.assertEqual(before['broad_trace'], after['broad_trace'])
