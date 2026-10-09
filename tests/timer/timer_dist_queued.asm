; timer_dist_queued - `dist` against a guard that is still linked in the
; timer queue (not fired, not merely armed). main (low pri) arms a timer
; guard with a far deadline via talt/enbt, arms a channel guard, and enters
; taltwt: the timer is not due, so taltwt INSERTs main into the lo-priority
; timer queue and deschedules. The peer then `out`s on the channel, waking
; main through the Waiting.p interlock while its timer node is still queued.
; main resumes after taltwt and runs `dist` (B != 0): TLink.s now holds the
; queue link (NotProcess.p here), so the microcode takes the delete path
; (DeleteFirstStep/MiddleStep/FinalStep). It must unlink main, reset its
; TLink.s to TimeNotSet.p, drain the queue (TPtr[1] := NotProcess.p) and
; leave B := new head, C := successor.
; Expected: main slot0 = 77, TPtr1 = NotProcess.p, main TLink (Wptr-16) =
; TimeNotSet.p (0x80000002), halted. Chan word @0x80000F00, child ws
; 0x80000E00. entry=0x80000070
; steps=200

        ajw -4
        ldc 0x80000000
        ldc 0x80000F00
        stnl 0           ; chan word := NotProcess.p
        ldc child - sp_next ; B = code offset to the peer
        ldc 0x80000E00   ; A = child workspace (low pri: startp keeps ours)
        startp
sp_next:
        talt
        ldtimer          ; A = current lo clock
        adc 1000         ; far deadline: will not fire during the test
        ldc 1
        enbt             ; TLink.s := TimeSet.p, Time.s := deadline
        ldc 0x80000F00
        ldc 1
        enbc             ; chan word := Wdesc
        taltwt           ; not due, not ready -> insert & deschedule
        ; --- woken by the peer's `out`; timer node still queued ---
        ldc 1000         ; C = deadline (discarded by the delete walk)
        ldc 1            ; B = enabled flag
        ldc 0            ; A = guard offset
        dist             ; queued branch: unlink from the timer queue
        ldc 77
        stl 0
        stopp
child:
        ldc 0x80000F20   ; A = buf_b
        ldc 0x80000F00   ; A = chan, B = buf_b
        ldc 16
        out              ; parks; main's Waiting.p -> Ready.p, Run(main)
        stopp
