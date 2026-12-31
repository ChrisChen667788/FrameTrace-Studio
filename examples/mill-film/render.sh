#!/bin/bash
# Run from the root of the checkout. Requires a local macOS Metal device.
set -euo pipefail
dest=${1:?usage: bash examples/mill-film/render.sh new-output-folder}
mkdir -m 700 "$dest"
here=$(cd "$(dirname "$0")" && pwd)
python3 -m tools.mill_3d "$dest/sim.json" --frames 72 --strain .006 > "$dest/stats.json"
clang++ -O3 -std=c++17 -fobjc-arc -framework Foundation -framework Metal -framework AppKit \
  "$here/film.mm" -o "$dest/film"
"$dest/film" "$dest/sim.json" "$here/mill.metal" 3840 0 720 4 2>"$dest/render.log" |
  ffmpeg -hide_banner -loglevel error -f rawvideo -pix_fmt rgba -s:v 3840x2160 -framerate 24 -i pipe:0 -an \
    -vf "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p" \
    -colorspace bt709 -color_trc bt709 -color_primaries bt709 -c:v h264_videotoolbox \
    -b:v 36M -maxrate 49M -g 48 -movflags +faststart -n "$dest/mill.mp4"
frames=$(ffprobe -v error -select_streams v:0 -count_frames -show_entries stream=nb_read_frames -of csv=p=0 "$dest/mill.mp4")
test "$frames" = 720
shasum -a 256 "$dest/mill.mp4"
