; timer_tin_wait - tin with a future deadline queues the process and
; deschedules; the idle loop ticks the clock and fires at the boundary
; (deadline+1), then the process resumes after the tin.
; Boot priority is LOW, so the deadline lives in the lo-pri clock domain:
; it advances 1 tick per 64 quanta (1:64, Phase 3d). Deadline 10 ->
; TNext 11 -> fires when the lo clock reaches 11, i.e. after 11*64 = 704
; quanta (tin commits at tick 3; ~701 idle iterations follow).
; Tick budget: ajw=1, ldc=2, tin=3, idle 4..704 (fires at 704),
; resume: lo still 11 -> ldtimer reads 11.
; Expected: slot0 = 99, slot1 = 11, TPtr[1] empty again, halted.
; steps=760
        ajw -4
        ldc 10
        tin            ; deadline 10 (lo domain): ready when lo clock exceeds it
        ldc 99
        stl 0
        ldtimer
        stl 1
        stopp
