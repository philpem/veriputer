; sec_ldmemstartval.asm - processor initialisation: ldmemstartval pushes
; MemStart = #80000070, the first word of user memory (t425.pdf 4 and
; table 11.10). The reserved low page #00..#6F holds registers, so user
; memory begins at #80000070.
; ldmemstartval pushes one value (A := MemStart, B := old A, C := old B).
; Expected: slot0 (0x80000FFC) = 0x80000070, halted.
; steps=60
        ajw -4
        ldmemstartval  ; A := MemStart (0x80000070)
        stl 0
        stopp
