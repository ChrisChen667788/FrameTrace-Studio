"""Repeat the public mill proxy lookup benchmark without a desktop, GPU or network."""

import argparse
import json
from pathlib import Path

from frametrace.cg_edit_next import signature
from frametrace.cg_playback_stage import FrameStore, binding, file_hash, prepare
from frametrace.cg_render import checked_volume
from tools.cg_playback_stage import benchmark

MOVIE = "bf3a9c07508d0b5870d886609d97edccbdd6fe92f314d2e377de0b936e24aba4"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("movie", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    root = checked_volume()
    if a.out.resolve() != a.out or (root and root / "projects" not in a.out.parents):
        p.error("Provide an unused absolute project directory on the configured volume")
    if file_hash(a.movie) != MOVIE:
        p.error("Expected the 30-second public 1080p mill.mp4")
    a.out.mkdir(mode=0o700)
    log = a.out / "reel.json"
    views = [[720, "reel"]]
    log.write_text(json.dumps(views))
    project = {
        "assets": {
            "camera": {
                "sha256": file_hash(log),
                "frames": 720,
                "fps": 24,
                "views": views,
            }
        },
        "fps": 24,
        "locks": [],
        "clips": [
            {
                "id": "s",
                "track": "V1",
                "asset": "camera",
                "speed": 1,
                "src": 0,
                "start": 0,
                "stop": 720,
                "label": "reel",
            }
        ],
    }
    ref = binding(project, log, a.movie, MOVIE)
    table = prepare(a.movie, ref, a.out, 320)
    runs = []
    for _ in range(3):
        with FrameStore(a.out / "proxy.rgbz", table, ref, signature(table)) as store:
            runs.append(benchmark(project, ref, store))
    result = {"movie": MOVIE, "proxy": [320, 180], "runs": runs}
    text = json.dumps(result, indent=2, allow_nan=False)
    (a.out / "timing.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
