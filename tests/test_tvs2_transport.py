"""Original bootstrap fixtures exercise the TVS2 transport without external TVS."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('transport_tvs2', ROOT / 'scripts/run_tvs2.py')
tvs2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tvs2)


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class Tvs2Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = tvs2.build(ROOT / 'obj' / 'tvs2_transport_fixtures')

    def replay(self, stream, *options):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / 'original.tbo'
            output = Path(directory) / 'actual.bin'
            program.write_bytes(stream)
            result = subprocess.run([
                str(self.executable), '--program', str(program), '--output', str(output),
                '--run-cycles', '1000', '--max-cycles', '20000', '--no-loader-reset', '1', *options,
            ], capture_output=True, text=True, timeout=30)
            return result.returncode, json.loads(result.stdout), output.read_bytes()

    def assert_alias_rejected(self, arguments, protected):
        contents = {path: path.read_bytes() for path in protected}
        result = subprocess.run([str(self.executable), *arguments],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('paths must be distinct', result.stderr)
        for path, original in contents.items():
            self.assertEqual(path.read_bytes(), original)

    def test_alias_outputs_cannot_truncate_boot_inputs(self):
        import os
        stream = bytes([3, 0x21, 0x2f, 0xff])
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            program = base / 'original.tbo'
            other = base / 'other.tbo'
            program.write_bytes(stream)
            other.write_bytes(stream)
            for role in ('--program', '--predecessor-program', '--recovery-program'):
                for alias in ('same', 'dot', 'symlink', 'hardlink'):
                    with self.subTest(role=role, alias=alias):
                        if alias == 'same':
                            output = str(program)
                        elif alias == 'dot':
                            output = str(base) + '/./original.tbo'
                        else:
                            link = base / ('alias-' + alias)
                            link.unlink(missing_ok=True)
                            if alias == 'symlink':
                                link.symlink_to(program)
                            else:
                                os.link(program, link)
                            output = str(link)
                        arguments = ['--program', str(program if role == '--program' else other),
                                     '--output', output]
                        if role != '--program':
                            arguments += [role, str(program)]
                        self.assert_alias_rejected(arguments, (program, other))

    def test_trace_alias_cannot_truncate_inputs_or_outputs(self):
        import os
        stream = bytes([3, 0x21, 0x2f, 0xff])
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            program = base / 'original.tbo'
            other = base / 'other.tbo'
            program.write_bytes(stream)
            other.write_bytes(stream)
            for role in ('--program', '--predecessor-program', '--recovery-program'):
                for alias in ('same', 'dot', 'symlink', 'hardlink'):
                    with self.subTest(role=role, alias=alias):
                        if alias == 'same':
                            trace = str(program)
                        elif alias == 'dot':
                            trace = str(base) + '/./original.tbo'
                        else:
                            link = base / ('trace-alias-' + alias)
                            link.unlink(missing_ok=True)
                            if alias == 'symlink':
                                link.symlink_to(program)
                            else:
                                os.link(program, link)
                            trace = str(link)
                        output = base / 'missing-output.bin'
                        arguments = ['--program', str(program if role == '--program' else other),
                                     '--output', str(output), '--trace-out', trace]
                        if role != '--program':
                            arguments += [role, str(program)]
                        self.assert_alias_rejected(arguments, (program, other))
                        self.assertFalse(output.exists())
            # Both destinations are missing: lexical normalisation still
            # detects aliasing before either file can be created.
            missing = base / 'missing-result.bin'
            self.assert_alias_rejected(['--program', str(program), '--output', str(missing),
                '--trace-out', str(base) + '/./missing-result.bin'], (program,))
            self.assertFalse(missing.exists())
            existing = base / 'existing-result.bin'
            existing.write_bytes(b'keep this evidence')
            alias = base / 'existing-result-hardlink.bin'
            os.link(existing, alias)
            self.assert_alias_rejected(['--program', str(program), '--output', str(existing),
                '--trace-out', str(alias)], (program, existing))

    def session_replay(self, programs, fills=None, analyses=None, recoveries=None):
        """Author a plan without reference files or register seeding."""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            rows = []
            for i, program in enumerate(programs):
                boot = base / f'original_{i}.tbo'
                boot.write_bytes(bytes([len(program)]) + program)
                recovery = '-'
                if recoveries and recoveries[i] is not None:
                    helper = base / f'helper_{i}.tbo'
                    helper.write_bytes(bytes([len(recoveries[i])]) + recoveries[i])
                    recovery = str(helper)
                rows.append('\t'.join([f'case_{i}', str(boot), str(base / f'actual_{i}.bin'),
                    str(fills[i] if fills else 0), str(analyses[i] if analyses else 0), recovery,
                    str(base / f'metadata_{i}.json'), '1']))
            plan = base / 'original-plan.tsv'
            plan.write_text('\n'.join(rows) + '\n')
            process = subprocess.run([str(self.executable), '--session-plan', str(plan),
                '--run-cycles', '1000', '--max-cycles', '20000', '--recovery-wait-cycles', '1000'],
                capture_output=True, text=True, timeout=30)
            metadata = [json.loads((base / f'metadata_{i}.json').read_text())
                        if (base / f'metadata_{i}.json').exists() else None for i in range(len(programs))]
            outputs = [(base / f'actual_{i}.bin').read_bytes()
                       if (base / f'actual_{i}.bin').exists() else b'' for i in range(len(programs))]
            return process, metadata, outputs

    def test_ordered_loader_reset_preserves_context_and_drains_last_poke(self):
        from tpasm import assemble
        first = assemble('ldc 17\nldc 34\nstart\n')[0]
        probe = assemble('stl 1\nstl 2\nstl 3\nstart\n')[0]
        process, metadata, outputs = self.session_replay([first, probe], fills=[0xffffffff, 0])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual([m['status'] for m in metadata], ['ok', 'ok'])
        self.assertEqual([m['program_bytes'] for m in metadata], [len(first)+1, len(probe)+1])
        workspace = (0x80000070 + len(probe) + 3) & ~3
        # The normal loader reset snapshots the still-live bootstrap context;
        # core fixtures separately establish its source-reading semantics.
        words = struct.unpack_from('<III', outputs[1], workspace-0x80000000+4)
        self.assertEqual(words, (0x80000070 + len(first), 0x80000071, 0x80000010))
        self.assertEqual(outputs[0][-4:], bytes([255])*4)
        self.assertEqual(outputs[1][-4:], bytes(4))

    def test_transport_failure_stops_dependent_session_rows(self):
        from tpasm import assemble
        spin = assemble('spin:\nj spin\n')[0]
        target = assemble('start\n')[0]
        process, metadata, outputs = self.session_replay([spin, target])
        self.assertNotEqual(process.returncode, 0)
        summary = json.loads(process.stdout)
        self.assertEqual((summary['session_cases'], summary['planned_cases']), (1, 2))
        self.assertEqual(metadata[0]['status'], 'run_limit')
        self.assertIsNone(metadata[1])
        self.assertEqual(outputs, [b'', b''])

    def test_session_recovery_uses_normal_reset_for_halted_program(self):
        from tpasm import assemble
        halt = assemble('sethalterr\nseterr\nstart\n')[0]
        helper = assemble('testpranal\nldc 0x800001fc\nstnl 0\nstart\n')[0]
        process, metadata, outputs = self.session_replay([halt], recoveries=[helper])
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(metadata[0]['recovery_bytes'], len(helper)+1)
        self.assertEqual(struct.unpack_from('<I', outputs[0], 508)[0], 0)

    def test_start_rearms_real_poke_peek_and_preserves_low_page(self):
        # Count three followed by opr #1FF. The image and expected invariant
        # are authored here; no external corpus or reference data is needed.
        for fill in (0, 0xffffffff):
            with self.subTest(fill=fill):
                code, status, output = self.replay(bytes([3, 0x21, 0x2f, 0xff]),
                                                   '--fill', str(fill))
                self.assertEqual(code, 0, status)
                self.assertEqual(status['status'], 'ok')
                self.assertEqual(status['program_bytes'], 4)
                self.assertEqual(status['output_bytes'], 512)
                self.assertEqual(len(output), 512)
                self.assertEqual(output[:112], struct.pack('<I', fill) * 28)
                self.assertEqual(output[-4:], struct.pack('<I', fill))
                self.assertEqual(output[112:115], bytes([0x21, 0x2f, 0xff]))

    def test_device_identity_reaches_hardware_bootstrap(self):
        from tpasm import assemble
        code_bytes = assemble('lddevid\nldc 0x800001fc\nstnl 0\nstart\n')[0]
        code, status, output = self.replay(bytes([len(code_bytes)]) + code_bytes)
        self.assertEqual(code, 0, status)
        self.assertEqual(struct.unpack_from('<I', output, 508)[0], 2)

    def test_predecessor_replay_retains_actual_bootstrap_context(self):
        from tpasm import assemble
        first = assemble('ldc 17\nldc 34\nstart\n')[0]
        target = assemble('stl 1\nstl 2\nstl 3\nstart\n')[0]
        with tempfile.TemporaryDirectory() as directory:
            predecessor = Path(directory) / 'original-predecessor.tbo'
            predecessor.write_bytes(bytes([len(first)]) + first)
            code, status, output = self.replay(
                bytes([len(target)]) + target,
                '--predecessor-program', str(predecessor),
                '--predecessor-fill', '0xffffffff', '--fill', '0')
        self.assertEqual(code, 0, status)
        self.assertEqual(status['predecessor_bytes'], len(first) + 1)
        workspace = (0x80000070 + len(target) + 3) & ~3
        self.assertEqual(struct.unpack_from('<III', output, workspace - 0x80000000 + 4),
                         (0x80000070 + len(first),
                          ((0x80000070 + len(first) + 3) & ~3) | 1,
                          0x80000010))
        self.assertEqual(output[:112], bytes(112))
        self.assertEqual(status['output_bytes'], 512)

    def test_idle_program_is_not_success(self):
        # j 0 repeats forever without returning to the bootstrap receiver.
        code, status, output = self.replay(bytes([2, 0, 0]))
        self.assertNotEqual(code, 0)
        self.assertEqual(status['status'], 'run_limit')
        self.assertEqual(output, b'')

    def test_missing_boot_bytes_cannot_produce_a_dump(self):
        code, status, output = self.replay(bytes([8, 0x21, 0x2f, 0xff]))
        self.assertNotEqual(code, 0)
        self.assertEqual(status['status'], 'run_limit')
        self.assertEqual(status['program_bytes'], 4)
        self.assertEqual(status['output_bytes'], 0)
        self.assertEqual(output, b'')

    def test_deadline_includes_reset_edges(self):
        code, status, output = self.replay(bytes([3, 0x21, 0x2f, 0xff]),
                                           '--max-cycles', '10')
        self.assertEqual(code, 3)
        self.assertEqual(status['status'], 'cycle_limit')
        self.assertEqual(status['cycles'], 10)
        self.assertEqual(status['program_bytes'], 0)
        self.assertEqual(output, b'')
