; sec_misc2.asm - Phase 6 coverage: secondary ops that had no corpus coverage.
;   bsub (0x02), wsub (0x0A), bcnt (0x34), wcnt (0x3F),
;   xword (0x3A, both branches), cword (0x56), csngl (0x4C), lsub (0x38).
; Golden is the oracle (trace diff); the header records the intent per section.
; steps=160
        ajw -48
        ; bsub: A=3,B=4,C=5 -> A=3+4=7, B:=C=5
        ldc 5
        ldc 4
        ldc 3
        bsub
        stl 0
        ; wsub: A=2,B=3,C=0x99 -> A=2+4*3=14, B:=C
        ldc 0x99
        ldc 3
        ldc 2
        wsub
        stl 1
        ; bcnt: A=5 -> A=20
        ldc 5
        bcnt
        stl 2
        ; wcnt: A=0xFFFFFFFE(-2),B=0x77,C=0x88 -> A=-1, B=2, C=0x77
        ldc 0x88
        ldc 0x77
        ldc 0xFFFFFFFE
        wcnt
        stl 3
        ; xword: A(sign bit)=8, B=9 -> sign extend 4-bit value -> A=-7, B:=C
        ldc 0x1234
        ldc 9
        ldc 8
        xword
        stl 4
        ; xword: A(sign bit)=8, B=3 -> sign clear -> A=3, B:=C
        ldc 0x1234
        ldc 3
        ldc 8
        xword
        stl 5
        ; cword: A(bound)=10, B=5 ; A:=B, B:=C (error flag per F2 reading)
        ldc 0x5678
        ldc 5
        ldc 10
        cword
        stl 6
        ; csngl: A=7 (>=0), B=0 -> valid, no error; B:=C
        ldc 0xABCD
        ldc 0
        ldc 7
        csngl
        stl 7
        ; lsub: A=1,B=0,C=0 -> A=0-1-0=-1
        ldc 0
        ldc 0
        ldc 1
        lsub
        stl 8
end:    j end
