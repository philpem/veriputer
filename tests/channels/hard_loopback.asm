; hard_loopback -- hard-channel exchange through a real peer CPU. Main
; `out` parks on Link1Out (hc 1); a child `in` parks on Link1In (hc 5). The engine
; sends 8 bytes to a second CPU, which echoes them over Link1/Link2; then
; RunRequest wakes both processes in hard-channel scan order. The child
; reads the received words back into its workspace so the transferred data
; is visible in the commit trace (engine DMA itself is transport-internal).
; Channel words 0x80000004 (Link1Out) / 0x80000014 (Link1In),
; buf_b @0x80000B20, buf_a @0x80000B10, child workspace 0x80000E00.
; entry=0x80000070
; network=pair (real remote CPU receives and echoes eight bytes)
; steps=200

        ajw -4
        ldc 0x80000000
        ldc 0x80000004
        stnl 0           ; Link1Out word := NotProcess.p
        ldc 0x80000000
        ldc 0x80000014
        stnl 0           ; Link1In word := NotProcess.p
        ldc 0x11223344
        ldc 0x80000B20
        stnl 0           ; buf_b[0] := source word 0
        ldc 0x55667788
        ldc 0x80000B24
        stnl 0           ; buf_b[1] := source word 1
        ldc peer - sp_next ; B = code offset
        ldc 0x80000E00   ; A = child workspace
        startp
sp_next:
        ldc 0x80000B20   ; C = buf_b
        ldc 0x80000004   ; B = Link1Out
        ldc 8            ; A = count
        out              ; hard park: PerformIO{pri, ptr=C, cnt=A}
        stopp
peer:
        ldc 0x80000B10   ; C = buf_a
        ldc 0x80000014   ; B = Link1In
        ldc 8
        in               ; hard park: PerformIO{pri, ptr=C, cnt=A}
        ldc 0x80000B10   ; read back the received words (traced writes)
        ldnl 0
        stl 0
        ldc 0x80000B14
        ldnl 0
        stl 4
        stopp