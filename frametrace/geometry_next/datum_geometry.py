"""Read actual paired FrameTrace analytic STEP and indexed preview geometry, in mm."""

import hashlib
import math
import struct

from .. import cad
from ..production import digest, need
from ..studio_ops import n034, n035, x204, x205
from .bodies import solids

DXF = "DXF 签认件"
TREE = "参数树零件"
FIELDS = ("x", "y", "d", "z", "depth")


def _profile_index(point, outline, tolerance):
    hits = [i for i, p in enumerate(outline) if math.dist(p, point) <= tolerance]
    need(len(hits) == 1, "轮廓基准点不匹配或无法唯一定位，请核对镜像和缩放")
    return hits[0]


def _verify_step_sides(shape, outline):
    """Check edge incidence as well as corner coordinates on the STEP extrusion."""
    from OCP.TopAbs import TopAbs_VERTEX

    from .. import cad_kernel as k

    sides = []
    for face, surface in k._faces(shape):
        if (
            surface.GetType() != k.GeomAbs_Plane
            or abs(surface.Plane().Axis().Direction().Z()) > 1e-9
        ):
            continue
        corners = set()
        exp = k.TopExp_Explorer(face, TopAbs_VERTEX)
        while exp.More():
            point = k.BRep_Tool.Pnt_s(k.TopoDS.Vertex(exp.Current())).Coord()
            corners.add(_profile_index(point[:2], outline, 1e-6))
            exp.Next()
        sides.append(frozenset(corners))
    expected = {frozenset((i, (i + 1) % len(outline))) for i in range(len(outline))}
    need(
        len(sides) == len(outline) and set(sides) == expected, "STEP 轮廓边与签认图不符"
    )
    return expected


def _verify_mesh_sides(points, ids, outline, sides, tolerance):
    # X203's only external walls are the extruded straight segments of the drawing.
    labels = {i: _profile_index(points[i][:2], outline, tolerance) for i in set(ids)}
    seen = set()
    for start in range(0, len(ids), 3):
        edge = frozenset(labels[i] for i in ids[start : start + 3])
        need(edge in sides, "GLB 轮廓边与 STEP 不一致")
        seen.add(edge)
    need(seen == sides, "GLB 缺少轮廓侧壁")


def _step(path, model, bounds, cached):
    """Re-open the B-rep, not the measurements stored in the previous report."""
    from .. import cad_kernel as k

    with cad._LOCK:
        shapes = solids(path)
        need(len(shapes) == 1, "仅支持一件已签认的独立实体")
        need(
            all(
                s.GetType() in (k.GeomAbs_Plane, k.GeomAbs_Cylinder)
                for _, s in k._faces(shapes[0])
            ),
            "STEP 有未支持的曲面",
        )
        sides = (
            _verify_step_sides(shapes[0], model["outline"])
            if "outline" in model
            else set()
        )
        actual, box = n035.measured(path)
    rows, _, ok = n035.inspect(
        {"features": model["features"], "bounds": bounds}, actual, box, 0.0001
    )
    need(ok, "STEP 与当前参数或图纸不一致，请核对镜像及基准")
    need(
        len(cached) == len(rows)
        and all(
            r["id"] == old["id"]
            and r["internal"] == old["internal"]
            and all(abs(r[key] - old[key]) < 1e-7 for key in FIELDS)
            for r, old in zip(rows, cached, strict=True)
        ),
        "STEP 与本次修订的孔位回读不一致",
    )
    return rows, box, sides


def _arrays(raw):
    """Accept the packed static subset emitted by cad_kernel.write_mesh only."""
    g, b = n034.read_glb(raw)
    text_length = struct.unpack_from("<I", raw, 12)[0]
    need(
        struct.unpack_from("<I", raw, 20 + text_length)[0] == len(b),
        "GLB 二进制段长度有误",
    )
    need(
        g["asset"] == {"version": "2.0", "generator": "FrameTrace CAD"}
        and g["scene"] == 0
        and g["scenes"] == [{"nodes": [0]}]
        and len(g["nodes"]) == 1
        and g["nodes"][0]["mesh"] == 0
        and set(g["nodes"][0]) <= {"mesh", "name"}
        and len(g["meshes"]) == 1
        and set(g["meshes"][0]) == {"primitives"}
        and not {
            "animations",
            "skins",
            "extensions",
            "extensionsUsed",
            "extensionsRequired",
        }
        & g.keys(),
        "只接受无场景变换的本机静态 GLB",
    )
    primitives = g["meshes"][0]["primitives"]
    need(
        2 <= len(primitives) <= 3
        and len(g["bufferViews"]) == len(g["accessors"]) == 2 + len(primitives),
        "GLB 几何分段有误",
    )
    offset = 0

    def array(i):
        nonlocal offset
        a, v = g["accessors"][i], g["bufferViews"][i]
        fmt, typ, component, target = (
            ("<3f", "VEC3", 5126, 34962) if i < 2 else ("<I", "SCALAR", 5125, 34963)
        )
        length = a["count"]
        need(type(length) is int and length > 0, "GLB 数据计数无效")
        size = length * struct.calcsize(fmt)
        expected = {
            "bufferView": i,
            "componentType": component,
            "type": typ,
            "count": length,
        }
        if not i:
            expected.update(min=a["min"], max=a["max"])
        need(
            a == expected
            and v
            == {"buffer": 0, "byteOffset": offset, "byteLength": size, "target": target}
            and offset + size <= len(b),
            "GLB 顶点或索引布局不符",
        )
        offset += size
        return list(struct.iter_unpack(fmt, b[offset - size : offset]))

    points, normals = array(0), array(1)
    need(
        len(points) == len(normals)
        and all(math.isfinite(x) for p in points for x in p)
        and all(math.isclose(math.hypot(*n), 1, abs_tol=1e-5) for n in normals),
        "GLB 坐标或法线无效",
    )
    slots = {}
    seen = set()
    for i, primitive in enumerate(primitives, 2):
        slot = primitive["material"]
        need(
            type(slot) is int
            and slot in (0, 1, 2)
            and slot not in slots
            and primitive
            == {
                "attributes": {"POSITION": 0, "NORMAL": 1},
                "indices": i,
                "material": slot,
            },
            "GLB 基元或坐标映射不符",
        )
        ids = [idx for (idx,) in array(i)]
        need(len(ids) % 3 == 0 and max(ids) < len(points), "GLB 三角索引越界")
        seen.update(ids)
        slots[slot] = ids
    need(
        len(seen) == len(points) and offset == len(b) and 0 in slots,
        "GLB 包含未索引数据",
    )
    box = [op(axis) for op in (min, max) for axis in zip(*points)]
    declared = g["accessors"][0]
    need(
        all(
            math.isclose(x, y, rel_tol=1.5e-7, abs_tol=1e-9)
            for x, y in zip(box, declared["min"] + declared["max"], strict=True)
        ),
        "GLB 声明边界与实际坐标不符",
    )
    return (
        [tuple(x * 1000 for x in p) for p in points],
        normals,
        slots,
        [x * 1000 for x in box],
    )


def _directions(points, normals, slots):
    # A reflection of positions alone reverses the signed winding even on symmetric parts.
    signed = []
    for indices in slots.values():
        for n in range(0, len(indices), 3):
            face = indices[n : n + 3]
            a, b, c = (points[j] for j in face)
            u, v = ([x - y for x, y in zip(p, a)] for p in (b, c))
            normal = [u[i - 2] * v[i - 1] - u[i - 1] * v[i - 2] for i in range(3)]
            signed.append(sum(x * (y - z) for x, y, z in zip(normal, a, points[0])))
            need(
                all(sum(x * y for x, y in zip(normal, normals[j])) > 0 for j in face),
                "三角面朝向与法线相反，请核对镜像",
            )
    need(math.fsum(signed) > 0, "GLB 面方向整体反转，请核对镜像")


def _fit(rows, points, slots, eps):
    """Use STEP for identity only. Fit ring coordinates and heights from the indexed sides."""
    walls = {
        slot: sorted({points[i] for i in indices})
        for slot, indices in slots.items()
        if slot
    }
    for feature in rows:
        low = feature["z"]
        levels = []
        for z in (low, low + feature["depth"]):
            ring = [
                list(p)
                for p in walls.get(2 if feature["internal"] else 1, ())
                if abs(p[2] - z) <= eps
                and abs(
                    math.hypot(p[0] - feature["x"], p[1] - feature["y"])
                    - feature["d"] / 2
                )
                <= eps
            ]
            need(len(ring) >= 8, "圆柱端环不完整")
            levels.append(x205.ring(ring))
        bottom, top = levels
        yield {
            **{k: (bottom[k] + top[k]) / 2 for k in ("x", "y", "d")},
            "z": bottom["z"],
            "depth": top["z"] - bottom["z"],
            "axis_offset": math.dist((top["x"], top["y"]), (bottom["x"], bottom["y"])),
        }


def inspect_pair(ctx, source: str):
    """Resolve the current X204 source pair. No tolerance judgement or manufacturing sign-off."""
    need(source in (DXF, TREE), "请使用 DXF 签认件或参数树零件")
    model, cached, step_hash, mesh_hash, path = x204.subject(ctx, source)
    step_path = (
        ctx.file("x203", "profile.step")
        if source == DXF
        else ctx.file("n034", "part.step")
    )
    if source == DXF:
        xs, ys = zip(*model["outline"])
        bounds = [min(xs), min(ys), 0, max(xs), max(ys), model["header"]["thickness"]]
    else:
        bounds = model["bounds"]
    rows, step_box, sides = _step(step_path, model, bounds, cached)
    raw = path.read_bytes()
    need(
        digest(step_path) == step_hash and hashlib.sha256(raw).hexdigest() == mesh_hash,
        "回读期间工程件发生变化",
    )
    try:
        points, normals, slots, mesh_box = _arrays(raw)
        _directions(points, normals, slots)
        _, _, audit = x204.triangles(raw, rows)
        if sides:
            _verify_mesh_sides(
                points, slots[1], model["outline"], sides, audit["eps_mm"]
            )
        fitted = list(_fit(rows, points, slots, audit["eps_mm"]))
    except (
        IndexError,
        KeyError,
        TypeError,
        struct.error,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("轻量网格结构无效") from exc
    checks = []

    def add(name, nominal, step, mesh):
        need(all(math.isfinite(x) for x in (nominal, step, mesh)), "非有限几何读数")
        checks.append(
            {"name": name, "nominal_mm": nominal, "step_mm": step, "mesh_mm": mesh}
        )

    for i, axis in enumerate("xyz"):
        for idx, end in ((i, "min"), (i + 3, "max")):
            add(f"bounds.{axis}.{end}", bounds[idx], step_box[idx], mesh_box[idx])
        add(f"span.{axis}", *(b[i + 3] - b[i] for b in (bounds, step_box, mesh_box)))
    for feature, measured, mesh in zip(model["features"], rows, fitted, strict=True):
        name = feature["id"]
        for key in FIELDS:
            add(f"{name}.{key}", feature[key], measured[key], mesh[key])
        add(
            f"{name}.axis_offset",
            0.0,
            measured["tilt"] * measured["depth"],
            mesh["axis_offset"],
        )
    return {
        "source": source,
        "step_sha256": step_hash,
        "mesh_sha256": mesh_hash,
        "step_bounds_mm": step_box,
        "mesh_bounds_mm": mesh_box,
        "checks": checks,
        "outline_edges_checked": len(sides),
        "manufacturing_approved": False,
    }
