"""Literal boundary and sticky vectors: W0,C,B,A -> new A,B,C."""
VECTORS = (
    (0, 0, 0x80000000, 0, 0, 0x40000000, 0),
    (0, 0, 1, 1, 0x80000001, 0, 0),
    (0, 23, 0x80000000, 0, 0, 0x80, 0),
    (0, 23, 0, 1, 1, 0, 0),
    (0, 24, 0xffffffff, 0xffffffff, 0, 0, 0),
    (1, 0, 0x87654321, 0x12345678, 0x12345678, 0x87654321, 1),
    (254, 0, 7, 9, 9, 7, 254),
    (255, 0, 7, 9, 9, 7, 255),
    (256, 0, 7, 9, 9, 7, 255),
    (-5, -6, 7, 9, 9, 7, 1),
    (-5, -5, 0, 1, 1, 0, 0),
    (0x7fffffff, -0x80000000, 7, 9, 9, 7, 255),
    (-0x80000000, 0x7fffffff, 7, 9, 0, 0, 0),
)


def source(w0, exponent, high, low, sticky=False):
    return ('ajw -8\nldc '+str(w0)+'\nstl 0\n' +
            ('seterr\n' if sticky else '') +
            f'ldc {exponent}\nldc {high}\nldc {low}\npostnormsn\n'
            'ldl 0\ntesterr\nstopp\n')
