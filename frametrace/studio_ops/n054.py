"""Occlusion test against the signed workshop GLB, not a bounding-box proxy."""

from .n053 import *
import struct
from .v300 import dot, cross, sub

SPEC = spec(
    "逐帧遮挡与构图",
    "锁定独立讲解点，逐帧检查模型遮挡和出界。第 0 孔表示正面中心，结束帧 -1 表示到结尾。",
    num("id", "讲解孔号", 1, 0, 200, step=1),
    num("a", "起帧", 0, 0, 1439, step=1),
    num("b", "结束帧（含）", -1, -1, 1439, step=1),
    num("margin", "安全内距 %", 6, 0, 35),
    kind="cad",
)


def triangles(path):
    buf = path.read_bytes()
    n = struct.unpack_from("<I", buf, 12)[0]
    g = json.loads(buf[20 : 20 + n])

    def items(i, fmt):
        a = g["accessors"][i]
        v = g["bufferViews"][a["bufferView"]]
        off = n + 28 + v["byteOffset"]
        return list(struct.iter_unpack(fmt, buf[off : off + v["byteLength"]]))

    verts = [[v * 1000 for v in p] for p in items(0, "<3f")]
    for primitive in g["meshes"][0]["primitives"]:
        indices = iter(items(primitive["indices"], "<I"))
        for a, b, c in zip(indices, indices, indices):
            x = verts[a[0]]
            yield x, sub(verts[b[0]], x), sub(verts[c[0]], x)


def hit(eye, point, mesh):
    ray = sub(point, eye)
    for a, e1, e2 in mesh:
        h = cross(ray, e2)
        det = dot(e1, h)
        if abs(det) < 1e-9:
            continue
        s = sub(eye, a)
        u = dot(s, h) / det
        if not 0 <= u <= 1:
            continue
        q = cross(s, e1)
        v = dot(ray, q) / det
        if 0 <= v <= 1 - u and 0 < dot(e2, q) / det < 1 - 1e-6:
            return True
    return False


def audit(track, pt, mesh, d):
    a = whole(d["a"], 0, len(track) - 1)
    b = len(track) - 1 if d["b"] == -1 else whole(d["b"], a, len(track) - 1)
    m = real(d["margin"], 0, 35) / 100
    rows = []
    for f in track[a : b + 1]:
        note = ""
        try:
            uv = v300.project(f, pt)
            if not all(m <= x <= 1 - m for x in uv):
                note = "出安全区"
            elif f["eye"][2] <= pt[2] + 1e-4 and hit(f["eye"], pt, mesh):
                note = "模型遮挡"
        except ValueError:
            uv = None
            note = "目标在背后"
        rows.append(dict(frame=f["frame"], uv=uv, issue=note))
    return rows


def run(ctx, d):
    rig = latest(ctx, "n053")
    track = rig["rig"]["track"]
    mesh = v301.base(ctx, defaults(v301.SPEC), track)["mesh_sha256"]
    p = ctx.project.params
    pt = [0, 0, p["thickness"] / 2] if d["id"] == 0 else v300.anchor(p, d["id"])
    rows = audit(track, pt, list(triangles(ctx.root / "model.glb")), d)
    bad = [{"帧": r["frame"], "原因": r["issue"]} for r in rows if r["issue"]]
    doc = dict(
        rig=rig["sha256"],
        point=pt,
        feature=d["id"],
        mesh=mesh,
        trace=rows,
        clear=not bad,
    )
    dump(ctx, "focus.json", doc)
    return result(
        f"{len(rows)} 帧 · {len(bad)} 处告警",
        bad[:100],
        ["仅检查模型自身对指定点的遮挡，画面辨认仍需审阅"],
        **doc,
    )
