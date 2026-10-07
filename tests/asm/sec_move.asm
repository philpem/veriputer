; sec_move.asm - 2b tranche 2: move (block copy), lb, sb, norm.
; move takes A=length, B=destination, C=source and leaves A/B/C unchanged.
; Slot values verified against the golden trace:
;   slot3=0xF7 (sb byte)   slot4=0 (norm low)  slot5=0xA0000000 (norm high)
;   slot6=0x04030201 slot7=0x08070605 (source block, untouched)
;   slot8=0x04030201 slot9=0x08070605 (move destination)
;   slot10=1 (lb: byte 0 of slot6)  slot11=8 (sb: A := C)
; steps=250
        ajw -12
        ; build the source block in slots 6..7 (8 bytes)
        ldc 0x04030201
        stl 6
        ldc 0x08070605
        stl 7
        ; move 8 bytes: A=len(8), B=dest(&slot8), C=src(&slot6)
        ldlp 6              ; A = &slot6
        ldlp 8              ; A = &slot8, B = &slot6
        ldc 8               ; A = 8, B = &slot8, C = &slot6
        move
        ; lb: A := zero-extended byte at [A]
        ldlp 6              ; A = &slot6
        lb                  ; A = 0x01 (byte 0, little-endian)
        stl 10              ; slot10 = 1
        ; sb: mem8[A] := B; A := C
        ldc 0xF7            ; A = 0xF7 (the byte)
        ldlp 3              ; A = &slot3, B = 0xF7
        sb                  ; slot3 byte 0 = 0xF7
        stl 11              ; A = C = 0 -> slot11
        ; norm: shift (B:A) left until the MSB is set; C := shift count
        ldc 0               ; A = 0
        ldc 5               ; A = 5, B = 0
        norm                ; 64-bit 5 << 61 = 0xA0000000_00000000
        stl 4               ; A = 0xA0000000 -> slot4
        stl 5               ; A = B = 0 -> slot5
end:    j end
