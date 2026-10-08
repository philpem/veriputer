; boot_exec -- count-loaded over Link0 by the host peer (Phase 4d). The
; engine boot receiver writes these bytes to MemStart (0x80000070) with no
; CPU microcode, then the core starts at MemStart. The program writes two
; known words (visible in the commit trace) and stopp's.
; No ; entry directive: the boot convention fixes the load address.
; steps=12

        ldc 0xDEADBEEF
        ldc 0x80000F00
        stnl 0
        ldc 0x600DBEEF
        ldc 0x80000F04
        stnl 0
        stopp
