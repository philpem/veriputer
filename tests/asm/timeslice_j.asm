; timeslice_j.asm - low-priority timeslicing on `j` (github:pahihu/t4
; D_check). The boot process runs at LOW priority; a tight `j` self-loop
; crosses two 1024-tick slice periods. At the `j` whose SliceCount has
; reached 2 the process saves Iptr.s into its workspace, is requeued at the
; back of the low queue, and resumes at the same instruction. The scheduler
; switch is invisible in the trace, so the only visible difference is the
; Iptr.s write attributed to that `j`.
; steps=5200
start:  j start
