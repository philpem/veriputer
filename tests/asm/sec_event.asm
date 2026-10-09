; sec_event -- hardware event channel input (t425.pdf section 6).
; The process executes `in` on the event channel word 0x80000020 (hc 8): it
; parks (EventWaiting raised, word := Wdesc, Iptr.s saved) with no engine
; hand-off. EventReq tied high wakes it (RunRequest on hc 8: word cleared to
; NotProcess.p, event word write) and the process continues. This is a pure
; synchronisation: no data is transferred.
; entry=0x80000070
; eventreq=1
; steps=40

        ajw -4
        ldc 0            ; A = dest (unused: no data on the event channel)
        ldc 0x80000020   ; A = event word, B = dest
        ldc 0            ; A = count 0, B = event word, C = dest
        in               ; park on the event channel; EventReq wakes it
        ldc 0x12345678   ; continuation proof
        stl 0
        stopp
