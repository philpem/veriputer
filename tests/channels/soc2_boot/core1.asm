; soc2_boot core1 -- tiny payload count-loaded over Link2 by core0's sender.
; core0 hard-outs the byte stream [N, code...] on its Link1; soc2.v cross-
; wires core0.Link1 <-> core1.Link2, so core1's engine boot receiver loads
; these N bytes to MemStart (0x80000070) and starts the core there as a low
; priority process. The program writes two recognisable constants (visible in
; the commit trace) and stopp's.
; entry is fixed by the boot convention (MemStart); no ; entry directive.
        ldc 0x12345678
        ldc 0x80000F00
        stnl 0
        ldc 0xC0FFEE00
        ldc 0x80000F04
        stnl 0
        stopp
