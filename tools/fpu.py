"""Raw tagged T805 FPU state; numerical operations are deliberately absent.

Values carry IEEE binary32/binary64 encodings, never host floating-point
numbers. ACWG 9.2 says reset does not initialise the FPU. Constructor zeros,
nearest rounding and clear error are deterministic model conventions only.
"""
from dataclasses import dataclass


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
    layout. In particular, it preserves payloads without FP arithmetic.
    """

    bits: int
    precision: int

    def __post_init__(self):
        if self.precision not in (32, 64):
            raise ValueError('FP precision must be 32 or 64')
        if not 0 <= self.bits < (1 << self.precision):
            raise ValueError('FP encoding does not fit its precision')

    def snapshot(self):
        return {'bits': self.bits, 'precision': self.precision}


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

    def push(self, value):
        self.fc, self.fb, self.fa = self.fb, self.fa, value

    def pop(self):
        self.fa, self.fb = self.fb, self.fc

    def snapshot(self):
        """JSON-ready state, independent of the CPU instruction trace."""
        return {'stack': [value.snapshot() for value in
                          (self.fa, self.fb, self.fc)],
                'rounding': self.rounding, 'error': self.error}
