"""Literal ACWG 5.3.6 Q1.31 results, independent of either implementation."""
VECTORS = (
    (0, 0x7fffffff, 0, False),
    (0x7fffffff, 0x7fffffff, 0x7ffffffe, False),
    (0x40000000, 0x40000000, 0x20000000, False),
    (-0x40000000, 0x40000000, 0xe0000000, False),
    (-0x40000000, -0x40000000, 0x20000000, False),
    (0x40000000, 1, 0, False),       # +0.5 -> even 0
    (0x40000000, 3, 2, False),       # +1.5 -> even 2
    (0x40000000, 5, 2, False),       # +2.5 -> even 2
    (-0x40000000, 1, 0, False),      # -0.5 -> even 0
    (-0x40000000, 3, 0xfffffffe, False),
    (-0x40000000, 5, 0xfffffffe, False),
    (1, 0x3fffffff, 0, False),      # below halfway
    (1, 0x40000001, 1, False),      # above halfway
    (-1, 0x3fffffff, 0, False),
    (-1, 0x40000001, 0xffffffff, False),
    (-0x80000000, 0x7fffffff, 0x80000001, False),
    (-0x80000000, -0x80000000, 0x80000000, True),
)

# Arithmetic floor of the unrounded scaled signed product, observed in C.
FLOORS = (0, 0x7ffffffe, 0x20000000, 0xe0000000, 0x20000000,
          0, 1, 2, 0xffffffff, 0xfffffffe, 0xfffffffd,
          0, 0, 0xffffffff, 0xffffffff, 0x80000001, 0x80000000)
