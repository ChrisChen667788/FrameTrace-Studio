"""Generate a fresh partially filled SPH/DEM experiment and shot cache."""

import argparse
import hashlib
import json
import os
from dataclasses import replace
from math import hypot, isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from frametrace.cg_fluid import FPS, HZ, SCHEMA, Case, grid, simulate
from frametrace.cg_fluid_audit import audit, compare, diagnostics, restart
from frametrace.fusion import SCALE, moment, world
from frametrace.storage_profile import storage_root


def replay(doc, dense):
    """Camera frames 481…1200, exact solid ticks and interpolated fluid."""
    if (
        doc["schema"] != SCHEMA
        or doc["fps"] != FPS
        or doc["step_hz"] not in (HZ, 2 * HZ, 4 * HZ)
        or len(doc["frames"]) < 45
        or (doc["x"], doc["z"], doc["bed"]) != grid()
        or doc["omega"] != 2.25
    ):
        raise ValueError("Incompatible assembly preset")
    radii = [g["r"] for g in doc["frames"][0]["particles"]]
    if len(radii) != 54:
        raise ValueError("Expected 54 DEM bodies")
    if set(dense) != {moment(i)[2] for i in range(481, 1201)}:
        raise ValueError("Incomplete or extra DEM ticks")
    result = []
    for frame in range(481, 1201):
        shot, _, tick = moment(frame)
        points = dense[tick]
        if any(len(p) != 3 or not all(map(isfinite, p)) for p in points):
            raise ValueError("Invalid DEM sample")
        if tick % (HZ // FPS) == 0:
            checkpoint = doc["frames"][tick // (HZ // FPS)]["particles"]
            if any(
                tuple(g[k] for k in "xyz") != tuple(p)
                for g, p in zip(checkpoint, points, strict=True)
            ):
                raise ValueError("Mixed DEM source")
        particles = [
            [*world(*point), r * SCALE] for point, r in zip(points, radii, strict=True)
        ]
        water, flow = [], []
        if shot == 4:
            i, sub = divmod(tick, HZ // FPS)
            u = sub / (HZ // FPS)
            a, b = doc["frames"][i : i + 2]
            for j, z in enumerate(doc["z"]):
                for k, x in enumerate(doc["x"]):
                    y = a["y"][j][k] * (1 - u) + b["y"][j][k] * u
                    water.append(list(world(x, y, z)))
            count = len(a["fluid"])
            if count < 32 or count != len(b["fluid"]):
                raise ValueError("Fluid sample count changed")
            for m in range(32):
                key = int((m + 0.5) * count / 32)
                left, right = a["fluid"][key], b["fluid"][key]
                x, y, z, vx, vy, vz, _ = [
                    p * (1 - u) + q * u for p, q in zip(left, right, strict=True)
                ]
                scale = min(0.405, 0.47 / max(1e-9, hypot(vx, vy, vz)))
                flow.append([*world(x, y, z), vz * scale, vx * scale, vy * scale])
        result.append(
            {"frame": frame, "particles": particles, "water": water, "flow": flow}
        )
    return result


def write(dest, data):
    """Publish a fully encoded, non-overwriting file on the same volume."""
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    with NamedTemporaryFile(dir=dest.parent) as temp:
        temp.write(payload)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, dest)


def record(case):
    """Keep the original camera clock even when the DEM clock is refined."""
    dense = {}
    peak = []
    factor = case.dem_hz // HZ
    ticks = {moment(i)[2] * factor for i in range(481, 1201)}

    def capture(tick, grains):
        if tick in ticks:
            dense[tick // factor] = [g.p for g in grains]
        for i, g in enumerate(grains):
            pen = hypot(*g.p[:2]) + g.r - 1
            if pen > 0 and (not peak or pen > peak[-1][2]):
                peak.append((tick / case.dem_hz, i, pen))

    doc = simulate(case, capture=capture)
    return doc, dense, peak


def controls(case):
    return {
        "uncoupled": replace(case, drag=0.0, buoyancy=False),
        "nobreak": replace(case, strain=0.20),
        "refined": replace(case, fluid_hz=960),
        "spatial": replace(case, fluid_hz=960, across=10),
    }


def report(out, with_controls=False):
    """Verify the written cache before recording the digest of each artifact."""
    digests = {}

    def load(name):
        data = (out / (name + ".json")).read_bytes()
        digests[name] = hashlib.sha256(data).hexdigest()
        return json.loads(data)

    doc = load("coupled")
    checks = {
        "audit": audit(doc),
        "diagnostics": diagnostics(doc),
        "stats": doc["stats"],
        "restart": [restart(doc, i) for i in (0, 9, 11, 25, len(doc["frames"]) - 2)],
    }
    dense = {int(k): v for k, v in load("dense").items()}
    if replay(doc, dense) != load("replay"):
        raise ValueError("Rendered positions differ from physical source")
    if (out / "wall.json").is_file():
        checks["peak_liner"] = load("wall")[-1]
    if with_controls:
        checks["controls"] = {}
        for name in ("uncoupled", "nobreak", "refined", "spatial"):
            other = load(name)
            checks["controls"][name] = {
                "audit": audit(other),
                "comparison": compare(
                    doc if name != "spatial" else load("refined"), other
                ),
                "stats": other["stats"],
                "diagnostics": diagnostics(other),
            }
    checks["sha256"] = digests
    return checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--frames", type=int, default=49)
    p.add_argument("--dem-hz", type=int, default=HZ)
    p.add_argument("--wall-factor", type=float, default=1.0)
    p.add_argument("--contact-factor", type=float, default=1.0)
    p.add_argument("--controls", action="store_true")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    root = storage_root()
    if root and root / "projects" not in args.out.resolve().parents:
        p.error("Choose a project folder on the configured drive")
    if args.verify:
        checks = report(args.out, args.controls)
        if checks != json.loads((args.out / "report.json").read_bytes()):
            p.error("Cache digest or readback mismatch")
        print(json.dumps(checks["audit"], indent=2))
        return
    if args.frames < 45:
        p.error("Need 45 samples for the three assembly shots")
    case = Case(
        frames=args.frames,
        dem_hz=args.dem_hz,
        wall_factor=args.wall_factor,
        contact_factor=args.contact_factor,
    )
    args.out.mkdir(exist_ok=True, parents=True)
    names = ["coupled", "dense", "wall", "replay", "report"]
    if args.controls:
        names.extend(controls(case))
    if any((args.out / (name + ".json")).exists() for name in names):
        p.error("Existing experiment. Use --verify or a new directory")
    doc, dense, wall = record(case)
    for name, data in [
        ("coupled", doc),
        ("dense", dense),
        ("wall", wall),
        ("replay", replay(doc, dense)),
    ]:
        write(args.out / (name + ".json"), data)
    if args.controls:
        for name, other in controls(case).items():
            write(args.out / (name + ".json"), simulate(other))
    write(args.out / "report.json", report(args.out, args.controls))
    print(json.dumps(doc["stats"], indent=2))


if __name__ == "__main__":
    main()
