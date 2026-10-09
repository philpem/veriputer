; timeslice_lend.asm - low-priority timeslicing on a loop-continue `lend`
; (github:pahihu/t4 D_check). The boot process runs at LOW priority and a
; self-targeting `lend` runs a huge replicated loop. `lend` preserves A/B
; (A = loop byte length, B = record address), so re-entry needs no body.
; At every `lend` whose SliceCount has reached 2 the process saves Iptr.s
; (the loop body), is requeued and resumes.
; steps=5200
        ajw -8
        ldc 100000
        stl 7           ; record[+4] := count (large: never finishes here)
        ldlp 6          ; A := record address (Wptr+24)
        ldc 2           ; A := 2 (byte length of the 2-byte `lend`), B := record
body:   lend
