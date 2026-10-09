; sec_errorin.asm - Phase 7: ErrorIn is ORed into the Error pin only and never
; changes processor state (t425.pdf 3.9).  With errorin=1 the Error pin reads
; high, yet testerr still reports "no internal error" and clears nothing.
; errorin=1
; steps=40
        ajw -16
        testerr            ; A := (internal Error ? 0 : 1) -> 1 (no error)
        stl 0              ; slot0 = 1
        testhalterr        ; A := HaltOnError ? 1 : 0 -> 0
        stl 1              ; slot1 = 0
end:    j end
