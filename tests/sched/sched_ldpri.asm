; sched_ldpri - boot runs at low priority (Wdesc = Wptr|1), so ldpri
; pushes 1.
; Expected: slot0 (0x80000FFC) = 1.
; steps=30
        ajw -4
        ldpri
        stl 0
