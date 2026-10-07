; timer_tin_wait - tin with a future deadline queues the process and
; deschedules; the idle loop ticks the clock and fires at the boundary
; (deadline+1), then the process resumes after the tin.
; Tick budget: ajw=1, ldc=2, tin=3, idle 4..11 (fires at 11),
; resume ldc=12, stl=13 -> ldtimer reads 13.
; Expected: slot0 = 99, slot1 = 13, TPtr[1] empty again, halted.
; steps=60
        ajw -4
        ldc 10
        tin            ; deadline 10: ready when clock exceeds it
        ldc 99
        stl 0
        ldtimer
        stl 1
        stopp
