; ROM startup establishes the workspace and timer queues before entry.
; Leave the saved-process slots immediately below Wptr to the scheduler.
    ldc 42
    stl -8
    ldl -8
    adc 1
    stl -9
    stopp
