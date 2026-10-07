; timer_alt_skip - the D7205 codegen for ALT SKIP: alt, enbs (guard ready),
; altwt sees State.s = Ready.p so it does NOT wait, then the disable pass
; selects the skip guard (offset 0) and altend jumps into the body.
; Expected: slot0 = 42, halted.
; steps=60
        ajw -4
        alt
        ldc 1
        enbs
        altwt
        ldc 1          ; enabled flag (B operand of diss)
        ldc 0          ; guard offset (A operand of diss)
        diss
        altend
body:
        ldc 42
        stl 0
        stopp
