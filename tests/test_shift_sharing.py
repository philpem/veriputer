"""Alternating word/long shifts must replace all shared operand state."""
from scripts.run_sim import build
from tests.core_edge_utils import BaseCoreRtl


class TestShiftSharing(BaseCoreRtl):
    def test_alternating_width_direction_and_count_boundaries(self):
        operations = [('shl', 0, 0x41), ('lshr', 1, 0x35),
                      ('shr', 31, 0x40), ('lshl', 32, 0x36),
                      ('shl', 33, 0x41), ('lshr', 64, 0x35),
                      ('shr', 1000, 0x40), ('lshl', 65, 0x36)]
        source = ''
        expected = []
        for b, c in ((0x89abcdef, 0x12345678),
                     (0xffffffff, 0x80000001), (1, 0xffffffff)):
            for name, count, opcode in operations:
                source += f'ldc {c}\nldc {b}\nldc {count}\n{name}\n'
                if name.startswith('l'):
                    value = (c << 32) | b
                    result = (value >> count if name == 'lshr' else value << count)
                    result &= (1 << 64) - 1
                    registers = (result & 0xffffffff, result >> 32, result >> 32)
                else:
                    result = (b >> count if name == 'shr' else b << count)
                    registers = (result & 0xffffffff, c, c)
                expected.append((opcode, registers))
        # Each case retires three operand loads and one shift; prefixes are
        # part of those instructions and have no separate retirement record.
        steps = 4 * len(expected)
        for algorithm in ('serial', 'barrel'):
            for timing in (0, 1):
                with self.subTest(algorithm=algorithm, timing=timing):
                    self.exe = build('cpu_link_boot', shift_algorithm=algorithm,
                                     accurate_instruction_timing=timing)
                    records = self.run_source(source, steps)
                    shifts = [row for row in records if row['fn'] == 15 and
                              row['op'] in (0x35, 0x36, 0x40, 0x41)]
                    self.assertEqual([(row['op'], (row['A'], row['B'], row['C']))
                                      for row in shifts], expected)
