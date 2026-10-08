; sched_endp - replicated-process end: main and child share the {Iptr,count}
; record at main+16; each endp decrements the count; the process that finds
; count==1 becomes the continuation at `after` with Wptr = the record.
; Expected: after-marker 55 at 0x80000FF0 (the record's Iptr slot),
; count slot = 1, queues empty, running Wptr = 0x80000FF0.
; steps=200
        ajw -6
        ldc after+0x80000070
        stl 4           ; rec[0] = continuation address
        ldc 2
        stl 5           ; rec[1] = process count
        ldc child-go    ; B operand: byte offset from the next insn
        ldlp 2          ; A operand: child workspace
        startp          ; queue the child (same priority)
go:
        ldlp 4
        endp            ; main: count 2->1, deschedule (process ends)
after:
        ldc 55
        stl 0           ; continuation: Wptr = the record
        spin:
        j spin
child:
        ldlp 2          ; child ws = main+8 -> &rec = child+8
        endp            ; count==1: Iptr := rec[0], Wptr := rec
