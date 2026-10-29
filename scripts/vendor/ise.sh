#!/usr/bin/env bash
set -euo pipefail
cd "${1:-/work}"
source_root="$(pwd -P)"
mkdir -p ise-build
while IFS= read -r source; do
    printf 'verilog work "%s/%s"\n' "$source_root" "$source"
done < source-list.txt > ise-build/t425_hw.prj
cd ise-build
cat > t425_hw.xst <<EOF
run
-ifn t425_hw.prj
-ifmt mixed
-ofn t425_hw.ngc
-ofmt NGC
-p ${ISE_PART:-xc6vlx365t-1ff1156}
-top t425_hw
-opt_mode Speed
-opt_level 1
-iobuf NO
-vlgincdir {$source_root/snapshot/rtl/t425}
EOF
xst -ifn t425_hw.xst -ofn t425_hw.syr
