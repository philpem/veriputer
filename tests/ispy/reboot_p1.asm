; reboot_p1 -- first stage of the boot-rearm stale-byte regression
; (FINDINGS F43). Count-loaded by the host peer, it inputs one byte from
; Link0's in channel (hc 4, word 0x80000010) and then executes `start`,
; which re-arms the engine boot receiver. The byte queued immediately after
; that `in` is the next stage's bootstrap control byte; it is present on the
; lane while this port's in-channel is idle, so the port buffers it. The
; `start` re-arm must discard that buffered byte (the boot receiver re-reads
; it from the lane), otherwise it leaks into the next stage's first `in`.
; entry fixed by the boot convention (MemStart).

        ajw 4                   ; move Wptr above the code so the in's
                                ; Iptr.s save does not clobber the program
        ldc 0x80000F00          ; C = destination buffer (in RAM)
        ldc 0x80000010          ; B = Link0In word
        ldc 1                   ; A = count (one byte)
        in
        start                   ; soft reset: re-arm the boot receiver
