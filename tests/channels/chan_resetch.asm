; chan_resetch -- reset a soft channel word; A returns the old contents.
; The channel word @0x80000B00 is initialised to NotProcess.p in code
; (image data would collide with the reserved hard-channel region
; 0x80000000..0x8000006F), so `resetch` reads it, rewrites the same
; value, and leaves the old contents in A, which stl parks in Wptr[0].
; entry=0x80000070
; steps=60

        ajw -4
        ldc 0x80000000
        ldc 0x80000B00
        stnl 0           ; chan word := NotProcess.p
        ldc 0x80000B00   ; A = channel address
        resetch          ; A := old word, word := NotProcess.p
        stl 0            ; park A in Wptr[0] for the trace
        stopp
