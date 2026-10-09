; sec_debug.asm - Phase 6: breakpoint support.
;   break (0xB1), clrj0break (0xB2), setj0break (0xB3), testj0break (0xB4),
;   and the j0 breakpoint (a j with operand 0 while EnableJ0Break is set).
; Semantics per tn61 "Breakpoint instructions": the current {Wptr, Iptr} is
; exchanged with the words above MemStart; high priority uses word offsets
; 0/1, low priority 2/3 (this program runs low priority, so 0x78/0x7C).
; entry=0x80000080 keeps MemStart..MemStart+12 clear of the loaded code.
; steps=90
        ajw -8
        ; set up the LOW-priority context: mem[0x78] = debug workspace,
        ; mem[0x7C] = debug entry address (absolute = label + entry)
        ldc dbg+0x80000080
        ldc 0x8000007C
        stnl 0
        ldc 0x80000F00
        ldc 0x80000078
        stnl 0
        ; set the j0 break flag and confirm it reads back set
        setj0break
        testj0break        ; push 1
        stl 0              ; slot0 = 1
        j 0                ; break enabled -> swap to the debug context
back:
        j back             ; final spin (j0 flag was cleared before break)
fail:
        ldc 0x0000DEAD
        stl 0
        j fail
dbg:
        testj0break        ; flag still set -> push 1
        stl 0              ; dw slot0 = 1
        clrj0break
        testj0break        ; push 0
        stl 1              ; dw slot1 = 0
        break              ; swap back -> resumes at 'back'
        j fail
