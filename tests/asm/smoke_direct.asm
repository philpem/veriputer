; smoke_direct.asm - all 13 direct (primary) ops, deterministic, both cj paths.
; Workspace descends from RAM top; all slots stay on-chip.
; steps=80
        ldc 5
        cj t0          ; not taken (A=5): pop
        ldc 6
t0:     ldc 7
        call f1        ; push C,B,A,ret; Wptr -= 16; A = ret
f1:     ajw -4
        stl 3          ; slot3 = ret
        ldc 42
        stl 0          ; slot0 = 42
        ldl 0          ; A = 42
        adc -2         ; A = 40
        stl 1          ; slot1 = 40
        ldlp 1         ; A = &slot1
        ldnl 0         ; A = mem[&slot1] = 40
        eqc 40         ; A = 1
        cj skip        ; not taken (A=1): pop
        ldc 2863       ; executed
skip:   ldc 99         ; A = 99 (data)
        ldlp 0         ; push &slot0 (99 -> B)
        ldnlp 2        ; A = &slot0 + 8 = &slot2
        stnl 0         ; mem[&slot2] = 99; A := C
        ldl 1          ; A = 40
        eqc 41         ; A = 0
        cj done        ; taken: skip next
        ldc 7777       ; skipped
done:   j end
end:    j end
