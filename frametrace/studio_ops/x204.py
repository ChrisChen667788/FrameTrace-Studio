from ..production import *

"""Audits the actual indexed triangles and one-to-one STEP sidewalls."""
import struct
from collections import Counter
from .n034 import read_glb, write_glb
from .n036 import checked
from .n017 import previous
from .x203 import source

SPEC = spec(
    "实体与轻量网格逐孔核对",
    "核对两层孔环、轴肩、三角闭合、方向及弦高。红色为不可量测孔壁，橙色为其他侧壁。整个 GLB 仅供展示。",
    option("source", "来源", "DXF 签认件", "参数树零件"),
    kind="cad",
)


def subject(ctx, choice):
    if choice == "DXF 签认件":
        r, b = source(ctx)
        a = previous(ctx, "x203")
        need(a["approval"] == b["id"], "请重建签认件")
        step, mesh, rows, op, k = (
            a["report"]["step_sha256"],
            a["mesh_sha256"],
            a["measurements"],
            "x203",
            "profile",
        )
    else:
        r, a, b = checked(ctx)
        step, mesh, rows, op, k = (
            b["step"],
            a["mesh"],
            b["measurements"],
            "n034",
            "part",
        )
    glb = ctx.file(op, k + ".glb")
    need(
        digest(ctx.file(op, k + ".step")) == step and digest(glb) == mesh,
        "工程件内容变化",
    )
    return r, rows, step, mesh, glb


def triangles(raw, rows):
    g, b = read_glb(raw)
    need(
        len(g["nodes"]) == len(g["meshes"]) == 1
        and set(g["nodes"][0]) <= set(("mesh", "name")),
        "不能带外部场景变换",
    )

    def vector(index, fmt, ty):
        a = g["accessors"][index]
        v = g["bufferViews"][a["bufferView"]]
        start = v["byteOffset"]
        need(
            a["componentType"] == ty
            and v["byteLength"] == struct.calcsize(fmt) * a["count"],
            "索引格式不一致",
        )
        return list(struct.iter_unpack(fmt, b[start : start + v["byteLength"]]))

    points = [tuple(c * 1000 for c in xyz) for xyz in vector(0, "<3f", 5126)]
    eps = max(0.00001, max(abs(x) for p in points for x in p) * 1.3e-7)
    groups = {u["id"]: [] for u in rows}
    edges = Counter()
    oriented = Counter()
    for prim in g["meshes"][0]["primitives"]:
        need(prim["attributes"]["POSITION"] == 0, "存在额外坐标系")
        ids = [i for (i,) in vector(prim["indices"], "<I", 5125)]
        need(len(ids) % 3 == 0 and max(ids) < len(points), "三角索引错误")
        for i in range(0, len(ids), 3):
            t = [points[j] for j in ids[i : i + 3]]
            for a, z in zip(t, t[1:] + t[:1]):
                a, z = [tuple(round(c, 7) for c in p) for p in (a, z)]
                need(a != z, "退化边")
                edges[tuple(sorted([a, z]))] += 1
                oriented[(a, z)] += 1
            if prim["material"] == 0:
                continue
            hits = []
            for u in rows:
                if (prim["material"] == 2) != u["internal"]:
                    continue
                if all(
                    abs(math.hypot(x - u["x"], y - u["y"]) - u["d"] / 2) <= eps
                    and u["z"] - eps <= z <= u["z"] + u["depth"] + eps
                    for x, y, z in t
                ):
                    hits.append(u)
            need(len(hits) <= 1 and (hits or prim["material"] != 2), "侧壁未唯一匹配")
            if hits:
                groups[hits[0]["id"]].append(t)
    need(
        all(v == 2 for v in edges.values())
        and all(oriented[(a, z)] == oriented[(z, a)] == 1 for a, z in edges),
        "网格不闭合或面绕序相反",
    )
    results = []
    for u in rows:
        faces = groups[u["id"]]
        sizes = []
        worst = 0
        for level in (u["z"], u["z"] + u["depth"]):
            ring = set()
            for t in faces:
                for x, y, z in t:
                    if abs(z - level) <= eps:
                        ring.add((round(x, 7), round(y, 7)))
            sizes.append(len(ring))
            need(len(ring) >= 8, "特征无完整双环 " + u["id"])
            angles = sorted(math.atan2(y - u["y"], x - u["x"]) for x, y in ring)
            gap = max(
                b - a for a, b in zip(angles, angles[1:] + [angles[0] + 2 * math.pi])
            )
            worst = max(worst, u["d"] / 2 * (1 - math.cos(gap / 2)))
        need(worst <= 0.021, "孔环剖分超出展示精度")
        results.append(
            dict(
                id=u["id"],
                rings=sizes,
                faces=len(faces),
                sag_mm=worst,
                material="red" if u["internal"] else "orange",
            )
        )
    for i, c in enumerate(
        ([0.45, 0.52, 0.65, 1], [1, 0.45, 0.04, 1], [0.91, 0.03, 0.06, 1])
    ):
        g["materials"][i]["pbrMetallicRoughness"]["baseColorFactor"] = c
        g["materials"][i]["extras"] = dict(measurable=False, nominal_deflection_mm=0.02)
    return g, b, dict(edges=len(edges), features=results, eps_mm=eps)


def run(ctx, d):
    r, rows, step, mesh, path = subject(ctx, d["source"])
    g, b, a = triangles(path.read_bytes(), rows)
    write_glb(ctx.out / "display-only.glb", g, b)
    out = dict(step=step, mesh=mesh, **a, manufacturing_approved=False)
    dump(ctx, "mesh-check.json", out)
    return result(
        f"{a['edges']} 条闭合边 · {len(rows)} 个特征双环已核对",
        [
            dict(特征=f["id"], 侧面三角=f["faces"], 最大弦高_mm=f["sag_mm"])
            for f in a["features"]
        ],
        **out,
    )
