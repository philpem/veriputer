; soc2_exchange core0 -- sender half of the two-core link-exchange smoke.
; `out` 8 bytes (2 words) on Link1 (hc 1, channel word 0x80000004); core1
; receives them on its Link2 (hc 6, channel word 0x80000018). soc2.v
; cross-wires core0.Link1 <-> core1.Link2 with six nets and no glue.
; Source buffer buf_b @0x80000F20; workspace 0x80000E00.
; entry=0x80000070
; wptr=0x80001000
; steps=400

        ajw -128                ; Wptr 0x80001000 -> 0x80000E00 (in RAM)
        ldc 0x80000000
        ldc 0x80000004
        stnl 0                  ; Link1Out word := NotProcess.p
        ldc 0x11223344
        ldc 0x80000F20
        stnl 0                  ; buf_b[0] := 0x11223344
        ldc 0x55667788
        ldc 0x80000F24
        stnl 0                  ; buf_b[1] := 0x55667788
        ldc 0x80000F20          ; C = buf_b
        ldc 0x80000004          ; B = Link1Out
        ldc 8                   ; A = count
        out                     ; hard park: PerformIO{pri, ptr=C, cnt=A}
        stopp
