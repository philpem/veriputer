; sec_t425_extra.asm - Phase 6: T425 32-bit-only completions and the
; timer-interrupt enable/disable flags.
;   dup (0x5A), pop (0x79), wsubdb (0x81), testpranal (0x2A),
;   saveh (0x3E), savel (0x3D),
;   timerdisableh/l (0x7A/0x7B), timerenableh/l (0x7C/0x7D).
; All verified against t425.pdf tables 11.10/11.13/11.14 and t414b.occ.
; steps=80
        ajw -32
        ; dup: A=7,B=5 -> A=7,B=7,C=5 ; slot0 = 7
        ldc 5
        ldc 7
        dup
        stl 0
        ; pop: A=9,B=8,C=7 -> A=8,B=7,C=9 ; slot1 = 8
        ldc 7
        ldc 8
        ldc 9
        pop
        stl 1
        ; wsubdb: A=2,B=3 -> A=2+8*3=26, B := C ; slot2 = 26
        ldc 3
        ldc 2
        wsubdb
        stl 2
        ; testpranal: no Analyse input -> push FALSE ; slot3 = 0
        testpranal
        stl 3
        ; saveh: mem[slot6] := FPtr0, mem[slot7] := BPtr0 ; A:=B, B:=C
        ldlp 6
        saveh
        ; savel: mem[slot4] := FPtr1, mem[slot5] := BPtr1
        ldlp 4
        savel
        ; timer-interrupt flags: no stack effect
        ldc 0x11223344
        timerdisableh
        timerdisablel
        timerenableh
        timerenablel
        stl 4              ; slot4 = 0x11223344 (overwrites saved FPtr1)
end:    j end
