; chan_alt -- ALT with one channel guard, driven by a peer `out` that hits
; the WAITING.p interlock: peer marks main's Wptr-3 := Ready.p, parks
; itself in the channel word, Run(main); main's disc claims the fired
; guard, altend falls into g0, whose `in` performs the deferred copy from
; the parked outputter's Wptr-3 and Run(peer).
; Chan word @0x80000B00, buf_a @0x80000B10, buf_b @0x80000B20,
; child workspace 0x80000E00.
; entry=0x80000070
; steps=80

; Software-owned source data; keep channel/buffers clear of the boot loader.
        ldc 0x11223344
        ldc 0x80000b20
        stnl 0
        ldc 0x55667788
        ldc 0x80000b24
        stnl 0
        ldc 0x99aabbcc
        ldc 0x80000b28
        stnl 0
        ldc 0xddeeff00
        ldc 0x80000b2c
        stnl 0

        ajw -4
        ldc 0x80000000
        ldc 0x80000B00
        stnl 0           ; chan word := NotProcess.p
        ldc peer - sp_next ; B = code offset
        ldc 0x80000E00   ; A = child workspace
        startp
sp_next:
        alt              ; State.s := Enabling.p
        ldc 0x80000B00   ; A = chan
        ldc 1            ; A = guard ready, B = chan
        enbc             ; chan word := Wdesc
        altwt            ; parks: State.s := Waiting.p
        ldc 0x80000B00   ; C = chan
        ldc 1            ; B = ready
        ldc 0            ; A = guard offset
        disc             ; claims: Wptr[0] := 0, A := TRUE
        altend           ; Iptr += 0 -> g0
g0:
        ldc 0x80000B10   ; A = buf_a
        ldc 0x80000B00   ; A = chan, B = buf_a
        ldc 16
        in               ; deferred copy buf_b -> buf_a, Run(peer)
        stopp
peer:
        ldc 0x80000B20   ; A = buf_b
        ldc 0x80000B00   ; A = chan, B = buf_b
        ldc 16
        out              ; Waiting.p interlock: main Wptr-3 := Ready, park
        stopp
