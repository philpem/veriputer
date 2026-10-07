; sched_stopp - low-priority main startp's a low-priority child (queued:
; Run case 3b), main stopps -> StartNextProcess dequeues the child; the
; child later runp's the MAIN as a high-priority process (bit0=0 workspace)
; which preempts the child.
; Expected: main slot0=1, child slot0(=main+16)=2, main slot1=3,
; SaveBase holds the child's saved descriptor.
; steps=200
        ajw -8
        ldc child-go0   ; B operand: offset from the insn after startp
        ldlp 4          ; A operand: child workspace
        startp          ; same priority -> queued behind main
go0:
        ldc 1
        stl 0
        stopp           ; main deschedules -> child runs
go:
        ldc 3
        stl 1
        spin:
        j spin
child:
        ldc 2
        stl 0
        ldlp -4         ; A = main workspace (bit0 = 0 = high descriptor)
        runp            ; preempts the child (Run case 2)
