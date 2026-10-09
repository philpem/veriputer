; sec_t425_extra.asm - Phase 6: T425 32-bit-only completions and the
; timer-interrupt enable/disable flags (no INCLUDE_T800_OPS required).
;   pop (0x79), testpranal (0x2A), saveh (0x3E), savel (0x3D),
;   timerdisableh/l (0x7A/0x7B), timerenableh/l (0x7C/0x7D).
; All verified against t425.pdf tables 11.10/11.13/11.14 and t414b.occ.
; dup/wsubdb now live in sec_t800_alu.asm (ACWG T800 group, t800=1).
; steps=80
        ajw -32
        ; pop: A=9,B=8,C=7 -> A=8,B=7,C=9 ; slot1 = 8
        ldc 7
        ldc 8
        ldc 9
        pop
        stl 1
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
