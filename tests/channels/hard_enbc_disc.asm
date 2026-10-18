; hard_enbc_disc -- hard-channel ALT guard enable/disable against an armed
; link engine. enbc on Link1In with no byte buffered: StatusEnquiry answers
; ReadyFALSE, so the guard arms (Enable) and the word is claimed. disc then
; clears the word, enquires again (still ReadyFALSE) and leaves A := 0.
; Channel word 0x80000014 (Link1In).
; entry=0x80000070
; network=pair (the booted remote CPU remains quiet)
; steps=60

        ajw -4
        ldc 0x80000000
        ldc 0x80000014
        stnl 0           ; Link1In word := NotProcess.p
        alt              ; State.s := Enabling.p
        ldc 0x80000014   ; A = Link1In
        ldc 1            ; A = 1, B = Link1In
        enbc             ; StatusEnquiry -> ReadyFALSE -> Enable + claim word
        ldc 0x80000014   ; A = chan
        ldc 1            ; A = 1, B = chan
        ldc 0            ; A = 0, B = 1, C = chan
        disc             ; clear word, StatusEnquiry -> ReadyFALSE, A := 0
        stl 0            ; park A in Wptr[0] for the trace
        stopp