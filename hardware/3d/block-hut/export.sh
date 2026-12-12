#!/usr/bin/env bash
# Render the block hut's printable parts to stl/ and preview images to img/.
# Usage: ./export.sh [extra openscad -D overrides...]
#   e.g. ./export.sh -D 'style="section_house"' -D 'maestro="maestro6"'
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p stl img
for part in base shell door roof tower_casing tower_stack tower_guard; do
    echo "== $part"
    openscad -o "stl/block_hut_${part}.stl" -D "part=\"$part\"" "$@" block_hut.scad 2>&1 | grep -E 'ECHO|WARNING|ERROR' || true
done
openscad -o img/assembly.png --imgsize=1400,1000 --viewall --autocenter --camera=0,0,0,62,0,215,0 \
    -D 'part="assembly"' "$@" block_hut.scad >/dev/null 2>&1
openscad -o img/exploded.png --imgsize=1400,1000 --viewall --autocenter --camera=0,0,0,62,0,215,0 \
    -D 'part="exploded"' "$@" block_hut.scad >/dev/null 2>&1
openscad -o img/layout.png --imgsize=1400,1000 --viewall --autocenter --camera=0,0,0,0,0,0,0 \
    -D 'part="layout"' "$@" block_hut.scad >/dev/null 2>&1
echo "done: stl/ img/"
