; sec_t800_alu.asm - ACWG "additional instructions on IMS T800" (D.5.1/F.4),
; non-memory ALU group: dup, wsubdb, bitcnt, bitrevword, bitrevnbits, and the
; CRC group (crcword, crcbyte). The 2D block move is covered separately.
; Semantics: ACWG 8.2/F.4; register-output conventions pinned by the emulator
; from github:pahihu/t4.
; Requires INCLUDE_T800_OPS=1 (the harness ; t800=1 directive).
; steps=200
        ajw -48
        ; dup: A=7,B=5 -> A=7,B=7,C=5
        ldc 5
        ldc 7
        dup
        stl 0
        ; wsubdb: A=2,B=3 -> A=2+8*3=26, B:=C
        ldc 0x1111
        ldc 3
        ldc 2
        wsubdb
        stl 1
        ; bitcnt: A=0xF0F0 (8 set), B=100 -> A=108, B:=old C
        ldc 0x2222
        ldc 100
        ldc 0xF0F0
        bitcnt
        stl 2
        ; bitrevword: A=0x12345678 -> A=0x1E6A2C48 (B/C unchanged)
        ldc 0x12345678
        bitrevword
        stl 3
        ; bitrevnbits: A=11, B=0x12345678 -> A=reverse32(B)>>(32-11), B:=C
        ldc 0x3333
        ldc 0x12345678
        ldc 11
        bitrevnbits
        stl 4
        ; crcword: A=0x12345678, B=0, C=0x04C11DB7 -> A=CRC, B:=C, C=A
        ldc 0x04C11DB7
        ldc 0
        ldc 0x12345678
        crcword
        stl 5
        ; crcbyte: A=0xAB000000 (top byte), B=0, C=0x04C11DB7 -> A=CRC, B:=C
        ldc 0x04C11DB7
        ldc 0
        ldc 0xAB000000
        crcbyte
        stl 6
end:    j end
