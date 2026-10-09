; timer_move_preempt - a hi-priority timer expiring during a low-priority
; `move` suspends the block move (t425.pdf 11.5: "a block move instruction
; can be interrupted by a high priority process"). main (low) fills a 32-byte
; source block, runp's a HIGH-priority child, and starts a 32-byte `move`.
; The child tins a deadline clock+10: the move ticks the clocks per byte, so
; the deadline expires mid-copy. The child runs (marks its slot, stopps), then
; main's move RESUMES from the saved cursor and finishes.
; The move's first trace record therefore holds only the bytes copied before
; the preemption; the rest are attributed to the instruction after the move.
; Expected: child slot (0x80000E00) = 99; dest block (0x80000D00) equals
; source block (0x80000C00); main slot0 = 77. entry=0x80000070
; steps=200

        ajw -16
        ; fill source block (8 words = 32 bytes) at 0x80000C00
        ldc 0x11223344
        ldc 0x80000C00
        stnl 0
        ldc 0x55667788
        ldc 0x80000C04
        stnl 0
        ldc 0x99AABBCC
        ldc 0x80000C08
        stnl 0
        ldc 0xDDEEFF11
        ldc 0x80000C0C
        stnl 0
        ldc 0x22334455
        ldc 0x80000C10
        stnl 0
        ldc 0x66778899
        ldc 0x80000C14
        stnl 0
        ldc 0xAABBCCDD
        ldc 0x80000C18
        stnl 0
        ldc 0xEEFF1122
        ldc 0x80000C1C
        stnl 0
        ; start the high-priority child (preempts main)
        ldc child + 0x80000070
        ldc 0x80000E00
        adc -4
        stnl 0              ; child Iptr.s = child entry
        ldc 0x80000E00      ; A = child workspace (bit0 = 0 => high)
        runp                ; preempts main; the child runs
go:
        ; main resumes here after the child's tin
        ldc 0x80000C00      ; C = src
        ldc 0x80000D00      ; C = dst, B = src
        ldc 32              ; A = 32, B = dst, C = src
        move                ; long copy: preempted by the hi timer mid-way
        ldc 77
        stl 0
        stopp
child:
        ldtimer
        adc 10
        tin                 ; hi-pri deadline clock+10; main resumes
        ldc 99
        ldc 0x80000E00
        stnl 0              ; child ran (only reachable via the mid-move fire)
        stopp
