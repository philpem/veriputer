; sec_alu.asm - 2b tranche 1: stack/logic secondary ops with hand-tracked results.
; Final memory: slot0=1476 slot1=18 slot2=700 slot3=0 slot4=0xF00 slot5=0xFFF
;               slot6=0xFFFFFFFC slot7=0xFFFFFFAA slot8=0xF00
; steps=120
        ajw -12
        ldc 30
        ldc 12
        add             ; A = 42
        stl 0
        ldc 30
        ldc 12
        sub             ; A = 18
        stl 1
        ldc 100
        ldc 7
        mul             ; A = 700
        stl 2
        ldc 5
        ldc 9
        gt              ; A = (5 > 9) = 0
        stl 3
        ldc 0xF0F0
        ldc 0x0FF0
        and             ; A = 0x00F0
        stl 4
        ldc 0xF0F0
        ldc 0x0FF0
        or              ; A = 0xFFF0
        stl 5
        ldc 0xAAAA
        ldc 0x0F0F
        xor             ; A = 0xA5A5
        stl 6
        ldc 0x55
        not             ; A = 0xFFFFFFAA
        stl 7
        ldl 0           ; A = 42
        ldc 58
        sum             ; A = 42 + 58 = 100
        stl 0
        ldl 0           ; A = 100
        ldl 1           ; A = 18, B = 100
        diff            ; A = 100 - 18 = 82
        stl 0
        ldl 0           ; A = 82
        ldl 1           ; A = 18, B = 82
        prod            ; A = 82 * 18 = 1476
        stl 0
        ldl 4           ; A = 0xF0
        ldc 4
        shl             ; A = 0xF0 << 4 = 0xF00
        stl 8
        ldl 5           ; A = 0xFFF0
        ldc 4
        shr             ; A = 0xFFF0 >> 4 (arithmetic) = 0xFFF
        stl 1
        ldl 7           ; A = 0xFFFFFFAA
        stl 9           ; keep a copy: slot9
        ldl 9           ; A = 0xFFFFFFAA
        ldc 4
        shr             ; arithmetic shift of negative: 0xFFFFFFFA
        stl 10
end:    j end
