; sec_ptrstore.asm - F13 queue-pointer stores (stlf/sthf/stlb/sthb),
; fptesterr, and a finishing `lend` loop (FINDINGS F16/F18).
;
;   stlf/sthf/stlb/sthb store A into the queue front/back registers and pop
;   the stack (Creg unchanged); fptesterr (T425, no FPU) pushes TRUE.
;   The `lend` loop must fall through when its count reaches zero (the bug
;   in FINDINGS F16 jumped back one iteration too many).
; steps=200
        ajw -8
        ; --- stlf: FPtr1 := A, then pop (A:=B, B:=C) ---
        ldc 0x11
        ldc 0x22
        ldc 0x33
        stlf            ; FPtr1 := 0x33; A=0x22, B=0x11
        stl 0           ; slot0 = 0x22 (A after pop)
        stl 1           ; slot1 = 0x11 (B after pop)
        ; --- sthf: FPtr0 := A ---
        ldc 0x44
        ldc 0x55
        sthf            ; FPtr0 := 0x55; A=0x44, B=0x44
        stl 2           ; slot2 = 0x44
        ; --- stlb: BPtr1 := A ---
        ldc 0x66
        stlb            ; BPtr1 := 0x66; A=0x44 (B from before)
        stl 3           ; slot3 = 0x44
        ; --- sthb: BPtr0 := A ---
        ldc 0x77
        sthb            ; BPtr0 := 0x77
        stl 4           ; slot4 = 0x44
        ; --- fptesterr: push TRUE (1) on a T425 ---
        fptesterr
        stl 5           ; slot5 = 1
        ; --- finishing `lend` loop: the body must run exactly 3 times ---
        ; record at Wptr+24 (slot6 = [0], slot7 = [+4]); counter at slot4.
        j lend_setup
body:   ldl 4           ; A := counter
        adc 1
        stl 4           ; counter += 1
        ldc lend-body   ; A := distance from body to lend (signed)
        adc 1           ; A := Iptr_after_lend - body (loop byte length)
        ldlp 6          ; push the record address (Wptr+24)
        rev             ; A := length, B := record address
lend:   lend
lend_setup:
        ldc 3
        stl 7           ; record[+4] := count = 3
        ldc 0
        stl 4           ; counter := 0
        j body
end:    j end
