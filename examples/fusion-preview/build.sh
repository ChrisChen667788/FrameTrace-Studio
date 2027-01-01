#!/bin/bash
set -euo pipefail
dest=${1:?Pass a build directory}
mkdir -p "$dest"
here=$(cd "$(dirname "$0")" && pwd)
clang++ -O3 -std=c++17 -fobjc-arc -framework Foundation -framework Metal "$here/preview.mm" -o "$dest/preview"
cp "$here/preview.metal" "$dest/preview.metal"
