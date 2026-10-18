; sched_ldpri - boot runs at low priority (Wdesc = Wptr|1), so ldpri
; pushes 1.
; Expected: slot0 (0x80000FF0 after ajw -4) = 1.
; steps=30
        ajw -4
        ldpri
        stl 0
        ; Terminate explicitly: memory beyond this payload retains bootstrap
        ; bytes, so falling through must not depend on zero-filled RAM.
        stopp
