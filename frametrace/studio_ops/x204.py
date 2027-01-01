"""Audits the actual indexed triangles and one-to-one STEP sidewalls."""

import hashlib
import json
import math
import struct
from collections import Counter

from ..geometry_next import winding
from ..production import digest, dump, need, num, option, real, result, spec, upload
from .n017 import previous
from .n034 import read_glb, write_glb
from .n036 import checked
from .x203 import source

WINDING = "三角网格纠向 · JSON"
ONLY_WINDING = {"key": "source", "value": WINDING}
SPEC = spec(
    "实体与轻量网格逐孔核对 · 闭壳纠向",
    "核对两层孔环、轴肩、三角闭合、方向及弦高。红色为不可量测孔壁，橙色为其他侧壁。GLB 仅供展示。网格纠向只改三角面绕序，另存原件与差异。",
    option("source", "来源", "DXF 签认件", "参数树零件", WINDING),
    upload(
        "indexed",
        "毫米网格 JSON · points_mm 与 triangles，索引从 0 开始",
        ".json",
        False,
    )
    | {"visibleWhen": ONLY_WINDING},
    num(
        "wall",
        "薄壁提示阈值 mm · 仅作抽查",
        0.5,
        0.000001,
        100000,
        step=0.000001,
        visibleWhen=ONLY_WINDING,
    ),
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
        and set(g["nodes"][0]) <= {"mesh", "name"},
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
            {
                "id": u["id"],
                "rings": sizes,
                "faces": len(faces),
                "sag_mm": worst,
                "material": "red" if u["internal"] else "orange",
            }
        )
    for i, c in enumerate(
        ([0.45, 0.52, 0.65, 1], [1, 0.45, 0.04, 1], [0.91, 0.03, 0.06, 1])
    ):
        g["materials"][i]["pbrMetallicRoughness"]["baseColorFactor"] = c
        g["materials"][i]["extras"] = {
            "measurable": False,
            "nominal_deflection_mm": 0.02,
        }
    return g, b, {"edges": len(edges), "features": results, "eps_mm": eps}


def run(ctx, d):
    if d["source"] == WINDING:
        return _check_indices(ctx, d)
    need(not d.get("indexed"), "请选三角网格纠向模式再上传索引")
    _r, rows, step, mesh, path = subject(ctx, d["source"])
    g, b, a = triangles(path.read_bytes(), rows)
    write_glb(ctx.out / "display-only.glb", g, b)
    out = dict(step=step, mesh=mesh, **a, manufacturing_approved=False)
    dump(ctx, "mesh-check.json", out)
    return result(
        f"{a['edges']} 条闭合边 · {len(rows)} 个特征双环已核对",
        [
            {"特征": f["id"], "侧面三角": f["faces"], "最大弦高_mm": f["sag_mm"]}
            for f in a["features"]
        ],
        **out,
    )


def _unique_keys(pairs):
    doc = dict(pairs)
    need(len(doc) == len(pairs), "网格 JSON 含重复字段，无法确认原件")
    return doc


def _check_indices(ctx, d):
    raw = d.get("indexed")
    need(
        type(raw) is bytes and 0 < len(raw) <= 4 * 1024**2,
        "请上传 4 MiB 以内的毫米三角网格 JSON",
    )
    limit = real(d.get("wall", 0.5), 0.000001, 100000)
    try:
        mesh = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("请核对网格 JSON 的层级与 UTF-8 编码") from exc
    audit = winding.review(mesh)
    audit["source_sha256"] = hashlib.sha256(raw).hexdigest()
    (ctx.out / "original.json").write_bytes(raw)
    topology = audit["topology"]
    rows = []

    def add(label, before, after="—"):
        rows.append({"检查项": label, "原件": before, "纠向副本": after})

    warnings = ["拓扑通道数不能直接作为图纸孔数，不构成制造批准。"]
    scan = audit.get("self_contact")
    if scan:
        add("自相交候选面组", scan["candidates"])
        add("异常接触面组", scan["contacts"] if scan["complete"] else "检查未完成")
        if scan["examples"]:
            a, b = scan["examples"][0]
            warnings.append(f"请先复核第 {a}、{b} 号三角面，面号从 0 开始。")
    else:
        warnings.append("拓扑检查未通过，未进行几何自相交检查。")
    if audit["state"] == "blocked":
        summary = "已拦截 · 未生成纠向副本"
        warnings = audit["issues"] + warnings
        for key, label in (
            ("shells", "按共边连通的面组"),
            ("boundary_edges", "开边"),
            ("nonmanifold_edges", "非流形边"),
            ("split_vertices", "分裂顶点邻域"),
            ("duplicate_faces", "重复面"),
            ("degenerate_faces", "退化面"),
            ("isolated_vertices", "孤立点"),
        ):
            add(label, topology[key])
    else:
        faces = audit.pop("triangles")
        corrected = {"points_mm": mesh["points_mm"], "triangles": faces}
        dump(ctx, "oriented.json", corrected)
        audit["oriented_sha256"] = digest(ctx.out / "oriented.json")
        wall = winding.sample_walls(mesh["points_mm"], faces, limit)
        audit["wall"] = wall
        summary = f"翻转 {len(audit['reversed'])} 个面 · 仅供复核"
        add(
            "方向冲突边",
            audit["conflicting_edges_before"],
            audit["after"]["conflicting_edges"],
        )
        add("拓扑通道数", topology["through_holes"], audit["after"]["through_holes"])
        add(
            "顶点 / 三角面",
            f"{topology['vertices']} / {topology['faces']}",
            f"{audit['after']['vertices']} / {audit['after']['faces']}",
        )
        add(
            "体积 mm³ · 统一绕序后复算",
            f"{audit['consistent_volume_mm3']:.10g}",
            f"{audit['algebraic_mm3']:.10g}",
        )
        add("薄壁抽查 · 有效 / 采样", "—", f"{wall['hits']} / {wall['samples']}")
        if wall["shortest"]:
            add("最短采样距离 mm", "—", f"{wall['shortest']['distance_mm']:.8g}")
        if wall["below_limit"]:
            warnings.insert(
                0,
                f"有 {wall['below_limit']} 条采样线短于 {limit:g} mm，请对照原图检查局部薄壁。",
            )
        if wall["hits"] != wall["samples"]:
            warnings.append("部分采样线未找到有效出口，请人工核对。")
        warnings.append(
            "面心法线只作抽查，不能证明全局最小壁厚。输入面朝向不一致时，原始带符号和不代表实体体积。"
        )
    dump(ctx, "winding-audit.json", audit)
    return result(
        summary,
        rows,
        warnings,
        state=audit["state"],
        source_sha256=audit["source_sha256"],
        topology=topology,
        self_contact=scan,
        self_intersection_checked=audit["self_intersection_checked"],
        flips=len(audit.get("reversed", [])),
        manufacturing_approved=False,
    )
