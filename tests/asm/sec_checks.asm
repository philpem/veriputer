; sec_checks.asm - 2b tranche 1: range checks, error/halt flags, call+ret.
; The error flag itself is invisible in the trace; testerr makes it visible.
; Final memory: slot0=5 slot1=20 slot2=0 slot3=10 slot4=0 slot5=1 slot6=1
;               slot7=0 slot8=99
; steps=140
        ajw -12
        ldc 10          ; bound
        ldc 5           ; value
        csub0           ; 5 < 10 unsigned: ok; A := 5
        stl 0
        ldc 10
        ldc 20
        csub0           ; 20 >= 10: error flag set; A := 20 regardless
        stl 1
        testerr         ; error was set -> A = 0; flag clears
        stl 2
        ldc 10
        ldc 10
        ccnt1           ; count 10, bound 10: ok (0 < 10 <= 10); A := 10
        stl 3
        seterr
        testerr         ; error set -> A = 0; clears
        stl 4
        testerr         ; now clear -> A = 1
        stl 5
        sethalterr
        testhalterr     ; push 1
        stl 6
        clrhalterr
        testhalterr     ; push 0
        stl 7
        call sub1       ; pushes, runs sub1, returns: slot8 = 99
        ajw 0           ; (placeholder: keeps layout obvious)
end:    j end
sub1:
        ldc 99
        stl 8
        ret
