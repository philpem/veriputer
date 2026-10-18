; sec_start.asm - start (0x1FF) soft reset (t425.pdf 3.5/3.7).
;
; The program reboots exactly once and then halts. A RAM flag at the absolute
; address 0x80000100 survives the reset (start does NOT clear RAM), so the
; second pass takes the halt branch. Immediately before `start` A=B=C=0 and
; Wptr is the entry workspace, so the committed `start` record matches the
; RTL's pre-reset trace (the RTL clears the stack on the following cycle).
;
; The START record itself is the pfix*opr encoding 21 2F FF (fn=0xF, op=0x1FF).
; After it the core consumes a second real parallel-link bootstrap stream,
; runs startup and re-runs the flag test, then deschedules with stopp; the scheduler has nothing left to
; run, so the machine halts.
; steps=40
        ldc 0x80000100   ; A := flag address
        ldnl 0           ; A := flag (0 on the first pass)
        cj do_start      ; flag == 0 -> set it and start; else pop and halt
        stopp            ; flag set (second pass): save Iptr and deschedule
do_start:
        ldc 1
        ldc 0x80000100
        stnl 0           ; flag := 1  (write survives the reset)
        ldc 0
        ldc 0
        start            ; soft reset: timers/queues cleared, RAM preserved
end:    j end
