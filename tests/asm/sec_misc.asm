; sec_misc.asm - Phase 2 wrap-up: rev, mint, ldpi, gajw, gcall.
; Values verified against the golden trace after assembly (see header notes
; below for what each section proves).
; steps=160
        ajw -8
        ; rev: swap the top two stack words
        ldc 5
        ldc 7
        rev                ; A=5, B=7
        stl 0              ; slot0 = 5
        ; mint: push MinInt
        mint
        stl 1              ; slot1 = 0x80000000
        ; ldpi: A := next-insn address + A (pointer to code)
        ldc 4
        ldpi
        stl 2              ; slot2 = <address of the instruction 4 bytes on>
        ; gajw: Wptr := A, A := old Wptr (move to a new workspace frame)
        ldlp 2             ; A = &slot2 (valid RAM address)
        gajw               ; Wptr = &slot2, A = old Wptr
        stl 2              ; stores old Wptr at newWptr+8
        ; gcall: Iptr := A, A := return address (no stack push)
        ldc frag+0x80000070   ; A = absolute address of frag
        gcall             ; jump there; A = next-insn address here
        spin:
        j spin            ; unreachable (frag spins)
frag:
        j frag
