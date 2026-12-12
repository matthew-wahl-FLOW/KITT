#!/bin/sh
# Rebuild the STLs and preview pictures from turnout_signal.scad (OpenSCAD 2021.01 or later).
# Usage: ./build.sh            (uses `openscad` from PATH, or $OPENSCAD)
set -eu
cd "$(dirname "$0")"
OPENSCAD=${OPENSCAD:-openscad}
for size in 3 5; do
    mkdir -p "stl/led$size"
    for part in shell_p shell_l mast cap footing plate; do
        "$OPENSCAD" -q --export-format binstl -D "part=\"$part\"" -D "led_size=$size" -o "stl/led$size/$part.stl" turnout_signal.scad
    done
done
mkdir -p renders
for size in 3 5; do
    "$OPENSCAD" -q -D 'part="assembly"' -D "led_size=$size" --imgsize=900,1200 \
        --camera=0,0,42,65,0,120,190 --colorscheme=Tomorrow -o "renders/assembly-led$size.png" turnout_signal.scad
    "$OPENSCAD" -q -D 'part="assembly"' -D "led_size=$size" --imgsize=900,1200 \
        --camera=0,0,42,65,0,300,190 --colorscheme=Tomorrow -o "renders/assembly-led$size-legs.png" turnout_signal.scad
done
"$OPENSCAD" -q -D 'part="plate"' -D led_size=3 --imgsize=1000,800 \
    --camera=10,-12,0,45,0,25,110 --colorscheme=Tomorrow -o renders/print-plate-led3.png turnout_signal.scad
