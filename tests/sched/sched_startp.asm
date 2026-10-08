; sched_startp - low-priority main runp's a HIGH-priority child: the child
; preempts (Run case 2: SaveRegisters + ActivateProcess), marks its slot,
; stopp deschedules it and StartNextProcess restores the interrupted main.
; Expected (golden-only; see test_scheduler_golden.py):
;   main slot0 (0x80000FE8) = 77, child slot0 (0x80000FF8) = 99,
;   both queues empty, Wptr back at main, Priority 1.
; steps=120
        ajw -6
        ; child's Iptr.s slot: mem[child_ws - 4] = child entry
        ldc child+0x80000070
        ldlp 4
        adc -4
        stnl 0
        ldlp 4          ; A = child workspace (aligned: bit0 = 0 = high)
        runp            ; machine low + process high -> preempt
go:
        ldc 77
        stl 0
        spin:
        j spin
child:
        ldc 99
        stl 0
        stopp           ; child deschedules; main resumes via RestoreRegisters
