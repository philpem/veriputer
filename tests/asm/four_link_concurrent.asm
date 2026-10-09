; four_link_concurrent -- exercise all four link engines at once over the
; single-core loopback wiring (tb_t425.cpp loops each link's out lane back
; into its own in lane; the golden model's Machine.engine.loopback() does
; the same for all four lanes).
;
; A link's out lane feeds its OWN in lane, so one process can never both
; send and receive on the same link: it would park on `out` waiting for a
; receiver that never runs. The program therefore uses EIGHT child
; processes, all parked together on the low-priority scheduler queue:
;
;   4 senders   snd0..snd3   `out` 16 bytes on Link0Out..Link3Out
;   4 receivers rcv0..rcv3   `in`  16 bytes on Link0In..Link3In, then
;                            read the received words back into a visible
;                            page (the engine's DMA is invisible to the
;                            commit trace, like timer firings).
;
; main spawns all eight and stops. The engine then drives the four
; independent transports; each link carries its own recognisable data
; (link N word k = (N+1)<<28 | k), so the readback writes in the trace
; show exactly which lane delivered what.
;
; Memory map (everything below the 0x80001000 RAM limit; the reserved low
; page 0x80000000..0x8000006F is registers, so code/data start at 0x70):
;   source  buffers  0x80000C00,0x80000C10,0x80000C20,0x80000C30
;   receive buffers  0x80000C80,0x80000C90,0x80000CA0,0x80000CB0
;   readback buffers 0x80000D00,0x80000D10,0x80000D20,0x80000D30
;   child workspaces 0x80000E00,0x80000E20,0x80000E40,0x80000E60 (senders)
;                    0x80000E80,0x80000EA0,0x80000EC0,0x80000EE0 (receivers)
;   hard channels    Link0Out=0x80000000..Link3In=0x8000001C
; entry=0x80000070
; loopback=1
; steps=400

        ajw -4

        ; --- initialise the eight hard-channel words to NotProcess.p ------
        ldc 0x80000000
        ldc 0x80000000
        stnl 0                    ; Link0Out := NotProcess.p
        ldc 0x80000000
        ldc 0x80000004
        stnl 0                    ; Link1Out := NotProcess.p
        ldc 0x80000000
        ldc 0x80000008
        stnl 0                    ; Link2Out := NotProcess.p
        ldc 0x80000000
        ldc 0x8000000C
        stnl 0                    ; Link3Out := NotProcess.p
        ldc 0x80000000
        ldc 0x80000010
        stnl 0                    ; Link0In := NotProcess.p
        ldc 0x80000000
        ldc 0x80000014
        stnl 0                    ; Link1In := NotProcess.p
        ldc 0x80000000
        ldc 0x80000018
        stnl 0                    ; Link2In := NotProcess.p
        ldc 0x80000000
        ldc 0x8000001C
        stnl 0                    ; Link3In := NotProcess.p

        ; --- source buffers: link N word k = (N+1)<<28 | k ---------------
        ; link 0 (0x80000C00): 0x10000000..0x10000003
        ldc 0x10000000
        ldc 0x80000C00
        stnl 0
        ldc 0x10000001
        ldc 0x80000C04
        stnl 0
        ldc 0x10000002
        ldc 0x80000C08
        stnl 0
        ldc 0x10000003
        ldc 0x80000C0C
        stnl 0
        ; link 1 (0x80000C10): 0x20000000..0x20000003
        ldc 0x20000000
        ldc 0x80000C10
        stnl 0
        ldc 0x20000001
        ldc 0x80000C14
        stnl 0
        ldc 0x20000002
        ldc 0x80000C18
        stnl 0
        ldc 0x20000003
        ldc 0x80000C1C
        stnl 0
        ; link 2 (0x80000C20): 0x30000000..0x30000003
        ldc 0x30000000
        ldc 0x80000C20
        stnl 0
        ldc 0x30000001
        ldc 0x80000C24
        stnl 0
        ldc 0x30000002
        ldc 0x80000C28
        stnl 0
        ldc 0x30000003
        ldc 0x80000C2C
        stnl 0
        ; link 3 (0x80000C30): 0x40000000..0x40000003
        ldc 0x40000000
        ldc 0x80000C30
        stnl 0
        ldc 0x40000001
        ldc 0x80000C34
        stnl 0
        ldc 0x40000002
        ldc 0x80000C38
        stnl 0
        ldc 0x40000003
        ldc 0x80000C3C
        stnl 0

        ; --- spawn the four senders, then the four receivers ---------------
        ; startp takes A = child workspace, B = code offset from the
        ; instruction after startp; the label immediately after startp
        ; (spN) is that point, so `sndN - spN` is the correct offset.
        ldc snd0 - sp0
        ldc 0x80000E00
        startp
sp0:
        ldc snd1 - sp1
        ldc 0x80000E20
        startp
sp1:
        ldc snd2 - sp2
        ldc 0x80000E40
        startp
sp2:
        ldc snd3 - sp3
        ldc 0x80000E60
        startp
sp3:
        ldc rcv0 - sp4
        ldc 0x80000E80
        startp
sp4:
        ldc rcv1 - sp5
        ldc 0x80000EA0
        startp
sp5:
        ldc rcv2 - sp6
        ldc 0x80000EC0
        startp
sp6:
        ldc rcv3 - sp7
        ldc 0x80000EE0
        startp
sp7:
        stopp                    ; main parks; the eight children proceed

        ; --- senders: park on `out` with C=source, B=LinkNOut, A=16 --------
snd0:
        ldc 0x80000C00
        ldc 0x80000000           ; Link0Out
        ldc 16
        out
        stopp
snd1:
        ldc 0x80000C10
        ldc 0x80000004           ; Link1Out
        ldc 16
        out
        stopp
snd2:
        ldc 0x80000C20
        ldc 0x80000008           ; Link2Out
        ldc 16
        out
        stopp
snd3:
        ldc 0x80000C30
        ldc 0x8000000C           ; Link3Out
        ldc 16
        out
        stopp

        ; --- receivers: park on `in` (C=receive buffer, B=LinkNIn, A=16),
        ; then read the four engine-written words into the readback page so
        ; the committed values are visible in the trace ---------------------
rcv0:
        ldc 0x80000C80
        ldc 0x80000010           ; Link0In
        ldc 16
        in
        ldc 0x80000C80
        ldnl 0
        ldc 0x80000D00
        stnl 0
        ldc 0x80000C84
        ldnl 0
        ldc 0x80000D04
        stnl 0
        ldc 0x80000C88
        ldnl 0
        ldc 0x80000D08
        stnl 0
        ldc 0x80000C8C
        ldnl 0
        ldc 0x80000D0C
        stnl 0
        stopp
rcv1:
        ldc 0x80000C90
        ldc 0x80000014           ; Link1In
        ldc 16
        in
        ldc 0x80000C90
        ldnl 0
        ldc 0x80000D10
        stnl 0
        ldc 0x80000C94
        ldnl 0
        ldc 0x80000D14
        stnl 0
        ldc 0x80000C98
        ldnl 0
        ldc 0x80000D18
        stnl 0
        ldc 0x80000C9C
        ldnl 0
        ldc 0x80000D1C
        stnl 0
        stopp
rcv2:
        ldc 0x80000CA0
        ldc 0x80000018           ; Link2In
        ldc 16
        in
        ldc 0x80000CA0
        ldnl 0
        ldc 0x80000D20
        stnl 0
        ldc 0x80000CA4
        ldnl 0
        ldc 0x80000D24
        stnl 0
        ldc 0x80000CA8
        ldnl 0
        ldc 0x80000D28
        stnl 0
        ldc 0x80000CAC
        ldnl 0
        ldc 0x80000D2C
        stnl 0
        stopp
rcv3:
        ldc 0x80000CB0
        ldc 0x8000001C           ; Link3In
        ldc 16
        in
        ldc 0x80000CB0
        ldnl 0
        ldc 0x80000D30
        stnl 0
        ldc 0x80000CB4
        ldnl 0
        ldc 0x80000D34
        stnl 0
        ldc 0x80000CB8
        ldnl 0
        ldc 0x80000D38
        stnl 0
        ldc 0x80000CBC
        ldnl 0
        ldc 0x80000D3C
        stnl 0
        stopp
