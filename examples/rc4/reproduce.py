"""Recompute the RC4 demo data and build the offline defect comparator.

Use a source checkout and an unused output directory. No media downloads, DCC
processes, customer geometry, or model services are involved.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import shutil
import subprocess
import tempfile
from math import cos, pi, sin
from pathlib import Path

from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from PIL import Image

from frametrace import cg_precision_stage as geom
from frametrace import cg_precision_stage_motion as motion
from frametrace.cad_kernel import _cyl
from frametrace.cg_coupling_stage_solver import Constrained
from frametrace.cg_dynamics_next_wet import FRICTION, restore_trial
from frametrace.cg_fluid import Case, integrate, simulate
from frametrace.cg_render import digest
from frametrace.storage_profile import storage_root


def dump(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, allow_nan=False)


def mill(out):
    # Restart at interval 4. The base and replay share the same solid clock.
    case = Case(frames=9, dem_hz=15360, wall_factor=6, contact_factor=6)
    raw = simulate(case)
    fluid, parts, bonds, case = restore_trial(
        raw, 4, 1920, FRICTION, 1, water_factory=Constrained
    )
    tick = 4 * (case.dem_hz // 24)
    impulse = (0, 0, 0)
    events, trace = [], []
    interval = case.dem_hz // case.fluid_hz

    def capture(i, items):
        if i % interval == 0:
            trace.append(
                {
                    "t": i / case.dem_hz,
                    "solid": [[*p.p, p.r] for p in items],
                    "water": fluid.p.copy(),
                    "events": len(events),
                }
            )

    capture(tick, parts)
    for _ in range(4):
        tick, impulse, _ = integrate(
            case, fluid, parts, bonds, tick, impulse, events, capture=capture
        )
    if (len(trace), len(fluid.p), len(parts), len(events)) != (321, 240, 54, 29):
        raise ValueError("Mill simulation outside recorded test range")
    dump(out / "spin.json", {"trace": trace, "events": events})
    print("SPH / DEM:", len(trace), "samples,", len(events), "broken bonds")


def step_roundtrip(shape, path):
    step = STEPControl_Writer()
    if (
        step.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone
        or step.Write(str(path)) != IFSelect_RetDone
    ):
        raise ValueError("STEP export failed")
    return geom.read_step(path)[0]


def gauge(out):
    plate = _cyl(0, 0, -11, 75, 22)
    holes = [(0, 0, 33)] + [
        (57 * cos(i * pi / 4), 57 * sin(i * pi / 4), 8) for i in range(8)
    ]
    for x, y, r in holes:
        plate = geom.op(geom.BRepAlgoAPI_Cut, plate, _cyl(x, y, -14, r, 28))
    plate = step_roundtrip(plate, out / "ring.step")
    plug = step_roundtrip(_cyl(0, 0, -18, 23, 44), out / "plug.step")
    # Constant-speed contact search independent of the sampled output.
    limit = motion.stroke(plate, plug, (20, 0, 0))
    frames = []
    for i in range(97):
        t = i / 96
        dx = 20 * t
        pair = geom.joint(plate, geom.pose(plug, (dx, 0, 0)))
        frames.append(
            {
                "t": t,
                "offset": dx,
                "gap": pair["gap_mm"],
                "volume": pair["overlap_mm3"],
                "state": pair["state"],
            }
        )
    if (
        abs(limit["time_s"] - 0.5) > 1e-5
        or frames[48]["state"] != "contact"
        or frames[49]["state"] != "overlap"
    ):
        raise ValueError("Unexpected gauge contact")
    if abs(frames[-1]["volume"] - 8089.18272) > 0.01:
        raise ValueError("Unexpected overlap volume")
    dump(out / "stroke.json", {"frames": frames, "limit": limit, "holes": holes})
    print(
        f"STEP: first contact {limit['time_s']:.3f} s, final overlap {frames[-1]['volume']:.3f} mm³"
    )


def picture(image):
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return "data:image/png;base64," + base64.b64encode(encoded.getvalue()).decode(
        "ascii"
    )


def fixture(out):
    # The CPU shader uses the same cylinder dimensions as gauge(). It draws a
    # fixed pose with 4 mm offset. It never supplies a metrology measurement.
    compiler = shutil.which("c++")
    if not compiler:
        raise RuntimeError("Install a C++17 compiler or use --numbers-only")
    with tempfile.TemporaryDirectory(dir=out) as temp:
        exe = Path(temp) / "plate"
        src = Path(__file__).resolve().with_name("plate.cpp")
        subprocess.run(
            [compiler, "-std=c++17", "-O3", "-ffast-math", src, "-o", exe],
            check=True,
            timeout=120,
        )
        return subprocess.run(
            [exe], check=True, stdout=subprocess.PIPE, timeout=120
        ).stdout


def comparison(out):
    import numpy as np

    from frametrace import cg_finishing_stage as surface
    from frametrace import cg_finishing_stage_qc as qc
    from tools import cg_stage_room

    w, h = 3840, 2160
    blob = fixture(out)
    if len(blob) != 4 * w * h:
        raise ValueError("Incomplete fixture image")
    high = np.frombuffer(blob[: 3 * w * h], dtype="u1").reshape((h, w, 3))
    codes = np.frombuffer(blob[3 * w * h :], dtype="u1").reshape((h, w))[::2, ::2]
    ref = Image.fromarray(high).resize((1920, 1080), Image.Resampling.LANCZOS)
    original = ref.resize((1280, 720), Image.Resampling.LANCZOS)
    raw = ref.resize((640, 360), Image.Resampling.LANCZOS)
    # Static synthetic image, so no optical flow or physical depth is inferred.
    labels = np.array([0, 2, 2, 3])[codes[1::3, 1::3]]
    layer = surface.Surface(np.full(labels.shape, 4.0), labels)
    ident = np.eye(4).ravel().tolist()
    records = []
    for idx in (0, 1):
        arr = np.array(ref)
        if idx == 0:
            mask = (codes == 1) | (codes == 2)
            arr[mask] = (arr[mask] * 0.21).astype("u1")
        now = Image.fromarray(arr)
        current = now.resize((640, 360), Image.Resampling.LANCZOS)
        pair = [
            {
                "frame": n + idx * 2,
                "view": "floor",
                "camera": ident,
                "lens": 36,
                "drum": ident,
                "drive": ident,
            }
            for n in (1, 2)
        ]
        result, heat, warped = qc.diagnose(
            pair,
            [layer, layer],
            [np.asarray(raw), np.asarray(current)],
            [np.asarray(raw)] * 2,
        )
        result["state"] = qc.decision(result)
        dump(out / f"qa{idx}.json", result)
        images = {
            "previous": original,
            "current": now.resize((1280, 720)),
            "warped": Image.fromarray(warped),
            "cold_a": raw,
            "cold_b": raw,
            "heat": Image.fromarray(heat),
        }
        records.append({**result, "images": {k: picture(v) for k, v in images.items()}})
        print(
            "QC:",
            result["state"],
            result["groups"]["shell"]["tracked"],
            "tracked pixels",
        )
        if idx == 0:
            ref.save(out / "sample.png")
            now.save(out / "defect.png")
            images["heat"].save(out / "heat.png")
    if [r["state"] for r in records] != ["inspect", "no_trigger"]:
        raise ValueError("Unexpected response to the injected fault or control")
    data = {
        "example": "flange",
        "pin": digest(records),
        "pairs": records,
        "prefix": 4,
        "signed_off": False,
        "other": {},
    }
    (out / "demo.html").write_text(cg_stage_room.html(data), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--numbers-only", action="store_true", help="Skip the CPU image comparison"
    )
    args = parser.parse_args()
    folder = args.output.resolve()
    root = storage_root()
    if root and root / "projects" not in folder.parents:
        parser.error(
            "Output needs a new directory within the configured projects volume"
        )
    folder.mkdir(mode=0o700)
    mill(folder)
    gauge(folder)
    if not args.numbers_only:
        comparison(folder)
