; event_pins -- RTL-only pin-behaviour program for tests/test_event_pins.py.
; It parks on the hardware event channel (hc 8) and then spins forever so the
; harness can drive EventReq low AFTER the wake and observe EventAck drop.
; Not part of the trace-diff corpus (tests/pins is not globbed by
; tests/test_sim_t425.py). entry=0x80000070
        ajw -4
        ldc 0            ; dest (unused)
        ldc 0x80000020   ; A = event word, B = dest
        ldc 0            ; A = count 0, B = event word, C = dest
        in               ; park; EventReq wakes it
loop:
        ldc 0
        j loop           ; never halt
