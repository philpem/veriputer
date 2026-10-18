; soc2_boot core0 -- sender half of the cross-core link-boot test.
; Boots via the real external Link0 endpoint, then runs at MemStart
; (0x80000070). The test
; appends the bootstrap byte stream [N, code0..codeN-1] immediately after
; this code (at label `data`). The sender reads N from the first byte of the
; stream, computes the transfer count N+1, and hard-outs those bytes to
; Link1Out (hc 1, channel word 0x80000004).
;
; soc2.v cross-wires core0.Link1 <-> core1.Link2 with six nets and no glue,
; so the bytes land on core1's Link2, where its engine boot receiver (boot_en
; high internally) count-loads them to MemStart and starts core1.
; Host bootstrap software establishes core0 workspace 0x80001000.
; .org makes label addresses absolute (the image is loaded at MemStart); the
; emitted bytes still start at the first instruction.
        .org 0x80000070
        ajw -4                  ; reserve one workspace word for the count
        ldc data
        lb                      ; A = data[0] = the control byte N
        adc 1                   ; A = N+1  (control byte + N code bytes)
        stl 0                   ; stash the count in workspace+0
        ldc 0x80000000
        ldc 0x80000004
        stnl 0                  ; Link1Out word := NotProcess.p
        ldc data                ; C = buffer
        ldc 0x80000004          ; B = Link1Out
        ldl 0                   ; A = count
        out                     ; PerformIO{pri, ptr=C, cnt=A}
        stopp
data:
