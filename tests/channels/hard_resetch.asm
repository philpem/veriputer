; hard_resetch -- reset a hard link channel word: A returns the old contents,
; the word becomes NotProcess.p, and a ResetRequest quiesces the engine's
; channel (invisible in the trace). Channel word 0x80000014 (Link1In).
; entry=0x80000070
; network=pair (the booted remote CPU remains quiet)
; steps=40

        ajw -4
        ldc 0x12345678
        ldc 0x80000014
        stnl 0           ; Link1In word := 0x12345678
        ldc 0x80000014   ; A = Link1In
        resetch          ; A := old word, word := NotProcess.p, ResetRequest
        stl 0            ; park A in Wptr[0] for the trace
        stopp