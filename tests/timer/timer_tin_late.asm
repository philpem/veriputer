; timer_tin_late - tin whose deadline has already passed is a SKIP: all
; registers unchanged, no queue insert.
; Expected: slot0 = -4 (A unchanged), halted, both queues empty.
; steps=60
        ajw -4
        ldc -4
        tin            ; clock (2) > -4: SKIP
        stl 0
        stopp
