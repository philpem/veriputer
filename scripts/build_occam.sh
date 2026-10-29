#!/usr/bin/env bash
# Build an occam program to a toolset .btl using the D7205A toolset running
# on the pahihu t4 emulator (the compilers are transputer binaries).
#
# Requirements (see docs/verification.md):
#   ~/.local/opt/t4      (pahihu t4 emulator: bin/t4lnx64)
#   ~/d7205              (extracted D7205A toolset)
#
# Usage: build_occam.sh <name>     # compiles tests/occam/<name>.occ to
#                                  # sim/build/occam/<name>.btl
set -euo pipefail
source "${VERIPUTER_OCCAM_ENV:-$HOME/.local/opt/t4-env.sh}"

name="$1"
root="$(cd "$(dirname "$0")/.." && pwd)"
src="$root/tests/occam/$name"
out="$root/sim/build/occam"
mkdir -p "$out"
cp "$src.occ" "$src.lah" "$src.pgm" "$out/" 2>/dev/null || {
    echo "need $src.{occ,lah,pgm}"; exit 1; }
cd "$out"

oc     "$name" -ta -o "$name.tah"
ilink  -f "$name.lah" -ta -o "$name.cah"
occonf "$name.pgm" -o "$name.cfb"
icollect "$name.cfb" -o "$name.btl"
echo "$out/$name.btl"
