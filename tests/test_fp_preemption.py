"""ACWG 7.10: actual scheduler transitions preserve the low FPU auxiliary bank."""
import unittest
from pathlib import Path

from fp_ops import int_to_fp, unary, binary
from fpu import FpValue
from golden import Machine, NOT_PROCESS_P
from tpasm import assemble


LOW, HIGH, HIGH2 = 0x80000100, 0x80000300, 0x80000500
LOW_WS, HIGH_WS, HIGH2_WS = 0x80002000, 0x80002200, 0x80002400


def load(machine, address, source):
    blob, _ = assemble(source)
    machine.mem.load(address, blob)


class FpPreemptionTests(unittest.TestCase):
    def machine(self, low=None, high=None, enabled=True):
        machine = Machine(iptr=LOW, wptr=LOW_WS, include_t800_ops=True,
                          include_t805_fpu=enabled)
        machine.timeslice_enable = False
        machine.fpu.fa = FpValue(0xffc00035, 32)
        machine.fpu.fb = FpValue(0x0123456789abcdef, 64)
        machine.fpu.fc = FpValue(0x80000000, 32)
        machine.fpu.rounding = 'negative'
        machine.fpu.error = True
        load(machine, LOW, low or f'ldc {HIGH_WS}\nrunp\nspin:\nj spin\n')
        load(machine, HIGH, high or 'fpldzerosn\nldc 156\nfpentry\nstopp\n')
        machine.wword(HIGH_WS-4, HIGH)
        return machine

    def until(self, machine, predicate):
        for _ in range(150):
            machine.step()
            if predicate():
                return
        self.fail('scheduler transition did not occur')

    def test_runp_saves_complete_bank_and_high_to_high_does_not_overwrite(self):
        machine = self.machine(high=f'ldc {HIGH2_WS}\nrunp\nfpldzerosn\nldc 156\nfpentry\nstopp\n')
        load(machine, HIGH2, 'fpldzerodb\nldc 4\nfpentry\nstopp\n')
        machine.wword(HIGH2_WS-4, HIGH2)
        before = machine.fpu.capture_context()
        self.until(machine, lambda: machine.Wptr == HIGH_WS)
        self.assertEqual(machine.fpu.auxiliary, before)
        self.assertEqual(machine.fpu.capture_context(), before)
        self.until(machine, lambda: machine.Wptr == HIGH2_WS)
        self.assertEqual(machine.fpu.auxiliary, before)
        self.assertNotEqual(machine.fpu.capture_context(), before)
        self.until(machine, lambda: machine.Wptr == LOW_WS)
        self.assertEqual(machine.fpu.capture_context(), before)
        self.assertIsNone(machine.fpu.auxiliary)

    def test_auxiliary_bank_preserves_noround_hidden_significand(self):
        machine = self.machine()
        source = FpValue((1023 << 52) | (1 << 28) | (1 << 22), 64)
        machine.fpu.fa = unary('noround', source)[0]
        machine.fpu.rounding = 'nearest'
        self.until(machine, lambda: machine.Wptr == HIGH_WS)
        self.assertEqual(machine.fpu.auxiliary['fa'].extended_bits, source.bits)
        self.until(machine, lambda: machine.Wptr == LOW_WS)
        self.assertEqual(machine.fpu.fa.extended_bits, source.bits)
        rounded, _ = binary('add', machine.fpu.fa, FpValue(0, 32))
        self.assertEqual(rounded.bits, 0x3f800001)

    def test_low_sqrt_continuation_restored_after_high_own_sqrt(self):
        low = (f'ldc 1\nfpentry\nldc 2\nfpentry\nldc {HIGH_WS}\nrunp\n'
               'ldc 2\nfpentry\nldc 3\nfpentry\nspin:\nj spin\n')
        high = ('fpldzerosn\nldc 1\nfpentry\nldc 2\nfpentry\n'
                'ldc 2\nfpentry\nldc 3\nfpentry\nstopp\n')
        machine = self.machine(low, high)
        machine.fpu.fa = int_to_fp(81, 32)[0]
        self.until(machine, lambda: machine.Wptr == HIGH_WS)
        saved = machine.fpu.auxiliary
        self.assertEqual(saved['sqrt_state']['steps'], 1)
        self.until(machine, lambda: machine.Wptr == LOW_WS)
        self.assertEqual(machine.fpu.sqrt_state['steps'], 1)
        self.assertIsNot(machine.fpu.sqrt_state, saved['sqrt_state'])
        machine.run(20)
        self.assertEqual(machine.fpu.fa, int_to_fp(9, 32)[0])
        self.assertIsNone(machine.fpu.sqrt_state)
        self.assertTrue(machine.fp_error)

    def test_remainder_continuation_and_first_restart_policy(self):
        low = f'fpremfirst\nldc {HIGH_WS}\nrunp\nfpremstep\nspin:\nj spin\n'
        high = 'fpldzerosn\nfpldzerosn\nfpremfirst\nstopp\n'
        machine = self.machine(low, high)
        machine.fpu.fa = int_to_fp(3, 64)[0]
        machine.fpu.fb = int_to_fp(1 << 70, 64)[0]
        self.until(machine, lambda: machine.Wptr == HIGH_WS)
        saved = machine.fpu.auxiliary['remainder_state']
        self.assertIsNotNone(saved)
        self.until(machine, lambda: machine.Wptr == LOW_WS)
        # The restoring service may execute fpremstep in the same iteration.
        machine.run(10)
        self.assertEqual(machine.fpu.fa, int_to_fp(1, 64)[0])
        self.assertIsNone(machine.fpu.remainder_state)

    def test_ordinary_low_switch_keeps_live_fp_error(self):
        machine = self.machine(low=f'ldc {HIGH_WS | 1}\nrunp\nstopp\n',
                               high='spin:\nj spin\n')
        before = machine.fpu.capture_context()
        self.until(machine, lambda: machine.Wptr == HIGH_WS)
        # No auxiliary save on same-priority process switches; register state
        # is unspecified, with retention as the model's deterministic choice.
        self.assertEqual(machine.fpu.capture_context(), before)
        self.assertIsNone(machine.fpu.auxiliary)
        self.assertTrue(machine.fp_error)

    def test_timer_preemption_restores_clobbered_low_state(self):
        source = (Path(__file__).parent/'timer/timer_tin_preempt.asm').read_text()
        source = source.replace('        ldc 99',
                                '        fpldzerosn\n        ldc 156\n        fpentry\n        ldc 99')
        machine = self.machine()
        machine.Iptr = 0x80000070
        machine.Wptr = LOW_WS
        machine.WdescReg = LOW_WS | 1
        load(machine, 0x80000070, source)
        before = machine.fpu.capture_context()
        machine.run(90)
        self.assertEqual(machine.Priority, 1)
        self.assertEqual(machine.fpu.capture_context(), before)
        self.assertIsNone(machine.fpu.auxiliary)
        self.assertEqual(machine.rword(LOW_WS-16), 99)

    def test_reset_start_drop_auxiliary_ownership_keep_live_bank(self):
        for reset_kind in ('reset', 'start'):
            machine = self.machine()
            self.until(machine, lambda: machine.Wptr == HIGH_WS)
            before = machine.fpu.capture_context()
            if reset_kind == 'reset':
                machine.reset()
            else:
                load(machine, HIGH, 'start\n')
                machine.Iptr = HIGH
                machine.step()
            self.assertIsNone(machine.fpu.auxiliary)
            self.assertEqual(machine.fpu.capture_context(), before)

    def test_high_activation_from_idle_has_no_low_auxiliary_owner(self):
        # T805 datasheet section 3: ordinary rescheduling does not preserve
        # the FP stack. A blocked low process is not a preempted owner.
        machine = self.machine(low='stopp\n', high='fpldzerodb\nstopp\n')
        self.until(machine, lambda: machine.Wptr == NOT_PROCESS_P)
        machine._run(HIGH_WS)
        self.assertIsNone(machine.fpu.auxiliary)
        self.until(machine, lambda: machine.Wptr == NOT_PROCESS_P)
        self.assertIsNone(machine.fpu.auxiliary)
        self.assertEqual(machine.fpu.fa, FpValue(0, 64))

    def test_disabled_fpu_gate_has_no_scheduler_save_effect(self):
        machine = self.machine(high='stopp\n', enabled=False)
        before = machine.fpu.capture_context()
        machine.run(20)
        self.assertEqual(machine.fpu.capture_context(), before)
        self.assertIsNone(machine.fpu.auxiliary)


if __name__ == '__main__':
    unittest.main()
