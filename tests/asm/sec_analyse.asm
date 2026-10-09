; sec_analyse.asm - Phase 7: the Analyse pin (t425.pdf 3.8).
; ; analyse=1 holds Analyse high: the processor halts at the next descheduling
; point (the `j end` self-loop here), and testpranal reports analysed (TRUE).
; The instructions after the j must never execute.
; steps=40
        ajw -16
        ldc 1
        testpranal         ; A := analysed ? 1 : 0  -> 1
        stl 0              ; visible write: slot0 = 1
end:    j end              ; descheduling point -> halt here
        stl 1              ; must not run
        ldc 0x2222         ; must not run
