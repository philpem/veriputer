; calls.asm - nested calls: stack pushes, Wptr arithmetic, memory writes.
; (ret is Phase 2b/3, so control never returns; the pushes are the test.)
; steps=80
        call f1        ; Wptr: 0x80001000 -> 0x80000FF0
f1:     ajw -4         ; -> 0x80000FE0
        ldc 11
        stl 0          ; mem[0x80000FE0] = 11
        call f2        ; -> 0x80000FD0
f2:     ajw -4         ; -> 0x80000FC0
        ldc 22
        stl 0          ; mem[0x80000FC0] = 22
        ldl 0
        adc 1          ; 23
        stl 1          ; mem[0x80000FC4] = 23
spin2:
        j spin2
