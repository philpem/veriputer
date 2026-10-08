; sec_lddevid.asm - processor initialisation: lddevid pushes the product
; identity (t425.pdf table 11.10). The T425 is allocated identities 0..9
; inclusive (table 11.3); the RTL exposes it as the DEVICE_ID parameter
; (default 0). This is the T800 probe sequence from tn61:
;   ldc 2; ldc 1; ldc 0; lddevid; stl temp
; lddevid pushes one value (A := identity, B := old A, C := old B).
; Expected: slot0 (0x80000FFC) = 0, halted.
; steps=60
        ajw -4
        ldc 2
        ldc 1
        ldc 0
        lddevid        ; A := DEVICE_ID (0)
        stl 0
        stopp
