"""Encoding/decoding tests. Vectors from devzendo TestDirectInstructionEncoder
(validated against "The Transputer Handbook" p24 algorithm), plus hardware
semantics round-trips."""

import unittest

from tp_isa import (F, SECONDARY, encode_direct, encode_opr, decode_next, encode_rel,
                    TEST_OPS, T800_OPS, T805_EXCLUDED_OPS, T805_FPU_OPS,
                    T805_FPU_KNOWN_OPS, T805_FPU_FUTURE_OPS,
                    T805_FPENTRY_SELECTORS, is_secondary_available,
                    secondary_unavailability, validate_instruction_options)


def ldc(arg):
    return encode_direct(F['ldc'], arg)


class TestDevzendoVectors(unittest.TestCase):
    def test_positive_nybble(self):
        self.assertEqual(ldc(0x0C), bytes([0x4C]))

    def test_positive_nybble_max(self):
        self.assertEqual(ldc(0x0F), bytes([0x4F]))

    def test_positive_double_1(self):
        self.assertEqual(ldc(0x10), bytes([0x21, 0x40]))

    def test_positive_double_2(self):
        self.assertEqual(ldc(0x11), bytes([0x21, 0x41]))

    def test_positive_byte(self):
        self.assertEqual(ldc(0x28), bytes([0x22, 0x48]))

    def test_positive_word(self):
        self.assertEqual(ldc(257), bytes([0x21, 0x20, 0x41]))

    def test_positive_dword(self):
        self.assertEqual(ldc(0x1234ABCD),
                         bytes([0x21, 0x22, 0x23, 0x24, 0x2A, 0x2B, 0x2C, 0x4D]))

    def test_positive_max_dword(self):
        self.assertEqual(ldc(0x7FFFFFFF),
                         bytes([0x27, 0x2F, 0x2F, 0x2F, 0x2F, 0x2F, 0x2F, 0x4F]))

    def test_negative_nybble_minus_two(self):
        self.assertEqual(ldc(-2), bytes([0x60, 0x4E]))

    def test_negative_nybble_minus_one(self):
        self.assertEqual(ldc(-1), bytes([0x60, 0x4F]))

    def test_negative_nybble(self):
        self.assertEqual(ldc(-0x0C), bytes([0x60, 0x44]))

    def test_negative_byte(self):
        self.assertEqual(ldc(-0x28), bytes([0x62, 0x48]))

    def test_negative_word(self):
        self.assertEqual(ldc(-257), bytes([0x61, 0x2F, 0x4F]))

    def test_negative_max_dword(self):
        self.assertEqual(ldc(-0x80000000),
                         bytes([0x67, 0x20, 0x20, 0x20, 0x20, 0x20, 0x20, 0x40]))


class TestSecondaryEncoding(unittest.TestCase):
    def test_single_nibble(self):
        self.assertEqual(encode_opr(SECONDARY['add']), bytes([0xF5]))
        self.assertEqual(encode_opr(SECONDARY['rev']), bytes([0xF0]))

    def test_mint(self):
        self.assertEqual(encode_opr(SECONDARY['mint']), bytes([0x24, 0xF2]))

    def test_lddevid(self):
        self.assertEqual(encode_opr(SECONDARY['lddevid']),
                         bytes([0x21, 0x27, 0xFC]))

    def test_ldmemstartval(self):
        # t425.pdf table 11.10 memory code 27FE
        self.assertEqual(encode_opr(SECONDARY['ldmemstartval']),
                         bytes([0x27, 0xFE]))

    def test_t425_completions_and_debugger_codes(self):
        # Memory codes from the IMS T425 datasheet tables 11.10/11.13/11.14
        # and the debugger table 11.20 (tn61 uses the same encodings).
        cases = {
            'testpranal':  bytes([0x22, 0xFA]),
            'saveh':       bytes([0x23, 0xFE]),
            'savel':       bytes([0x23, 0xFD]),
            'dup':         bytes([0x25, 0xFA]),
            'pop':         bytes([0x27, 0xF9]),
            'wsubdb':      bytes([0x28, 0xF1]),
            'break':       bytes([0x2B, 0xF1]),
            'clrj0break':  bytes([0x2B, 0xF2]),
            'setj0break':  bytes([0x2B, 0xF3]),
            'testj0break': bytes([0x2B, 0xF4]),
            'timerdisableh': bytes([0x27, 0xFA]),
            'timerdisablel': bytes([0x27, 0xFB]),
            'timerenableh':  bytes([0x27, 0xFC]),
            'timerenablel':  bytes([0x27, 0xFD]),
        }
        for name, enc in cases.items():
            self.assertEqual(encode_opr(SECONDARY[name]), enc, name)

    def test_t800_instruction_codes(self):
        # ACWG "Additional instructions on IMS T800" (D.5.1), memory codes.
        cases = {
            'dup':          bytes([0x25, 0xFA]),
            'move2dinit':   bytes([0x25, 0xFB]),
            'move2dall':    bytes([0x25, 0xFC]),
            'move2dnonzero': bytes([0x25, 0xFD]),
            'move2dzero':   bytes([0x25, 0xFE]),
            'crcword':      bytes([0x27, 0xF4]),
            'crcbyte':      bytes([0x27, 0xF5]),
            'bitcnt':       bytes([0x27, 0xF6]),
            'bitrevword':   bytes([0x27, 0xF7]),
            'bitrevnbits':  bytes([0x27, 0xF8]),
            'wsubdb':       bytes([0x28, 0xF1]),
        }
        for name, enc in cases.items():
            self.assertEqual(encode_opr(SECONDARY[name]), enc, name)

    def test_undocumented_register_test_codes(self):
        # Harriman, "Transputer Instruction Set Appendix" (Nov 1988),
        # "Register Testing Operation Codes" and "Processor Initialisation
        # Operation Codes" tables (operation code -> memory code).
        cases = {
            'testlds':      (0x23, bytes([0x22, 0xF3])),
            'testlde':      (0x24, bytes([0x22, 0xF4])),
            'testldd':      (0x25, bytes([0x22, 0xF5])),
            'teststs':      (0x26, bytes([0x22, 0xF6])),
            'testste':      (0x27, bytes([0x22, 0xF7])),
            'teststd':      (0x28, bytes([0x22, 0xF8])),
            'testhardchan': (0x2D, bytes([0x22, 0xFD])),
        }
        for name, (op, enc) in cases.items():
            self.assertEqual(SECONDARY[name], op, name)
            self.assertEqual(encode_opr(SECONDARY[name]), enc, name)

    def test_start_memory_code(self):
        # start (#1FF) = pfix 1, pfix F, opr F  -> 21 2F FF (Harriman Appendix;
        # t425.pdf table 11.10 processor-initialisation codes).
        self.assertEqual(SECONDARY['start'], 0x1FF)
        self.assertEqual(encode_opr(SECONDARY['start']), bytes([0x21, 0x2F, 0xFF]))


class TestDecodeSemantics(unittest.TestCase):
    """decode_next must reproduce the Oreg accumulation rules exactly."""

    def decode(self, data, iptr=0):
        return decode_next(data, iptr)

    def check(self, arg):
        enc = ldc(arg)
        _, fn, op = self.decode(enc)
        self.assertEqual(fn, F['ldc'])
        self.assertEqual(op, arg & 0xFFFFFFFF if arg >= 0 else arg + (1 << 32) & 0xFFFFFFFF)
        self.assertEqual(op - (1 << 32) if op & 0x80000000 else op, arg)

    def test_roundtrip_small(self):
        for v in list(range(-40, 41)) + [0x1234, -0x1234, 0x7FFFFFFF, -0x80000000,
                                         257, -257, 0x1234ABCD, -0x1234ABCD]:
            self.check(v)

    def test_pfix_nfix_mixed(self):
        # ldc -257 = [nfix 1, pfix 0xf, ldc 0xf]:
        #   nfix 1 -> ~(0x1F) = -32; pfix 0xf -> (-32|0xf)<<4 = -272; ldc 0xf -> -257
        _, fn, op = self.decode(bytes([0x61, 0x2F, 0x4F]))
        self.assertEqual(fn, F['ldc'])
        self.assertEqual(op - (1 << 32), -257)

    def test_rel_encoding(self):
        # j at addr 0 to target 0x100: offset = 0x100 - (0 + len)
        for target in (0x10, 0x100, 0x10000, 4, 8):
            enc = encode_rel(F['j'], 0, target)
            _, fn, op = self.decode(enc)
            self.assertEqual(fn, F['j'])
            self.assertEqual(0 + len(enc) + op, target)


class TestInstructionAvailability(unittest.TestCase):
    def test_invalid_fpu_configuration(self):
        with self.assertRaisesRegex(ValueError, 'requires INCLUDE_T800_OPS'):
            validate_instruction_options(include_t805_fpu=True)
        for t800, fpu in ((False, False), (True, False), (True, True)):
            validate_instruction_options(include_t800_ops=t800, include_t805_fpu=fpu)

    def test_default_gates(self):
        for name in TEST_OPS | T805_EXCLUDED_OPS | {'fptesterr', 'fmul'}:
            self.assertTrue(is_secondary_available(name), name)
        for name in T800_OPS:
            self.assertIn('INCLUDE_T800_OPS', secondary_unavailability(name))
        for name in ('fpchkerror', 'fpentry'):
            self.assertIn('INCLUDE_T805_FPU', secondary_unavailability(name))

    def test_t805_exclusions_and_independent_test_gate(self):
        options = dict(include_t800_ops=True, include_t805_fpu=True)
        for name in T805_EXCLUDED_OPS:
            self.assertFalse(is_secondary_available(name, **options), name)
        for name in T800_OPS | T805_FPU_OPS | {'fmul'}:
            self.assertTrue(is_secondary_available(name, **options), name)
        self.assertFalse(is_secondary_available('testlds', include_test_ops=False,
                                               **options))
        self.assertTrue(is_secondary_available('testpranal', include_test_ops=False,
                                              **options))

    def test_inventory_exposes_implemented_arithmetic(self):
        self.assertEqual(T805_FPU_OPS | T805_FPU_FUTURE_OPS,
                         frozenset(T805_FPU_KNOWN_OPS))
        self.assertFalse(T805_FPU_OPS & T805_FPU_FUTURE_OPS)
        for name in T805_FPU_FUTURE_OPS | {'unknown'}:
            self.assertFalse(is_secondary_available(name, include_t800_ops=True,
                                                   include_t805_fpu=True), name)
        self.assertEqual(T805_FPU_KNOWN_OPS['fpadd'], 0x87)
        self.assertEqual(SECONDARY['fpadd'], 0x87)
        self.assertFalse(T805_FPU_FUTURE_OPS)

    def test_control_codes(self):
        self.assertEqual(encode_opr(SECONDARY['fpchkerror']), b'\x28\xf3')
        self.assertEqual(encode_opr(SECONDARY['fptesterr']), b'\x29\xfc')
        self.assertEqual(encode_opr(SECONDARY['fpentry']), b'\x2a\xfb')
        # ACWG p.157: these are selector values, not secondary opcodes.
        self.assertEqual({name: T805_FPENTRY_SELECTORS[name] for name in (
            'fpuseterr', 'fpuclrerr', 'fpurn', 'fpurz', 'fpurp', 'fpurm')}, {
            'fpuseterr': 0x23, 'fpuclrerr': 0x9c, 'fpurn': 0x22,
            'fpurz': 0x06, 'fpurp': 0x04, 'fpurm': 0x05,
        })
        self.assertEqual(T805_FPENTRY_SELECTORS['fpusqrtlast'], 0x03)
        self.assertEqual(T805_FPENTRY_SELECTORS['fpuchki64'], 0x0f)


if __name__ == '__main__':
    unittest.main()
