"""Time mapping and physical state for the six-shot assembly study. SI unless noted."""

import hashlib
import json
from itertools import combinations
from math import dist, isfinite, tau
from pathlib import Path

from .mill_3d import simulate

FPS = 24
LENGTH = 1440
CUTS = (1, 241, 481, 721, 961, 1201)
SCALE = 1.935
NAMES = ("floor", "motor", "inside", "impact", "current", "return")
RANGES = ((0, 0.64), (0.18, 0.80), (0.5, 1.8))


def sha(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def moment(f):
    if type(f) is not int or not 1 <= f <= LENGTH:
        raise ValueError("frame must be within the shot list")
    k, j = divmod(f - 1, 240)
    u = j / 239
    if k in (2, 3, 4):
        a, b = RANGES[k - 2]
        return k, u, round((a + (b - a) * u) * 3840)
    return k, u, None


def shutter_for(frame):
    """Never integrate across a camera cut. Keep motion on the last shot tail."""
    moment(frame)
    return 0.0 if frame in CUTS or frame + 1 in CUTS else 0.36


def reuse_cycles_cache(frames):
    """Cycles can retain the wrong surface when motion blur is toggled mid-batch."""
    shutters = {shutter_for(frame) for frame in frames}
    return len(shutters) == 1


def angle(f):
    _, _, tick = moment(f)
    base = 3.5 * tau / 60
    if f < 481:
        return base * (f - 1) / 24
    time = tick / 3840 if tick is not None else RANGES[-1][1]
    return 20 * base + time * 2.25 + max(f - 1200, 0) * base / 24


def world(x, y, z):
    return (z * SCALE, x * SCALE, 3.35 + y * SCALE)


def particle_types(src):
    kinds = tuple(p["kind"] for p in src["frames"][0]["particles"])
    if kinds != ("ore",) * 48 + ("steel",) * 6 or any(
        tuple(p["kind"] for p in f["particles"]) != kinds for f in src["frames"]
    ):
        raise ValueError("Unexpected particle identity or order")
    return kinds


def validate_pair(source, dense, water):
    if not dense["source"] == water["source_sha256"] == source:
        raise ValueError("mixed simulation inputs")
    if (
        water["feedback"]
        or water["fps"] != FPS
        or len(water["x"]) != 48
        or len(water["z"]) != 24
        or len(water["frames"]) < 45
    ):
        raise ValueError("unexpected water grid")
    if len(dense["radii"]) != 54 or len(dense["positions"]) != len(
        {moment(f)[2] for f in range(481, 1201)}
    ):
        raise ValueError("unexpected particle grid")


def replay(src):
    """Check all 45 reference samples and capture 720 pictures on exact DEM ticks."""
    if not (
        src["schema"] == "frametrace.mill3d.v1"
        and src["step_hz"] == 3840
        and src["fps"] == 24
        and src["strain"] == 0.006
        and src["omega"] == 2.25
        and src["drag"] == 3
        and src["seed"] == 17
        and len(src["frames"]) >= 45
    ):
        raise ValueError("unexpected reference preset")
    particle_types(src)
    required = {moment(f)[2] for f in range(481, 1201)}
    captured = {}

    def observe(tick, points):
        if tick in required:
            captured[tick] = points

    ref = simulate(frames=45, strain=0.006, capture=observe)
    if (
        src["frames"][:45] != ref["frames"]
        or ref["events"] != src["events"]
        or set(captured) != required
    ):
        raise ValueError("source differs from DEM replay")
    return captured


def gap(xyz, radii):
    if not (
        len(xyz) == len(radii) == 54
        and all(len(p) == 3 and all(isfinite(c) for c in p) for p in xyz)
        and all(isfinite(r) and r > 0 for r in radii)
    ):
        raise ValueError("invalid solid positions")
    return min(
        dist(xyz[i], xyz[j]) - radii[i] - radii[j]
        for i, j in combinations(range(54), 2)
    )


def prepare(src, out):
    d = json.loads(Path(src).read_bytes())
    points = replay(d)
    radii = [p["r"] for p in d["frames"][0]["particles"]]
    payload = {
        "source": sha(src),
        "radii": radii,
        "positions": points,
        "min_gap_m": min(gap(p, radii) for p in points.values()),
    }
    with Path(out).open("x") as f:
        json.dump(payload, f, separators=(",", ":"), allow_nan=False)
    return len(points), payload["min_gap_m"]


if __name__ == "__main__":
    import sys

    print(prepare(*sys.argv[1:]))
