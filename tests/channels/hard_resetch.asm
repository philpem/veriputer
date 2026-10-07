; hard_resetch -- reset a hard link channel word: A returns the old contents,
; the word becomes NotProcess.p, and a ResetRequest quiesces the engine's
; channel (invisible in the trace). Channel word 0x80000010 (Link0In).
; entry=0x80000070
; loopback=1
; steps=40

        ajw -4
        ldc 0x12345678
        ldc 0x80000010
        stnl 0           ; Link0In word := 0x12345678
        ldc 0x80000010   ; A = Link0In
        resetch          ; A := old word, word := NotProcess.p, ResetRequest
        stl 0            ; park A in Wptr[0] for the trace
        stopp