"""Blender 5.3 assembly study. Run only with the verified mill master and trusted caches."""

import json
import math
import sys
from contextlib import ExitStack
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.fusion import (
    LENGTH,
    NAMES,
    SCALE,
    angle,
    moment,
    particle_types,
    sha,
    validate_pair,
    world,
)

CENTER = (0, 0, 3.35)


def flatten(matrix):
    return [v for row in matrix for v in row]


def matrix(pivot, theta):
    p = Matrix.Translation(pivot)
    return p @ Matrix.Rotation(theta, 4, "X") @ p.inverted()


def camera(k, u, points):
    # Right-handed X shaft, +Y service aisle. f/stop and look target are per take.
    j = 0.32 * u + 0.68 * u * u * (3 - 2 * u)
    if k == 0:
        return (5.2 - 7.5 * j, 17.5 - 3.6 * j, 4.3 + 2 * j), (0, 0.8, 3.52), 40, 3.4
    if k == 1:
        j = 0.2 + 0.8 * j
        return (
            (10.4 - 4.85 * j, 8.9 + 0.65 * j, 4.1 + 1.8 * j),
            (5.55 - 2.79 * j, 2.7 - 1.2 * j, 2.64 + 0.78 * j),
            43 + 5 * j,
            4.2,
        )
    if k == 2:
        return (
            (1.8 - 2.1 * j, 7.46 - 3.7 * j, 8.45 - 2.94 * j),
            (0, 0.0, 3.32 - 1.03 * j),
            39 + 6 * j,
            6.3,
        )
    if k == 3:
        c = sum((Vector(t[:3]) for t in points[24:28]), Vector()) * 0.25
        return (
            c + Vector((-1.02 + 0.52 * j, 2.49 - 0.29 * j, 0.57 + 1.45 * j)),
            c,
            49 + 13 * j,
            6.4,
        )
    if k == 4:
        return (
            (-1.45 + 2.99 * j, 4.8 - 0.74 * j, 5.83 + 0.73 * j),
            (0, 0.47 + 0.25 * j, 2.19),
            51,
            6.3,
        )
    return (
        (-4.0 - 5.5 * j, 12.84 + 4.45 * j, 5.4 + 2.4 * j),
        (-0.30, 0.74, 3.39),
        42 - 5 * j,
        3.6,
    )


def rows(sc, root):
    path = root / "physics/input.json"
    dense = json.loads((root / "physics/ticks.json").read_bytes())
    if dense["source"] != sha(path):
        raise ValueError("DEM cache changed")
    sim = json.loads(path.read_bytes())
    water = json.loads((root / "physics/surface.json").read_bytes())
    validate_pair(sha(path), dense, water)
    particle_types(sim)
    drive = sc.objects["Mill.Drive"].matrix_world.translation.copy()
    for f in range(1, LENGTH + 1):
        k, u, t = moment(f)
        p = []
        h = []
        flow = []
        if t is not None:
            p = [
                [*world(*v), r * SCALE]
                for v, r in zip(dense["positions"][str(t)], dense["radii"], strict=True)
            ]
            i, sub = divmod(t, 160)
            if k == 4:
                a, b = (water["frames"][j]["y"] for j in (i, i + 1))
                for z, depth in enumerate(water["z"]):
                    for x, pos in enumerate(water["x"]):
                        h.append(
                            world(pos, a[z][x] + (b[z][x] - a[z][x]) * sub / 160, depth)
                        )
                for m in range(32):
                    ind = (m * 113 + 51) % 400
                    q, r = (sim["frames"][j]["fluid"][ind] for j in (i, i + 1))
                    vx, vy, vz = (q[l] + (r[l] - q[l]) * sub / 160 for l in (3, 4, 5))
                    scale = min(405.0, 0.47 / max(1.0e-9, math.hypot(vx, vy, vz)))
                    flow.append([*world(*q[:3]), vz * scale, vx * scale, vy * scale])
        eye, target, lens, stop = camera(k, u, p)
        direction = Vector(target) - Vector(eye)
        cam = Matrix.LocRotScale(eye, direction.to_track_quat("-Z", "Y"), None)
        yaw = angle(f)
        yield {
            "frame": f,
            "view": NAMES[k],
            "tick": t,
            "camera": flatten(cam),
            "lens": lens,
            "fstop": stop,
            "distance": direction.length,
            "target": list(target),
            "drum": flatten(matrix(CENTER, yaw)),
            "drive": flatten(matrix(drive, -yaw * 164 / 23)),
            "cut": bool(p),
            "particles": p,
            "water": h,
            "flow": flow,
        }


def colour(mat):
    if mat is None:
        return [0.24, 0.24, 0.24, 0.08, 0.6]
    rgb = list(mat.diffuse_color[:3])
    metal = mat.metallic
    rough = mat.roughness
    if mat.node_tree:
        bs = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bs:
            s = bs.inputs["Base Color"]
            if not s.is_linked or sum(rgb) > 2.1:
                rgb = list(s.default_value[:3])
            metal = bs.inputs["Metallic"].default_value
            rough = bs.inputs["Roughness"].default_value
    palette = {
        "筒体": (0.35, 0.365, 0.35),
        "端环": (0.4, 0.082, 0.032),
        "护板": (0.153, 0.213, 0.21),
        "安全黄": (0.81, 0.40, 0.028),
        "电机": (0.53, 0.49, 0.39),
        "衬板": (0.16, 0.199, 0.223),
        "铸件": (0.27, 0.29, 0.32),
        "机加工钢": (0.47, 0.53, 0.59),
        "灌浆": (0.25, 0.27, 0.28),
        "湿矿浆": (0.16, 0.13, 0.08),
        "机架": (0.08, 0.131, 0.162),
        "棚地": (0.12, 0.16, 0.19),
        "轴承": (0.11, 0.19, 0.22),
        "剖切": (0.75, 0.31, 0.075),
        "磨球": (0.49, 0.61, 0.69),
    }
    for key, tint in palette.items():
        if mat.name.startswith(key):
            rgb = tint
            break
    return [*rgb, metal, max(0.1, rough)]


def geometry(sc, target):
    sc.frame_set(1)
    dg = bpy.context.evaluated_depsgraph_get()
    with ExitStack() as stack:
        group = {
            x: stack.enter_context((target / (x + ".bin")).open("xb"))
            for x in ("shell", "static", "drum", "drive")
        }
        counts = dict.fromkeys(group, 0)
        for o in sc.objects:
            if o.type not in {"MESH", "CURVE"} or o.hide_render or not o.visible_camera:
                continue
            if any(
                c.hide_render or c.name.startswith(("09 ", "20 "))
                for c in o.users_collection
            ):
                continue
            if any("Suspended dust" in a.name for a in o.material_slots):
                continue
            key = "static"
            if o.parent and o.parent.name == "Mill.Drive":
                key = "drive"
            if o.parent and o.parent.name == "Mill.Drum":
                key = (
                    "shell"
                    if o.name.startswith(
                        (
                            "筒壁",
                            "端盖铸造加强肋",
                            "中段法兰",
                            "拼接法兰",
                            "筒体名义",
                            "筒衬",
                        )
                    )
                    else "drum"
                )
            ev = o.evaluated_get(dg)
            mesh = ev.to_mesh()
            if not mesh:
                continue
            try:
                mesh.calc_loop_triangles()
                n = len(mesh.loop_triangles)
                if not n:
                    continue
                v = np.empty((len(mesh.vertices), 3), "f")
                mesh.vertices.foreach_get("co", v.ravel())
                normal = np.empty((len(mesh.loops), 3), "f")
                mesh.corner_normals.foreach_get("vector", normal.ravel())
                tri = np.empty(n * 3, np.int32)
                mesh.loop_triangles.foreach_get("vertices", tri)
                loops = np.empty_like(tri)
                mesh.loop_triangles.foreach_get("loops", loops)
                matid = np.empty(n, np.int32)
                mesh.loop_triangles.foreach_get("material_index", matid)
                palette = np.array(
                    [colour(slot.material) for slot in ev.material_slots]
                    or [colour(None)],
                    dtype="f",
                )
                basis = np.asarray(ev.matrix_world, dtype="f")
                buf = np.empty((n * 3, 11), "<f4")
                buf[:, :3] = v[tri] @ basis[:3, :3].T + basis[:3, 3]
                normal = normal[loops] @ np.linalg.pinv(basis[:3, :3])
                buf[:, 3:6] = normal / np.maximum(
                    1e-9, np.linalg.norm(normal, axis=1, keepdims=True)
                )
                buf[:, 6:] = np.repeat(
                    palette[matid.clip(0, len(palette) - 1)], 3, axis=0
                )
                if not np.isfinite(buf).all():
                    raise ValueError(o.name)
                buf.tofile(group[key])
                counts[key] += n
            finally:
                ev.to_mesh_clear()
    print("TRIANGLES", counts, flush=True)
    (target / "triangles.json").write_text(json.dumps(counts))


def export(sc, root):
    out = root / "work/preview"
    if any(out.iterdir()):
        raise FileExistsError("export needs an empty preview directory")
    sc.frame_set(1)
    sequence = list(rows(sc, root))
    geometry(sc, out)
    with (out / "frames.json").open("x") as file:
        json.dump(sequence, file, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    root = Path(sys.argv[-1])
    export(bpy.context.scene, root)
