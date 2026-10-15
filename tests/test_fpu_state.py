"""Independent raw-state checks; no RTL or host floating-point oracle."""
import json
import unittest

from fpu import FpValue, FpuState


class TestFpuState(unittest.TestCase):
    def test_encoding_validation(self):
        for precision, bits in ((16, 0), (32, -1), (32, 1 << 32),
                                (64, 1 << 64)):
            with self.subTest(precision=precision, bits=bits):
                with self.assertRaises(ValueError):
                    FpValue(bits, precision)

    def test_push_keeps_tagged_encodings_and_discards_old_tail(self):
        state = FpuState()
        values = (FpValue(0x80000000, 32),
                  FpValue(0x7ff0000000000001, 64),
                  FpValue(0x00000001, 32),
                  FpValue(0xffffffffffffffff, 64))
        for value in values:
            state.push(value)
        self.assertEqual((state.fa, state.fb, state.fc),
                         (values[3], values[2], values[1]))

    def test_pop_defined_registers_and_deterministic_tail_policy(self):
        state = FpuState()
        for value in (FpValue(3, 32), FpValue(2, 64), FpValue(1, 32)):
            state.push(value)
        old_fb, old_fc = state.fb, state.fc
        state.pop()
        self.assertEqual((state.fa, state.fb), (old_fb, old_fc))
        # Retention of the undefined tail is model policy, not silicon evidence.
        self.assertEqual(state.fc, old_fc)

    def test_snapshot_is_json_ready_and_does_not_alias_state(self):
        state = FpuState()
        state.fa = FpValue(0x8000000000000000, 64)
        state.error = True
        state.rounding = 'negative'
        snapshot = state.snapshot()
        self.assertEqual(json.loads(json.dumps(snapshot)), snapshot)
        snapshot['stack'][0]['bits'] = 0
        self.assertEqual(state.fa.bits, 0x8000000000000000)
        self.assertEqual(snapshot['rounding'], 'negative')
        self.assertTrue(snapshot['error'])
