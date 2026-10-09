; sec_testreg.asm - Phase 6: undocumented register-test instructions.
;   testlds/lde/ldd (#23..#25), teststs/ste/std (#26..#28),
;   testhardchan (#2D).
; All present on every transputer; opcodes and semantics from Guy Harriman,
; "Transputer Instruction Set Appendix" (Nov 1988), sections 4/5/6, and
; t414b.occ o.testld*/o.testst*/o.testhardchan (2094-2127). Gated in the RTL
; by INCLUDE_TEST_OPS (default on).
; steps=90
        ajw -64
        ; --- DReg round trip: store A then load it back; slot0 = 0x0D0D0001
        ldc 0x0D0D0001
        teststd
        testldd
        stl 0
        ; --- EReg round trip; slot1 = 0x0E0E0002
        ldc 0x0E0E0002
        testste
        testlde
        stl 1
        ; --- StatusReg round trip with a benign value (bit 8, unused);
        ;     slot2 = 0x00000100
        ldc 0x00000100
        teststs
        testlds
        stl 2
        ; --- testhardchan on Link0-In (hard channel 4 = #80000010).
        ; The channel stack starts (Count,Ptr,DBuff) = (0,0,0); each
        ; testhardchan pushes BReg and pops the old DBuff into A. To push V:
        ;   ldc V ; mint ; ldnlp 4 ; testhardchan
        ; Popped A after pushes [AA11,BB22,CC33,DD44,EE55,FF66] is:
        ;   0, 0, 0, 0xAA11, 0xBB22, 0xCC33  -> slots 3..8
        ldc 0xAA11
        mint
        ldnlp 4
        testhardchan
        stl 3
        ldc 0xBB22
        mint
        ldnlp 4
        testhardchan
        stl 4
        ldc 0xCC33
        mint
        ldnlp 4
        testhardchan
        stl 5
        ldc 0xDD44
        mint
        ldnlp 4
        testhardchan
        stl 6
        ldc 0xEE55
        mint
        ldnlp 4
        testhardchan
        stl 7
        ldc 0xFF66
        mint
        ldnlp 4
        testhardchan
        stl 8
end:    j end
