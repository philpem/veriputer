"""Resource evidence must count instances and preserve the measured input bytes."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from scripts import measure_observation as measure


def cell(kind, connections=None, parameters=None):
    return {'type': kind, 'connections': connections or {},
            'parameters': parameters or {}}


def design(cells):
    return {'modules': {'top': {'cells': cells}}}


class ResourceInventory(unittest.TestCase):
    def test_hierarchy_counts_instances_and_ignores_uninstantiated_modules(self):
        netlist = {'modules': {
            'top': {'cells': {'left': cell('child'), 'right': cell('child'),
                              'combine': cell('$_XOR_')}},
            'child': {'cells': {'logic': cell('$_AND_'),
                                'state': cell('$dffe', {'Q': [4, 5, 6]})}},
            'unused': {'cells': {'unreachable': cell('$dff', {'Q': list(range(100))})}},
        }}
        result = measure.inventory(netlist, 'top')
        self.assertEqual(result['total_generic_leaf_cells'], 5)
        self.assertEqual(result['cells_by_type'],
                         {'$_AND_': 2, '$_XOR_': 1, '$dffe': 2})
        self.assertEqual(result['sequential_bits'], 6)

    def test_collected_memory_geometry_is_weighted_by_instance(self):
        ram = cell('$mem_v2', {'RD_DATA': list(range(8))},
                   {'WIDTH': format(8, '032b'), 'SIZE': format(17, '032b')})
        netlist = {'modules': {
            'top': {'cells': {'bank0': cell('bank'), 'bank1': cell('bank')}},
            'bank': {'cells': {'ram': ram}},
        }}
        result = measure.inventory(netlist, 'top')
        self.assertEqual(result['inferred_memory_count'], 2)
        self.assertEqual(result['inferred_memory_bits'], 272)
        self.assertEqual(result['sequential_bits'], 0)
        self.assertEqual({m['path'] for m in result['inferred_memories']},
                         {'top/bank0/ram', 'top/bank1/ram'})
        self.assertTrue(all((m['width'], m['words'], m['bits']) == (8, 17, 136)
                            for m in result['inferred_memories']))

    def test_storage_counts_q_width_for_coarse_and_mapped_types(self):
        for kind in ('$ff', '$dff', '$dffe', '$dffsr', '$dffsre', '$sdffce',
                     '$dlatch', '$dlatchsr', '$_FF_', '$_DFF_P_',
                     '$_SDFFE_PP0P_', '$_DLATCHSR_PPP_', '$_SR_PP_'):
            with self.subTest(kind=kind):
                # Bits include constants: storage width follows the Q port,
                # independently of numeric signal IDs or other input widths.
                result = measure.inventory(design({'u': cell(
                    kind, {'Q': [31, '0', 80], 'D': list(range(20))})}), 'top')
                self.assertEqual(result['sequential_bits'], 3)
                self.assertEqual(result['total_generic_leaf_cells'], 1)

    def test_unknown_q_storage_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Unclassified Q-output cell.*new_storage'):
            measure.inventory(design({'u': cell('$new_storage', {'Q': [1, 2]})}), 'top')

    def test_uncollected_memory_cannot_be_silently_omitted(self):
        netlist = design({})
        netlist['modules']['top']['memories'] = {
            'ram': {'width': 32, 'size': 1024, 'start_offset': 0}}
        with self.assertRaisesRegex(AssertionError, 'collected memory cells'):
            measure.inventory(netlist, 'top')


class MeasurementCommand(unittest.TestCase):
    def source_tree(self, root):
        (root / 'scripts').mkdir()
        (root / 'rtl/t425').mkdir(parents=True)
        (root / 'scripts/rtl_sources.py').write_text(
            "HEADERS = ('rtl/t425/header.vh',)\n"
            "def sources_for(top, root):\n"
            "    return [root / 'rtl/example.v']\n")
        (root / 'rtl/example.v').write_bytes(b'module t425_hw; endmodule\n')
        (root / 'rtl/t425/header.vh').write_bytes(b'// immutable header\n')

    def arguments(self, root, out):
        return ['measure_observation.py', '--source-root', str(root),
                '--output', str(out), '--profile', 'integer']

    def test_existing_output_refused_without_touching_evidence_or_running_yosys(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.source_tree(root)
            out = root / 'evidence'
            out.mkdir()
            marker = out / 'results.json'
            marker.write_bytes(b'previous qualified evidence\n')
            with mock.patch.object(sys, 'argv', self.arguments(root, out)), \
                    mock.patch.object(measure.subprocess, 'run') as run, \
                    mock.patch.object(measure.subprocess, 'check_output') as version, \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    measure.main()
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(marker.read_bytes(), b'previous qualified evidence\n')
            self.assertEqual(list(out.iterdir()), [marker])
            run.assert_not_called()
            version.assert_not_called()

    def test_snapshot_hashes_describe_tool_inputs_despite_later_source_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.source_tree(root)
            out = root / 'evidence'
            original = (root / 'rtl/example.v').read_bytes()
            original_header = (root / 'rtl/t425/header.vh').read_bytes()
            pre = {'modules': {'t425_hw': {'cells': {
                'state': cell('$dff', {'Q': [1, 2]}),
                'ram': cell('$mem_v2', {}, {'WIDTH': '00001000', 'SIZE': '00000100'}),
            }}}}
            mapped = {'modules': {'t425_hw': {'cells': {
                'q0': cell('$_DFF_P_', {'Q': [1]}),
                'q1': cell('$_DFF_P_', {'Q': [2]}),
                'gate': cell('$_AND_'),
            }}}}

            def tool(command, **kwargs):
                self.assertEqual(command[:3], ['yosys', '-T', '-s'])
                self.assertEqual(Path(command[3]), out / 'synthesis.ys')
                self.assertEqual(Path(kwargs['cwd']), out)
                self.assertEqual((out / 'input/rtl/example.v').read_bytes(), original)
                self.assertEqual((out / 'input/rtl/t425/header.vh').read_bytes(), original_header)
                # Emulate a checkout edit after the measured snapshot was made.
                (root / 'rtl/example.v').write_bytes(b'changed after capture\n')
                (out / 'pre-memory-map.json').write_text(json.dumps(pre))
                (out / 'mapped.json').write_text(json.dumps(mapped))
                return subprocess.CompletedProcess(command, 0)

            with mock.patch.object(sys, 'argv', self.arguments(root, out)), \
                    mock.patch.object(measure.subprocess, 'run', side_effect=tool) as run, \
                    mock.patch.object(measure.subprocess, 'check_output',
                                      return_value='Yosys test-version\n'), \
                    redirect_stdout(io.StringIO()):
                measure.main()
            run.assert_called_once()
            result = json.loads((out / 'results.json').read_text())
            self.assertEqual(result['source_sha256']['rtl/example.v'],
                             hashlib.sha256(original).hexdigest())
            self.assertEqual(result['source_sha256']['rtl/t425/header.vh'],
                             hashlib.sha256(original_header).hexdigest())
            self.assertEqual((out / 'input/rtl/example.v').read_bytes(), original)
            self.assertNotEqual((root / 'rtl/example.v').read_bytes(), original)
            self.assertEqual(result['pre_memory_map']['inferred_memory_bits'], 32)
            self.assertEqual(result['mapped']['total_generic_leaf_cells'], 3)
            self.assertEqual(result['mapped']['sequential_bits'], 2)
            self.assertEqual(result['tool'], 'Yosys test-version')
            self.assertEqual(result['exit_code'], 0)
            self.assertEqual(result['synthesis_script_sha256'], hashlib.sha256(
                (out / 'synthesis.ys').read_bytes()).hexdigest())

    def test_hardware_observation_on_is_rejected_before_tool_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / 'evidence'
            args = self.arguments(root, out) + ['--observation', 'on']
            with mock.patch.object(sys, 'argv', args), \
                    mock.patch.object(measure.subprocess, 'run') as run, \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    measure.main()
            self.assertEqual(error.exception.code, 2)
            self.assertFalse(out.exists())
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
