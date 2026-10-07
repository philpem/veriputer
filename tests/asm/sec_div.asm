; sec_div.asm - 2b tranche 2: div/rem (signed) and ldiv (unsigned 64/32).
; Slot values verified against the golden trace (A is the DIVISOR for
; div/rem, so the error cases leave the divisor in A):
;   slot0=7  slot1=-7  slot2=-7  slot3=-1  slot4=1  slot5=0
;   slot6=0 (div by 0: A unchanged)   slot7=0 (testerr)
;   slot8=-1 (MinInt/-1: A unchanged) slot9=0 (testerr)
;   slot10=0x12344444 (ldiv quotient) slot11=0x5678 (ldiv remainder)
;   slot12=4 (ldiv error: A unchanged) slot13=0 (testerr)
; steps=300
        ajw -16
        ; div: 50 / 7 = 7
        ldc 50
        ldc 7
        div
        stl 0
        ; div: -50 / 7 = -7 (truncation toward zero)
        ldc -50
        ldc 7
        div
        stl 1
        ; div: 50 / -7 = -7
        ldc 50
        ldc -7
        div
        stl 2
        ; rem: -50 rem 7 = -1 (sign of dividend)
        ldc -50
        ldc 7
        rem
        stl 3
        ; rem: 50 rem -7 = 1
        ldc 50
        ldc -7
        rem
        stl 4
        ; rem: 50 rem 10 = 0
        ldc 50
        ldc 10
        rem
        stl 5
        ; div by zero: error flag, A unchanged, B := C
        ldc 1234
        ldc 0
        div
        stl 6               ; 1234
        testerr
        stl 7               ; 0
        ; MinInt / -1: error flag, A unchanged
        ldc -0x80000000
        ldc -1
        div
        stl 8               ; -0x80000000
        testerr
        stl 9               ; 0
        ; ldiv: (C:B) / A unsigned
        ldc 0x1234          ; C (high)
        ldc 0x56789ABC      ; B (low)
        ldc 0x10001         ; A (divisor)
        ldiv
        stl 10              ; quotient
        stl 11              ; remainder
        ; ldiv error: C >= A (quotient would not fit)
        ldc 5               ; C
        ldc 0               ; B
        ldc 4               ; A
        ldiv                ; 5 >= 4: error; A/B unchanged
        stl 12              ; 4
        testerr
        stl 13              ; 0
end:    j end
