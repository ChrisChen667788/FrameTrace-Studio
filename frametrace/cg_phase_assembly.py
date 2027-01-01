"""Standalone rebinding of the three wet-mill shots, with CPU replay and pinned originals."""

import json
from math import isfinite

from . import cg_fluid as sph
from .cg_field import require
from .cg_field_samples import _unique
from .cg_fluid_audit import audit, config
from .cg_phase import FRICTION, PhaseLiquid
from .cg_refine import digest
from .fusion import LENGTH, SCALE, moment, sha
from .mill_3d import ZERO, _charge

GEOMETRY = ("static.bin", "drive.bin", "drum.bin", "shell.bin", "triangles.json")
FIRST, LAST = 481, 1200
CHANGED = {"particles", "flow", "water"}


def read(path):
    require(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= 64 * 1024**2,
        "Invalid assembly input",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def replay_combined(raw, proof):
    """Recompute sub-frame positions and pin every archived full state."""
    audit(raw)
    case = config(raw)
    require(
        proof["source_digest"] == digest(raw)
        and proof["schema"] == "frametrace.cg.phase.1"
        and proof["friction"] == FRICTION
        and proof["shells"] == 1
        and proof["calibrated"] is proof["signed_off"] is False
        and proof["simulation_updates"] == []
        and len(proof["frames"]) == case.frames,
        "Mismatched volume and rotating-wall study",
    )
    liquid = PhaseLiquid(case, FRICTION, 1)
    grains, bonds = _charge(case.seed)
    tick = 0
    frames = []
    ext = ZERO
    events = []
    factor = case.dem_hz // sph.HZ
    keys = {moment(f)[2] * factor for f in range(FIRST, LAST + 1)}
    dense = {}

    def capture(t, items):
        if t in keys:
            dense[t // factor] = [list(g.p) for g in items]

    capture(0, grains)
    for i, record in enumerate(proof["frames"]):
        if i:
            tick, ext, _ = sph.integrate(
                case, liquid, grains, bonds, tick, ext, events, capture
            )
        particles = [g.row(j) for j, g in enumerate(grains)]
        fluid = liquid.state()
        require(
            record["t"] == i / sph.FPS
            and record["fluid_digest"] == digest(fluid)
            and record["solid_digest"] == digest(particles)
            and record["broken"] == len(events)
            and record["lift_ns"] == liquid.lift
            and record["slip_loss_j"] == liquid.slip_loss
            and record["tangential_work_j"] == liquid.motor_work,
            "Replayed state mismatch",
        )
        frames.append(
            {"particles": particles, "fluid": fluid, "y": sph.surface(liquid)}
        )
    require(len(dense) == len(keys), "Incomplete DEM samples")
    return frames, dense


def binding_map(names=None, metres_per_unit=1.0):
    """Named adapters resolve logical animation slots without positional matching."""
    require(
        type(metres_per_unit) in (int, float) and metres_per_unit in (1.0, 0.01, 0.001),
        "Unsupported unit",
    )
    entries = {}

    def slot(name, kind, channel, start, ident=None):
        entries[name] = {
            "kind": kind,
            "channel": channel,
            "first": start,
            "last": LAST,
            "id": ident,
        }

    for i in range(54):
        slot(f"Grain {i:02}", "ore" if i < 48 else "steel", "location", FIRST, i)
    for i in range(32):
        slot(f"Flow {i:02}", "vector", "location+rotation_quaternion+scale", 961, i)
    slot("Surface 48x24", "fluid", "shape_keys", 961)
    aliases = names if names is not None else {}
    require(
        type(aliases) is dict and aliases.keys() <= entries.keys(), "Unknown channel"
    )
    targets = [aliases.get(k, k) for k in entries]
    require(
        all(
            type(t) is str
            and t
            and len(t.encode()) <= 63
            and t not in ("Mill.Drum", "Mill.Drive")
            for t in targets
        )
        and len(set(targets)) == len(entries),
        "Duplicate or invalid destination",
    )
    return {
        "metres_per_unit": metres_per_unit,
        "scene_units_per_metre": 1 / metres_per_unit,
        "origin_m": [0, 0, 3.35],
        "source_axes": "zxy",
        "display_scale": SCALE,
        "objects": {
            k: v | {"target": t}
            for (k, v), t in zip(entries.items(), targets, strict=True)
        },
    }


def splice(original, patch):
    require(
        len(original) == LENGTH and len(patch) == LAST - FIRST + 1, "Wrong shot count"
    )
    result = list(original)
    for f, row in enumerate(original, 1):
        require(row["frame"] == f and row["tick"] == moment(f)[2], "Bad camera clock")
    for f, row in enumerate(patch, FIRST):
        require(
            set(row) == CHANGED | {"frame"} and row["frame"] == f,
            "Patch outside allowed channels",
        )
        old = original[f - 1]
        for key, count, width in (
            ("particles", 54, 4),
            ("flow", 32 if f >= 961 else 0, 6),
            ("water", 1152 if f >= 961 else 0, 3),
        ):
            require(
                len(row[key]) == count
                and all(
                    len(item) == width
                    and all(type(v) in (int, float) and isfinite(v) for v in item)
                    for item in row[key]
                ),
                "Bad channel shape",
            )
        require(
            all(
                a[3] == b[3] and a[3] > 0
                for a, b in zip(row["particles"], old["particles"], strict=True)
            ),
            "Particle radius drift",
        )
        result[f - 1] = old | row
    return result


def seal(root, trial, original, patch, bindings, source_blend):
    preview = root / "work" / "preview"
    assembly = splice(original, patch)
    return {
        "schema": "frametrace.cg.phase.assembly.1",
        "first": FIRST,
        "last": LAST,
        "trial_digest": digest(trial),
        "source_sha256": sha(root / "physics/input.json"),
        "ticks_sha256": sha(root / "physics/ticks.json"),
        "old_map_sha256": sha(preview / "frames.json"),
        "source_blend_sha256": sha(source_blend),
        "geometry": {name: sha(preview / name) for name in GEOMETRY},
        "preserved": {
            f"{a}-{b}": digest(assembly[a - 1 : b])
            for a, b in ((1, 240), (241, 480), (1201, 1440))
        },
        "camera_and_drivetrain": digest(
            [{k: v for k, v in row.items() if k not in CHANGED} for row in assembly]
        ),
        "map_digest": digest(assembly),
        "binding": bindings,
        "signed_off": False,
        "calibrated": False,
    }
