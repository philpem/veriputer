; timer_ldtimer - ldtimer reads the priority clock; sttimer stores both
; clocks. Tick policy: one tick per committed instruction, so ldtimer sees
; 1 after the ajw and 5 after the sttimer.
; Expected: slot0 (0x80000FFC) = 1, slot1 (0x80000FF8) = 5, halted.
; steps=60
        ajw -4
        ldtimer        ; A = clock (1 tick so far)
        stl 0
        ldc 5
        sttimer        ; both clocks := 5; A := B; B := C
        ldtimer        ; A = 5
        stl 1
        stopp
