; sec_haltonerror.asm - Phase 7: HaltOnError (t425.pdf 3.9).
; sethalterr arms the flag; the add overflow sets Error 0->1, which halts all
; processes.  The instructions after the add must never execute.
; steps=40
        ajw -16
        sethalterr
        ldc 0x7FFFFFFF
        ldc 1
        add                ; overflow -> Error rises while HaltOnError set
        stl 0              ; must not run
        ldc 0x1234         ; must not run
        stl 1              ; must not run
end:    j end
