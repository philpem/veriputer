; prefixes.asm - deep pfix/nfix chains: wide and negative constants.
; Includes the ldc -0x80000000 edge (nfix 7 + pfix 0 x6) and an adc that
; trips the signed-overflow flag (flag not visible in the trace; both sides
; must still agree).
; steps=60
        ajw -8         ; slots 0..7
        ldc 0x1234ABCD
        stl 0
        ldc -257
        stl 1
        ldc 0x7FFFFFFF
        stl 2
        ldc -0x80000000
        stl 3
        ldc -40
        stl 4
        ldl 0
        adc 1          ; 0x1234ABCE, no overflow
        stl 5
        ldc -1
        adc -0x7FFFFFFF ; exactly -0x80000000, no overflow
        stl 6
        ldc 1
        adc 0x7FFFFFFF  ; signed overflow: error flag set, execution continues
        stl 7
end:    j end
