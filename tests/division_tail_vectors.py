"""Original literal silicon-tail examples: op,A,B,C -> new A,B,C,Error."""
VECTORS = (
    ('div', 3, 7, 77, 2, 77, 0xfffffffe, False),
    ('div', 3, 10, 77, 3, 77, 1, False),
    ('div', 3, -7, 77, 0xfffffffe, 77, 0xfffffffe, False),
    ('div', -3, 7, 77, 0xfffffffe, 77, 0xfffffffe, False),
    ('div', 7, 3, 77, 0, 77, 0xfffffffc, False),
    ('div', 1, -0x80000000, 77, 0x80000000, 77, 0xffffffff, False),
    ('div', -0x80000000, -0x80000000, 77, 1, 77, 0, False),
    ('div', -1, -0x80000000, 77, 0xffffffff, 77, 77, True),
    ('div', 0, -7, 77, 0, 77, 77, True),
    ('rem', 3, -7, 77, 0xffffffff, 77, 1, False),
    ('rem', -3, 7, 77, 1, 77, 1, False),
    ('rem', -1, -0x80000000, 77, 0, 77, 0, False),
    ('rem', 0, -7, 77, 0xfffffff9, 77, 77, True),
    ('ldiv', 3, 0, 1, 0x55555555, 1, 1, False),
    ('ldiv', 3, 0xffffffff, 2, 0xffffffff, 2, 2, False),
    ('ldiv', 2, 0x12345678, 2, 0x12345678, 2, 2, True),
    ('ldiv', 0, 0x12345678, 0, 0x12345678, 0, 0, True),
)


def source(op, a, b, c, sticky=False):
    return (('seterr\n' if sticky else '') +
            f'ldc {c}\nldc {b}\nldc {a}\n{op}\ntesterr\nstopp\n')
