; ispy_boot -- minimal count-loaded image for the Unix-socket host-link
; transport test (Phase 7f step 1). The host client sends this as a
; boot-from-link count-load; the engine writes it to MemStart (0x80000070)
; and releases the CPU. The program pushes a constant and stops, so the
; commit trace's first record is the fetch at 0x80000070.
;
; Assembled explicitly by tests/test_ispy_transport.py (not by the trace
; corpus: it lives under tests/ispy/, which the corpus does not glob).
        ldc 0
        stopp
