; read_after_write.asm - pins CPU read-after-write ordering after the M6
; synchronous-RAM retiming. A value is computed, stored to RAM, loaded straight
; back, and the loaded value is re-stored: the re-store lands on the CPU write
; channel, so a stale read following the store would change the traced write
; data and diverge from the golden model (whose dict has immediate write
; visibility). The cases cover local store/load, an overwrite of a just-written
; slot, and a store-a-pointer-then-dereference sequence.
; steps=60
        ajw -12
        ; 1) compute -> store -> immediate load -> store the loaded value
        ldc 0x12345678      ; A := value
        stl 6               ; mem[W+24] := 0x12345678
        ldl 6               ; A := mem[W+24]        (read-after-write)
        stl 7               ; mem[W+28] := A         -> trace write 0x12345678
        ; 2) overwrite a slot, then load it
        ldc 0x0F0F0F0F
        stl 8               ; mem[W+32] := 0x0F0F0F0F
        ldc 0x11111111
        stl 8               ; mem[W+32] := 0x11111111 (overwrite)
        ldl 8               ; A := 0x11111111
        stl 9               ; -> trace write 0x11111111
        ; 3) store a pointer, then dereference it immediately
        ldlp 6              ; A := &slot6, B := 0x11111111
        stl 10              ; mem[W+40] := &slot6
        ldl 10              ; A := &slot6
        ldnl 0              ; A := mem[&slot6] = 0x12345678
        stl 11              ; -> trace write 0x12345678
        j end
end:    j end
