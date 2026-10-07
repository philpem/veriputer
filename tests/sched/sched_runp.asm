; sched_runp - runp a LOW-priority child (Run case 3b: queued while main
; runs); main stopps -> StartNextProcess dequeues the child; the child
; stopps too -> both queues empty -> idle (Wptr = NotProcess.p) -> the
; golden halts.
; Expected: halted, main slot0(0x80000FE8)=1, child slot0 (0x80000FF8)=2,
; Wptr = NotProcess.p, Wdesc = NotProcess.p|1.
; steps=200
        ajw -6
        ldc child+0x80000000
        ldlp 4
        adc -4
        stnl 0          ; child's Iptr.s
        ldlp 4          ; A = child workspace
        ldc 1
        or              ; A = ws | 1 -> low-priority descriptor
        runp            ; queued (machine busy)
        ldc 1
        stl 0
        stopp           ; main ends -> child runs
go:
        j go
child:
        ldc 2
        stl 0
        stopp           ; child ends -> idle
