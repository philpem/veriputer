; hard_loopback -- single-core hard-channel loopback. main `out` parks on
; Link0Out (hc 0); a child `in` parks on Link0In (hc 4). The link engine
; transfers 8 bytes over its own out->in lane (tb/--loopback wiring), then
; RunRequest wakes both processes in hard-channel scan order. The child
; reads the received words back into its workspace so the transferred data
; is visible in the commit trace (engine DMA itself is transport-internal).
; Channel words 0x80000000 (Link0Out) / 0x80000010 (Link0In),
; buf_b @0x80000F20, buf_a @0x80000F10, child workspace 0x80000E00.
; entry=0x80000070
; loopback=1
; steps=200

        ajw -4
        ldc 0x80000000
        ldc 0x80000000
        stnl 0           ; Link0Out word := NotProcess.p
        ldc 0x80000000
        ldc 0x80000010
        stnl 0           ; Link0In word := NotProcess.p
        ldc 0x11223344
        ldc 0x80000F20
        stnl 0           ; buf_b[0] := source word 0
        ldc 0x55667788
        ldc 0x80000F24
        stnl 0           ; buf_b[1] := source word 1
        ldc peer - sp_next ; B = code offset
        ldc 0x80000E00   ; A = child workspace
        startp
sp_next:
        ldc 0x80000F20   ; C = buf_b
        ldc 0x80000000   ; B = Link0Out
        ldc 8            ; A = count
        out              ; hard park: PerformIO{pri, ptr=C, cnt=A}
        stopp
peer:
        ldc 0x80000F10   ; C = buf_a
        ldc 0x80000010   ; B = Link0In
        ldc 8
        in               ; hard park: PerformIO{pri, ptr=C, cnt=A}
        ldc 0x80000F10   ; read back the received words (traced writes)
        ldnl 0
        stl 0
        ldc 0x80000F14
        ldnl 0
        stl 4
        stopp