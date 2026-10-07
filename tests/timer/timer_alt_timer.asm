; timer_alt_timer - the D7205 codegen for ALT with a timer guard:
; talt, enbt (first guard: TLink TimeNotSet -> TimeSet, Time.s := deadline),
; taltwt inserts the process at deadline+1 and deschedules; the idle loop
; fires it; the disable pass (dist) sees the fired guard and selects it.
; Tick budget: taltwt at 6 (TNext 21), idle 7..21, resume at 22.
; Expected: slot0 = 42, TPtr[1] empty, TLink (Wptr-16) = TimeSet.p, halted.
; steps=60
        ajw -4
        talt
        ldc 20
        ldc 1
        enbt
        taltwt
        ldc 20         ; deadline (C operand of dist)
        ldc 1          ; enabled flag (B operand)
        ldc 0          ; guard offset (A operand)
        dist
        altend
body:
        ldc 42
        stl 0
        stopp
