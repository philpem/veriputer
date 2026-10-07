; timer_tin_preempt - a HIGH-priority child tins a near deadline and
; deschedules; the low-priority main spins; the expiry fires at a main
; instruction BOUNDARY and preempts it (HandleTimerRequest -> Run case 2:
; save main, activate child). The child marks its slot and stopps; main
; resumes via RestoreRegisters and keeps spinning (no halt: steps cap).
; Tick budget: runp at 7, child tin at 8 (TNext 13), main j-spin ticks
; 10..13 -> fire at the boundary after the tick to 13.
; Expected: child slot0 (0x80000FF0) = 99, main slot0 (0x80000FD0) = 1,
; not halted, both process queues empty.
; steps=60
        ajw -12
        ldc child+0x80000000
        ldlp 8
        adc -4
        stnl 0         ; child Iptr.s
        ldlp 8         ; A = child workspace (bit0 = 0 = high)
        runp           ; machine low + process high -> preempt
go:
        ldc 1
        stl 0
spin:
        j spin
child:
        ldc 12
        tin            ; child waits; main resumes via RestoreRegisters
        ldc 99
        stl 0          ; only reachable via the boundary fire
        stopp
