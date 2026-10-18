; chan_outbyte -- main parks on `outbyte` (chan in B, byte datum in A; datum parked
; at Wptr[0], A becomes 1, C becomes Wptr); peer `in` of 1 byte copies the low byte
; of main's Wptr[0] -> buf_a, Run(main).  Chan word @0x80000B00,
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
        ldc 0x77         ; A = datum
        outbyte          ; Wptr[0] := datum; A := 1, C := Wptr; parks
        stopp
peer:
        ldc 0x80000B10   ; A = buf_a
        ldc 0x80000B00   ; A = chan, B = buf_a
        ldc 1
        in               ; completes: copies low byte of Wptr[0] -> buf_a
        stopp
