; timer_ldtimer - ldtimer reads the priority clock; sttimer stores both
; clocks. Boot priority is LOW, so ldtimer reads the lo-pri clock, which
; advances 1 tick per 64 quanta (1:64, Phase 3d): 0 after the ajw, 5
; after the sttimer. The hi-pri clock (ClockReg[0]) still ticks every
; quantum - the final assert pins [10, 5].
; Expected: slot0 (0x80000FFC) = 0, slot1 (0x80000FF8) = 5, halted.
; steps=60
        ajw -4
        ldtimer        ; A = lo clock (0: 1 quantum, no rollover yet)
        stl 0
        ldc 5
        sttimer        ; both clocks := 5; A := B; B := C
        ldtimer        ; A = 5
        stl 1
        stopp
