#!/usr/bin/env bash
# Download external reference documents into docs/external/ (git-ignored).
# All content is copyrighted by its owners (Inmos/SGS-Thomson/etc.) - local reference use only.
set -euo pipefail
reference_destination="${1:-$(dirname "$0")/../docs/external}"
mkdir -p -- "$reference_destination"
cd -- "$reference_destination"

fetch() { # fetch <url> <out>
    if [ -s "$2" ]; then echo "have  $2"; else
        echo "get   $2"
        curl -fsSL --retry 3 --max-time 120 -o "$2.part" "$1"
        mv -- "$2.part" "$2"
    fi
}

# Instruction set references
fetch https://transputer.net/iset/pdf/tis-acwg.pdf        tis-acwg.pdf
fetch https://transputer.net/iset/errata/tis-acwg-errata.txt tis-acwg-errata.txt
fetch https://transputer.net/iset/pdf/tis-sum.pdf         tis-sum.pdf
fetch https://transputer.net/iset/appendix/appendix.pdf   appendix.pdf
fetch https://transputer.net/iset/appendix/appendix.html  appendix.html

# Chip + link adapter datasheets
fetch https://transputer.net/ibooks/dsheets/t425.pdf      t425.pdf
fetch https://transputer.net/ibooks/dsheets/t805.pdf      t805.pdf
fetch https://transputer.net/ibooks/dsheets/c011.pdf      c011.pdf
fetch https://transputer.net/ibooks/dsheets/c012.pdf      c012.pdf

# Technical notes (TRAM spec, debugging)
fetch https://transputer.net/tn/29/tn29.pdf               tn29.pdf
fetch https://transputer.net/tn/51/tn51.pdf               tn51.pdf
fetch https://transputer.net/tn/61/tn61.pdf               tn61.pdf

# Microcode ROM dumps (reference only - never used in RTL)
fetch https://transputer.net/iset/ucode/ucode.zip         ucode.zip
fetch https://transputer.net/iset/ucode/t425c.rom         t425c.rom
fetch https://transputer.net/iset/ucode/t805d.rom         t805d.rom

# T414 high-level microcode (occam) - literal CPU semantics
fetch https://transputer.net/iset/occ/t414b.occ          t414b.occ

echo "done."
