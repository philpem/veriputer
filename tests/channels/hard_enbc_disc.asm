; hard_enbc_disc -- hard-channel ALT guard enable/disable against an armed
; link engine. enbc on Link0In with no byte buffered: StatusEnquiry answers
; ReadyFALSE, so the guard arms (Enable) and the word is claimed. disc then
; clears the word, enquires again (still ReadyFALSE) and leaves A := 0.
; Channel word 0x80000010 (Link0In).
; entry=0x80000070
; loopback=1
; steps=60

        ajw -4
        ldc 0x80000000
        ldc 0x80000010
        stnl 0           ; Link0In word := NotProcess.p
        alt              ; State.s := Enabling.p
        ldc 0x80000010   ; A = Link0In
        ldc 1            ; A = 1, B = Link0In
        enbc             ; StatusEnquiry -> ReadyFALSE -> Enable + claim word
        ldc 0x80000010   ; A = chan
        ldc 1            ; A = 1, B = chan
        ldc 0            ; A = 0, B = 1, C = chan
        disc             ; clear word, StatusEnquiry -> ReadyFALSE, A := 0
        stl 0            ; park A in Wptr[0] for the trace
        stopp