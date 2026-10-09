; reboot_p2 -- second stage of the boot-rearm stale-byte regression
; (FINDINGS F43). Count-loaded after `start` re-armed the receiver. It inputs
; one byte from Link0's in channel and stores it at 0x80000F08, where the
; test reads it. Without the link_port boot-active flush, the stale bootstrap
; control byte buffered before the re-arm is delivered here instead of the
; byte the host actually queued. entry fixed by the boot convention (MemStart).

        ajw 4                   ; move Wptr above the code (see reboot_p1)
        ldc 0x80000F04          ; C = destination buffer (in RAM)
        ldc 0x80000010          ; B = Link0In word
        ldc 1                   ; A = count (one byte)
        in
        ldc 0x80000F04          ; A = buffer address
        ldnl 0                  ; A = [0x80000F04] (the received byte)
        ldc 0x80000F08          ; A = result address, B = byte
        stnl 0                  ; [0x80000F08] = byte (traced write)
        stopp
