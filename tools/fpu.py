"""Raw tagged T805 FPU architectural state and iterative-operation context.

Values carry IEEE binary32/binary64 encodings, never host floating-point
numbers. ACWG 9.2 says reset does not initialise the FPU. Constructor zeros,
nearest rounding and clear error are deterministic model conventions only.
"""
from dataclasses import dataclass
from copy import deepcopy


ROUND_NEAREST = 'nearest'
ROUND_ZERO = 'zero'
ROUND_POSITIVE = 'positive'
ROUND_NEGATIVE = 'negative'
ROUNDING_MODES = frozenset({ROUND_NEAREST, ROUND_ZERO, ROUND_POSITIVE,
                            ROUND_NEGATIVE})


@dataclass(frozen=True)
class FpValue:
    """One raw FP encoding and its precision tag (32 or 64 bits).

    ACWG G.1 defines unpack/pack abstractly. Storing raw binary32 bits
    directly is a model representation, not a claimed silicon register
    layout. It preserves payloads without FP arithmetic. fpunoround may
    additionally retain a full internal significand behind the visible SN
    encoding; snapshot() deliberately keeps the existing observer schema.
    """

    bits: int
    precision: int
    # fpunoround changes the format tag without rounding the internal
    # significand. Keep its 53-bit value separately from visible SN bits.
    extended_bits: int | None = None

    def __post_init__(self):
        if self.precision not in (32, 64):
            raise ValueError('FP precision must be 32 or 64')
        if not 0 <= self.bits < (1 << self.precision):
            raise ValueError('FP encoding does not fit its precision')
        if self.extended_bits is not None:
            if self.precision != 32 or not 0 <= self.extended_bits < (1 << 64):
                raise ValueError('Extended FP significand requires an SN tag and DB encoding')

    def snapshot(self):
        return {'bits': self.bits, 'precision': self.precision}

    @property
    def not_finite(self):
        fraction = 23 if self.precision == 32 else 52
        exponent = 8 if self.precision == 32 else 11
        return (self.bits >> fraction) & ((1 << exponent)-1) == (1 << exponent)-1

    @property
    def is_nan(self):
        fraction = 23 if self.precision == 32 else 52
        return self.not_finite and bool(self.bits & ((1 << fraction)-1))


def compare(left, right, greater=False):
    """ACWG 7.6.1: signed magnitude comparison, including NaN encodings.

    IEEE unordered comparison requires fpordered separately. Infinity/NaN
    operands still set FP_Error at the instruction layer. Signed zeros compare
    equal. Unequal precisions are outside the specified operand domain.
    """
    if left.precision != right.precision:
        raise NotImplementedError('FP comparison precision mismatch')
    sign_bit = 1 << (left.precision-1)
    lm, rm = left.bits & (sign_bit-1), right.bits & (sign_bit-1)
    if not (lm or rm):
        return not greater
    if not greater:
        return left.bits == right.bits
    ls, rs = bool(left.bits & sign_bit), bool(right.bits & sign_bit)
    if ls != rs:
        return not ls
    return lm < rm if ls else lm > rm


class FpuState:
    """Three tagged registers and independent error/rounding controls.

    There is no stack-depth counter: software manages the register stack.
    A pop retains FC as a deterministic choice for an undefined tail. It
    does not model architectural underflow or initialise an empty stack.
    """

    def __init__(self):
        zero = FpValue(0, 32)
        self.fa = self.fb = self.fc = zero
        self.rounding = ROUND_NEAREST
        self.error = False
        # Intermediate numeric register encodings are unspecified by ACWG.
        # Save semantic inputs separately so auxiliary contexts can copy them.
        self.sqrt_state = None
        self.remainder_state = None
        self.auxiliary = None

    def capture_context(self):
        """Copy all live FPU state, including unfinished instruction sequences.

        This semantic context is deliberately independent of the observer
        snapshot. ACWG 7.10.2 and 9.5.2 require a complete auxiliary copy for
        an interrupted low-priority process; mutable partial state must not
        alias the active high-priority process's continuation.
        """
        return deepcopy({'fa': self.fa, 'fb': self.fb, 'fc': self.fc,
                         'rounding': self.rounding, 'error': self.error,
                         'sqrt_state': self.sqrt_state,
                         'remainder_state': self.remainder_state})

    def save_auxiliary(self):
        if self.auxiliary is not None:
            raise RuntimeError('FPU auxiliary bank already owns a low-priority context')
        self.auxiliary = self.capture_context()

    def restore_auxiliary(self):
        if self.auxiliary is None:
            return
        context = deepcopy(self.auxiliary)
        for name, value in context.items():
            setattr(self, name, value)
        self.auxiliary = None

    def invalidate_auxiliary(self):
        """Reset scheduler ownership while retaining the live FPU bank.

        ACWG leaves FPU reset contents unspecified. Quiescent warm resets
        and START retain live state in this model, while invalidating the
        interrupted-process ownership that their CPU scheduler discards.
        """
        self.auxiliary = None

    def push(self, value):
        self.fc, self.fb, self.fa = self.fb, self.fa, value

    def pop(self):
        self.fa, self.fb = self.fb, self.fc

    def snapshot(self):
        """JSON-ready state, independent of the CPU instruction trace."""
        return {'stack': [value.snapshot() for value in
                          (self.fa, self.fb, self.fc)],
                'rounding': self.rounding, 'error': self.error}
