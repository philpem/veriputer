; soc2_exchange core1 -- receiver half of the two-core link-exchange smoke.
; `in` 8 bytes (2 words) on Link2 (hc 6, channel word 0x80000018); core0
; sends them over its Link1. The engine DMA lands the bytes in buf_a
; @0x80000F10 (invisible to the commit trace), then they are read back into
; workspace 0x80000E00 so the transferred payload is visible per-core.
; entry=0x80000070
; wptr=0x80001000
; steps=400

        ajw -128                ; Wptr 0x80001000 -> 0x80000E00 (in RAM)
        ldc 0x80000000
        ldc 0x80000018
        stnl 0                  ; Link2In word := NotProcess.p
        ldc 0x80000F10          ; C = buf_a
        ldc 0x80000018          ; B = Link2In
        ldc 8                   ; A = count
        in                      ; hard park: PerformIO{pri, ptr=C, cnt=A}
        ldc 0x80000F10          ; read back received word 0 (traced write)
        ldnl 0
        stl 0
        ldc 0x80000F14          ; read back received word 1 (traced write)
        ldnl 0
        stl 4
        stopp
