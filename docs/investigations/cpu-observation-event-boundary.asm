ldc 2147483648
ldc 2147483652
stnl 0
ldc high_receiver+2147483760
ldc 2147486716
stnl 0
ldc 1056964608
ldc 2147485696
stnl 0
ldc 0
ldc 2147485960
stnl 0
ldc 0
ldc 2147486208
stnl 0
ldc 225
ldc 2147485964
stnl 0
ldc 2147486720
runp
fpldzerosn
fpldzerosn
fpldzerosn
ldc 2147485696
fpldnlsn
ldc 35
fpentry
fpldzerosn
fpadd
ldc 2147485964
ldc 2147483652
ldc 1
out
low_numeric: ldc 2147485960
ldnl 0
eqc 0
cj low_resumed
fpldzerosn
fpadd
j low_numeric
low_resumed:
ldc 4
fpentry
fpint
ldc 2147485952
fpstnlsn
fptesterr
ldc 2147485956
stnl 0
ldc 2147485952
ldc 2147483652
ldc 12
out
stopp
high_receiver:
fpldzerodb
fpldzerodb
fpldzerodb
ldc 156
fpentry
ldc 6
fpentry
ldc 2147486208
ldc 0x80000020
ldc 1
in
fpldzerodb
fpldzerodb
fpldzerodb
ldc 156
fpentry
ldc 6
fpentry
ldc 1
ldc 2147485960
stnl 0
stopp
