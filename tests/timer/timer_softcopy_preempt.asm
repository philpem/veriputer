; A high-priority timer interrupts the second arrival of a soft rendezvous.
; t414b.occ Move (1019 onward) and FinalStep (847-860) require the peer to
; remain blocked until all bytes are copied. Compare RTL and model traces,
; including the saved cursor and the single interrupted out instruction.
; steps=200

        ajw -16
        ldc 0x80000000
        ldc 0x80000f00
        stnl 0
        ldc 0x11223344
        ldc 0x80000500
        stnl 0
        ldc high + 0x80000070
        ldc 0x80000cfc
        stnl 0
        ldc 0x80000d00
        runp
        ldc peer - next
        ldc 0x80000b00
        startp
next:
        ldc 0x80000600
        ldc 0x80000f00
        ldc 128
        in
        ldc 123
        stl 1
        stopp
high:
        ldtimer
        adc 64
        tin
        ldc 77
        stl 0
        stopp
peer:
        ldc 0x80000500
        ldc 0x80000f00
        ldc 128
        out
        ldc 88
        stl 0
        stopp
