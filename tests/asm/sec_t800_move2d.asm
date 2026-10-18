; sec_t800_move2d.asm - ACWG 2D block move (D.5.1/F.4), INCLUDE_T800_OPS=1.
; Source at Wptr+0..7, destination at Wptr+8..15 (both inside internal RAM).
; Semantic reference: ACWG 8.1; register outputs kept unchanged (this model's
; convention, matching `move`).
; Requires the T800 integer-extension configuration.
; t800=1
; steps=200
        ajw -32                  ; Wptr = 0x80000F80
        ; --- move2dall: src rows 0x04030201 / 0x08070605, width 3, 2 rows ---
        ldc 0x04030201
        ldlp 0
        stnl 0                   ; mem[Wptr+0] = 01 02 03 04
        ldc 0x08070605
        ldlp 1
        stnl 0                   ; mem[Wptr+4] = 05 06 07 08
        ldc 4                    ; C = source stride
        ldc 4                    ; B = destination stride
        ldc 2                    ; A = length (rows)
        move2dinit
        ldlp 0                   ; C = source address (Wptr+0)
        ldlp 2                   ; B = destination address (Wptr+8)
        ldc 3                    ; A = width
        move2dall                ; dest word0 = 0x00030201, word1 = 0x00070605
        ; --- move2dnonzero: src bytes 00 02 00 04, dest prefilled 0xFF ---
        ldc 0x04000200
        ldlp 0
        stnl 0                   ; mem[Wptr+0] = 00 02 00 04
        ldc 0xFFFFFFFF
        ldlp 2
        stnl 0                   ; mem[Wptr+8] = FF FF FF FF
        ldc 4                    ; C = source stride
        ldc 4                    ; B = destination stride
        ldc 1                    ; A = length
        move2dinit
        ldlp 0                   ; C = source address
        ldlp 2                   ; B = destination address
        ldc 4                    ; A = width
        move2dnonzero            ; dest word = FF 02 FF 04
end:    j end
