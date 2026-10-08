; boot_race -- count-loaded over the WINNING link by the two-link racing
; boot test (Phase 4d Stage 2). The losing link (0) had its control byte
; retained, unacknowledged, by the central boot block. This program inputs
; that byte from Link0's in channel (hc 4, word 0x80000010) and stores it
; into its workspace, so the commit trace shows the retained value and the
; byte proves consumable by a normal `in`.
; entry fixed by the boot convention (MemStart); steps=20

        ajw -16
        ldc 0x80000000
        ldc 0x80000010          ; Link0In word
        stnl 0                  ; Link0In word := NotProcess.p
        ldc 0x80000F0C          ; C = destination buffer (in RAM)
        ldc 0x80000010          ; B = Link0In
        ldc 1                   ; A = count (one retained byte)
        in
        ldc 0x80000F0C          ; read back the received byte
        ldnl 0
        stl 0                   ; Wptr[0] := byte (traced write)
        stopp
