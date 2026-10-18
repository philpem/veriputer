; chan_in_peerfirst -- `tin` parks main so the peer `out` parks first; main's
; `in` then completes via the input second-arrival path (copies the
; parked outputter's Wptr-3 = buf_b -> buf_a, Run(peer)).
; Chan word @0x80000B00, buf_a @0x80000B10, buf_b @0x80000B20,
; child workspace 0x80000E00.
; entry=0x80000070
; steps=200

; Software-owned source data; keep channel/buffers clear of the boot loader.
        ldc 0x11223344
        ldc 0x80000b20
        stnl 0
        ldc 0x55667788
        ldc 0x80000b24
        stnl 0
        ldc 0x99aabbcc
        ldc 0x80000b28
        stnl 0
        ldc 0xddeeff00
        ldc 0x80000b2c
        stnl 0

        ajw -4
        ldc 0x80000000
        ldc 0x80000B00
        stnl 0           ; chan word := NotProcess.p
        ldc peer - sp_next ; B = code offset
        ldc 0x80000E00   ; A = child workspace
        startp
sp_next:
        ldc 2            ; deadline: 2 lo-ticks
        tin              ; park: peer runs and parks on `out` first
        ldc 0x80000B10   ; A = buf_a
        ldc 0x80000B00   ; A = chan, B = buf_a
        ldc 16
        in               ; completes: copies buf_b -> buf_a, Run(peer)
        stopp
peer:
        ldc 0x80000B20   ; A = buf_b
        ldc 0x80000B00   ; A = chan, B = buf_b
        ldc 16
        out              ; parks: chan := Wdesc, Wptr-3 := buf_b
        stopp
