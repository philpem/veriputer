"""Identity configuration changes the reported value, not execution features."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from device_ids import CONSTANTS, parse_device_id
from golden import Machine
from tpasm import assemble
from scripts import run_sim, run_tvs1, run_tvs2


class TestDeviceIds(unittest.TestCase):
    def test_names_ranges_and_raw_values(self):
        for name, value in (('T425_A', 0), ('t425b', 1), ('T425C', 2),
                            ('DEVICE_ID_T805_G', 16), ('0xfedcba98', 0xfedcba98),
                            ('4294967295', 0xffffffff)):
            self.assertEqual(parse_device_id(name), value)
        for family, limits in (('T425', (0, 9)), ('T805', (10, 19)),
                               ('T225', (40, 49)), ('T400', (50, 59))):
            self.assertEqual(tuple(CONSTANTS[f'DEVICE_ID_{family}_{part}']
                                   for part in ('MIN', 'MAX')), limits)
        for value in ('T805_Z', '-1', '0x100000000', -1, 1 << 32, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_device_id(value)

    def test_golden_lddevid_push_and_default_are_independent_of_extensions(self):
        self.assertEqual(Machine().device_id, 0)
        for value in (0, 2, 16, 0xfedcba98):
            for enabled in (False, True):
                machine = Machine(device_id=value, include_t800_ops=enabled)
                machine.A, machine.B, machine.C = 17, 34, 51
                machine._op_lddevid()
                self.assertEqual((machine.A, machine.B, machine.C), (value, 17, 34))
                self.assertEqual(machine.include_t800_ops, enabled)

    def test_runner_defaults_and_tvs1_cache_identity(self):
        self.assertEqual(run_tvs1.model_parameters()['DEVICE_ID'], 0)
        self.assertEqual(run_tvs2.model_parameters()['DEVICE_ID'], 2)
        for value in (2, 16, 0xffffffff):
            self.assertEqual(run_tvs1.model_parameters(device_id=value)['DEVICE_ID'], value)
            self.assertNotEqual(run_tvs1.build_directory(),
                                run_tvs1.build_directory(device_id=value))
        for runner in (run_tvs1, run_tvs2):
            self.assertIn('tools/device_ids.py', runner.model_sources())
            self.assertIn('rtl/t425/t425_device_ids.vh', runner.model_sources())

    def test_build_parameter_and_cache_are_shared_by_cli_names_and_numbers(self):
        def build(value):
            with mock.patch.object(run_sim.verilator_cache, 'build_model',
                                   return_value=ROOT / 'obj/fixture/sim') as command, \
                 mock.patch.object(run_sim, 'publish_executable'):
                executable = run_sim.build('ispy_net', device_id=value)
            return executable, command.call_args.args[0]
        baseline, _ = build(0)
        named, command = build('T425_C')
        numeric, _ = build(2)
        self.assertEqual(named, numeric)
        self.assertNotEqual(named, baseline)
        self.assertIn('-GDEVICE_ID=2', command)
        self.assertNotIn('-GINCLUDE_T800_OPS=1', command)

    def test_network_cli_propagates_identity(self):
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--top', 'ispy_net',
                                            '--device-id', 'T425C', '--build-only']), \
             mock.patch.object(run_sim, 'build', return_value='/tmp/ispy_sim') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            run_sim.main()
        self.assertEqual(build.call_args.kwargs['device_id'], 2)

    def test_tvs1_reused_executable_rejects_wrong_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / 'sim'
            executable.write_bytes(b'original fixture')
            stamp = {'sources': run_tvs1.model_sources(),
                     'parameters': run_tvs1.model_parameters(device_id=16),
                     'executable_sha256': run_tvs1.digest(executable)}
            (Path(tmp) / 'build-manifest.json').write_text(json.dumps(stamp))
            run_tvs1.verify_executable(executable, device_id=16)
            with self.assertRaisesRegex(ValueError, 'parameters'):
                run_tvs1.verify_executable(executable, device_id=2)

    def test_golden_trace_cli_preserves_unsigned_identity(self):
        program = assemble('ldc 34\nldc 17\nlddevid\nstopp\n')[0]
        with tempfile.TemporaryDirectory() as tmp:
            binary, trace = Path(tmp) / 'original.bin', Path(tmp) / 'trace.jsonl'
            binary.write_bytes(program)
            subprocess.run([sys.executable, str(ROOT / 'tools/golden_trace.py'),
                            '--bin', str(binary), '--steps', '40', '--out', str(trace),
                            '--device-id', '0xfedcba98'], check=True, capture_output=True)
            records = [json.loads(line) for line in trace.read_text().splitlines()]
            record = next(row for row in records if row['op'] == 0x17c)
            self.assertEqual((record['A'], record['B'], record['C']), (0xfedcba98, 17, 34))

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator unavailable')
    def test_serial_boot_rtl_and_golden_agree_for_named_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'original.bin'
            binary.write_bytes(assemble('ldc 34\nldc 17\nlddevid\najw 4\nstopp\n')[0])
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/run_sim.py'),
                                     '--top', 'boot_serial', '--prog', str(binary),
                                     '--entry', '0x80000070', '--golden', '--steps', '40',
                                     '--device-id', 'T425_C', '--workdir', tmp],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            records = [json.loads(line) for line in (Path(tmp) / 'golden.jsonl').read_text().splitlines()]
            record = next(row for row in records if row['op'] == 0x17c)
            self.assertEqual((record['A'], record['B'], record['C']), (2, 17, 34))

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator unavailable')
    def test_rtl_and_golden_cli_agree_for_nondefault_unsigned_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'original.bin'
            binary.write_bytes(assemble('ldc 34\nldc 17\nlddevid\nstopp\n')[0])
            artifact_root = ROOT / 'sim/build/device-id-link'
            artifact_root.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix='unsigned-', dir=artifact_root))
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/run_sim.py'),
                                     '--top', 't425_top', '--cpu-boot', 'link',
                                     '--prog', str(binary), '--entry', '0x80000070',
                                     '--golden', '--steps', '40', '--device-id', '0xfedcba98',
                                     '--workdir', str(work)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            records = [json.loads(line) for line in (work / 'golden.jsonl').read_text().splitlines()]
            record = next(row for row in records if row['op'] == 0x17c)
            self.assertEqual((record['A'], record['B'], record['C']), (0xfedcba98, 17, 34))


if __name__ == '__main__':
    unittest.main()
