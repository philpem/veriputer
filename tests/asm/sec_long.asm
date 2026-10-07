; sec_long.asm - 2b tranche 1: 64-bit (long) arithmetic and conversions.
; Entry Wptr = 0x80001000; ajw -12 puts slots 0-11 at 0x80000FD0..0x80000FFC.
; Final memory (verified against golden):
;   slot0  = 0x11131112  lmul low      slot1  = 0x00000001  lmul high
;   slot2  = 0x00000000  ladd result   slot3  = 0x00000001  testerr (no error)
;   slot4  = 0x00000003  lsum low      slot5  = 0x00000008  lsum high
;   slot6  = 0x00000000  ldiff high    slot7  = 0x00000000  lshl low
;   slot8  = 0x00000000  lshr high     slot9  = 0x00000003  lshr low
;   slot10 = 0x7fffffff  xdble B       slot11 = 0x7FFFFFFF  xdble A
; steps=160
        ajw -12
        ; lmul: A := B*A + C, 64-bit result (B=high, A=low)
        ldc 0x11111111      ; C: addend
        ldc 0x10001         ; B
        ldc 0x10001         ; A
        lmul                ; 0x10001 * 0x10001 + 0x11111111
        stl 0               ; low  = 0x11131112
        stl 1               ; high = 1
        ; ladd: A := B + A + C[0], 32-bit signed sum with overflow flag
        ldc 1               ; A = 1
        ldc -1              ; A = -1, B = 1
        ldc 0               ; A = 0, B = -1, C = 1 (carry-in bit set)
        ladd                ; A = -1 + 0 + 1 = 0, no overflow
        stl 2               ; slot2 = 0
        testerr             ; no error -> A = 1
        stl 3               ; slot3 = 1
        ; lsum: unsigned 33-bit sum B + A + C[0]; carry-out -> B
        ldc -1              ; A = -1 (0xFFFFFFFF)
        ldc 2               ; A = 2, B = 0xFFFFFFFF
        ldc 0               ; A = 0, B = 2, C = -1 (C[0] = 1)
        lsum                ; 2 + 0 + 1 = 3, no carry
        stl 4               ; A = 3 -> slot4
        stl 5               ; A = 0 (post-pop) -> slot5
        ; ldiff: unsigned 33-bit diff B - A - C[0]; borrow -> B
        ldc 5               ; A = 5
        ldc 10              ; A = 10, B = 5
        ldc 1               ; A = 0, B = 10, C = 5 (borrow-in bit set)
        ldiff               ; 10 - 0 - 1 = 9, no borrow
        stl 5               ; A = 9 -> slot5
        stl 6               ; B = 0 -> slot6
        ; lshl: (C:B) << A -> A = low, B = high
        ldc 3               ; C (high)
        ldc 0x80000000      ; B (low)
        ldc 1               ; A (shift count)
        lshl                ; 0x3_80000000 << 1 = 0x7_00000000
        stl 7               ; low = 0 -> slot7
        stl 8               ; high = 7... (next lshr section overwrites slot8)
        ; lshr: (C:B) >> A -> A = low, B = high
        ldc 1               ; C
        ldc 0x80000000      ; B
        ldc 31              ; A
        lshr                ; 0x1_80000000 >> 31 = 0x3
        stl 9               ; low = 3 -> slot9
        stl 8               ; high = 0 -> slot8
        ; xdble: sign-extend A into B (old B saved to C)
        ldc 0x1234          ; B
        ldc 0x7FFFFFFF      ; A
        xdble               ; C = 0x1234, B = 0 (A positive)
        stl 10              ; A = 0 (xdble's B) -> slot10
        stl 11              ; A = 0x7FFFFFFF -> slot11
end:    j end
