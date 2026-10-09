; timeslice_link.asm - low-priority timeslicing that exercises the enqueue
; link write (github:pahihu/t4 D_check / reschedule). main runs at LOW
; priority and `runp`s its own workspace descriptor, so when the next
; timeslice fires the low queue is non-empty: the process's Iptr.s is
; written, then Wptr is linked onto the back of the queue (a write through
; the old back's Link.s at bptr1-8), and only then is the record committed.
; steps=5200
        ldc 0x80001001  ; own workspace descriptor | low priority
        runp            ; queue self at the back of the low queue
start:  j start
