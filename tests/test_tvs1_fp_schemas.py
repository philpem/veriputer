"""Original synthetic protocol fixtures; no downloaded vectors or boot bytes."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import run_tvs1 as runner
from scripts.tvs1_schemas import INPUT_BYTES, describe, fp_schema, validate_program
from tools.tp_isa import encode_direct, encode_opr


def boot(input_bytes, output_bytes):
    # An original minimal boot block with the reviewed transport shape.
    code = b''
    for size, opcode in ((input_bytes, 7), (output_bytes, 11)):
        code += bytes(encode_direct(4, size//4)) + bytes(encode_opr(0x34)) + bytes(encode_opr(opcode))
    return bytes([len(code)]) + code


class FpSchemas(unittest.TestCase):
    def fixture(self, directory, name='fpdup___sn', inp='fpu_1sn.bin', output_size=32):
        for folder in ('one/ref/T805G', 'one/tbo', 'one/inp'):
            (directory/folder).mkdir(parents=True, exist_ok=True)
        (directory/f'one/tbo/{name}.tbo').write_bytes(boot(INPUT_BYTES[inp], output_size))
        (directory/f'one/inp/{inp}').write_bytes(bytes(INPUT_BYTES[inp]))
        (directory/f'one/ref/T805G/{name}.out').write_bytes(bytes(output_size))
        (directory/'one/ref/t805g.cmd').write_text(
            f'tboldr.exe ..\\tbo\\{name}.tbo ..\\inp\\{inp} .\\T805G\\{name}.out {hex(output_size)}\n')
        return runner.inventory(directory, 't805g')[0]

    def test_reviewed_input_geometries(self):
        self.assertEqual(len(INPUT_BYTES), 14)
        for name, source, size in (
                ('fpdup___sn','fpu_1sn.bin',32), ('fprev_rmdb','fpu_2db.bin',48),
                ('fpldnlsni___','fpumisn.bin',48), ('fpldnldbi_rn','fpumidb.bin',64),
                ('i64tor32___','fpu_i64.bin',8), ('r32toi64_rm','fpu_r32.bin',12),
                ('fpur32tor64_rp','fpu_1sn.bin',48)):
            with self.subTest(name=name):
                schema = fp_schema(name, source)
                self.assertEqual(schema['output_bytes'], size)
                validate_program(boot(schema['input_bytes'], size), schema)

    def test_unknown_and_conflicting_schemas_fail_closed(self):
        for name, source in (('fpnew___sn','fpu_1sn.bin'),
                             ('i32tor64___','fpu_r32.bin'), ('fpdup___sn','unknown.bin')):
            with self.assertRaisesRegex(ValueError, 'schema|source'):
                fp_schema(name, source)

    def test_raw_nan_payload_signed_zero_and_short_field(self):
        schema = fp_schema('fpdup___sn','fpu_1sn.bin')
        data = bytes(16) + bytes.fromhex('0100c07f0000008000000000') + bytes(4)
        result = describe(data, schema['output_fields'])
        self.assertEqual(result['FA_slot']['bits'], '7fc00001')
        self.assertEqual(result['FB_slot']['bits'], '80000000')
        self.assertFalse(describe(data[:17],schema['output_fields'])['FA_slot']['complete'])

    def test_reference_profile_and_stale_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = self.fixture(root)
            self.assertEqual(case['reference_profile'], 't805g')
            self.assertEqual(case['input_packet_bytes'], 32)
            self.assertEqual(len(case['manifest_sha256']),64)
            with self.assertRaises(FileNotFoundError):
                runner.inventory(root)  # Default remains T425A.
            case['input'].write_bytes(bytes([1])+bytes(31))
            with self.assertRaisesRegex(ValueError, 'changed since inventory'):
                runner.run_case(case, root/'fake',root/'outputs',0,1,20)

    def test_output_geometry_must_match_boot_and_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'transport'):
                self.fixture(Path(tmp), output_size=16)
        schema = fp_schema('fpdup___sn','fpu_1sn.bin')
        with self.assertRaisesRegex(ValueError,'single-block'):
            validate_program(b'',schema)

    def test_partial_input_and_integral_but_wrong_output_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); case = self.fixture(root)
            case['input'].write_bytes(bytes(33))
            with self.assertRaisesRegex(ValueError, 'geometry'):
                runner.inventory(root, 't805g')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); case = self.fixture(root)
            case['reference'].write_bytes(bytes(64))
            manifest = root/'one/ref/t805g.cmd'
            manifest.write_text(manifest.read_text().replace('0x20', '0x40'))
            with self.assertRaisesRegex(ValueError, 'geometry'):
                runner.inventory(root, 't805g')

    def test_complete_fp_record_and_consumption_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp);case = self.fixture(root)
            def execute(cmd, **kwargs):
                Path(cmd[cmd.index('--output')+1]).write_bytes(bytes(31))
                return subprocess.CompletedProcess(cmd,0,
                    '{"input_bytes":32,"program_bytes":%d}' % case['program'].stat().st_size,'')
            with mock.patch.object(runner.subprocess,'run',side_effect=execute):
                result=runner.run_case(case,root/'fake',root/'outputs',0,1,20)
            self.assertEqual(result['status'],'fail')
            self.assertEqual(result['output_records_expected'],1)
            self.assertEqual(result['output_records_tested'],0)
            self.assertEqual(result['missing_output_bytes'],1)
            self.assertFalse(result['first_mismatch']['fields']['actual']['fp_no_error']['complete'])
