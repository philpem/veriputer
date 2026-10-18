; chan_outword -- main parks on `outword` (chan in B, datum in A; datum parked at
; Wptr[0] via a real write, A becomes 4, C becomes Wptr); peer `in` of 4 bytes copies
; main's Wptr[0] -> buf_a, Run(main).  Chan word @0x80000B00,
; buf_a @0x80000B10, child workspace 0x80000E00.
; entry=0x80000070
; steps=60

        ajw -4
        ldc 0x80000000
        ldc 0x80000B00
        stnl 0           ; chan word := NotProcess.p
        ldc peer - sp_next ; B = code offset
        ldc 0x80000E00   ; A = child workspace
        startp
sp_next:
        ldc 0x80000B00   ; B = chan
        ldc 0x5A5A       ; A = datum
        outword          ; Wptr[0] := datum; A := 4, C := Wptr; parks
        stopp
peer:
        ldc 0x80000B10   ; A = buf_a
        ldc 0x80000B00   ; A = chan, B = buf_a
        ldc 4
        in               ; completes: copies main Wptr[0] -> buf_a, Run(main)
        stopp
