"""Issue provisional review using a complete, independent feature record."""

import json

from .. import cad
from ..geometry_next.curved import build
from ..geometry_next.inspection import sample
from ..geometry_next.multiview import reference_record
from ..production import (
    area,
    digest,
    dump,
    expect,
    fingerprint,
    grid,
    need,
    real,
    result,
    seq,
    spec,
    text,
    toggle,
    upload,
)
from .n017 import previous, slug


def record(data, blank=False):
    def shape(obj):
        values = []
        for edge in obj["edges"]:
            coords = [*edge["a"], *edge["b"]]
            if edge["sweep"]:
                coords.extend(
                    [*edge["center"], edge["r"], 1 if edge["sweep"] > 0 else -1]
                )
            values.append([None if blank else round(v, 8) for v in coords])
        return values

    model = data["model"]
    return {
        "header": {k: None if blank else v for k, v in model["header"].items()},
        "profile": shape(model["profile"]),
        "cuts": {h["id"]: shape(h) for h in model["features"] if "d" not in h},
        "dimensions": {
            k: [None, None, None]
            if blank
            else [v["nominal_mm"], v["lower_mm"], v["upper_mm"]]
            for k, v in data["dimensions"].items()
        },
    }


SPEC = spec(
    "三视图 · 复录与实体核验",
    "复录标题、依次有向轮廓与检验单。检验单列顺序为标称、下限、上限。演示数据只匹配内置示例。通过后下载 STEP、展示 GLB 与计量模板。",
    text("candidate", "待复核候选 ID", from_op="x212", from_key="data.id"),
    text("reviewer", "复核人代号", "check-02"),
    grid("second", "独立复录记录", reference_record()),
    upload("notes", "three-views.html 框选批注", ".json", False),
    area("basis", "检查依据及复核说明"),
    toggle("approved", "确认已逐项复核，仅用于内部几何验证"),
    kind="cad",
)


def source(ctx):
    a = previous(ctx, "x212")
    need(
        digest(ctx.file("x212", "views.dxf")) == a["source_sha256"],
        "图纸摘要与候选不符",
    )
    if a["scan"]:
        need(
            digest(ctx.file("x212", "plan-original.png")) == a["scan_sha256"],
            "原扫描图指纹已变化",
        )
    return a


def differences(a, b, key=""):
    if type(a) == dict and type(b) == dict:
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                yield key + "/" + k
            else:
                yield from differences(a[k], b[k], key + "/" + k)
    elif type(a) == list and type(b) == list and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from differences(x, y, key + "/" + str(i))
    elif type(a) in (int, float) and type(b) in (int, float) and a == b:
        return
    elif type(a) != type(b) or a != b:
        yield key or "/"


def run(ctx, d):
    a = source(ctx)
    need(d["candidate"] == a["id"], "三视图候选已变更")
    reviewer = slug(d["reviewer"])
    need(reviewer.casefold() != a["operator"].casefold(), "需由不同人员复录")
    diff = list(differences(record(a), d["second"]))
    comments = []
    elapsed = None
    if d.get("notes") is not None:
        from .x214 import strict

        need(0 < len(d["notes"]) <= 200000, "批注文件过大或为空")
        note = json.loads(d["notes"], object_pairs_hook=strict)
        need(
            type(note) == dict
            and set(note) == {"candidate", "elapsed_s", "notes"}
            and note["candidate"] == a["id"],
            "批注未绑定到当前候选件",
        )
        elapsed = real(note["elapsed_s"], 0, 31 * 86400)
        ids = {h["id"] for h in a["model"]["features"]}
        for row in seq(note["notes"], 100):
            need(
                type(row) == dict
                and set(row) == {"features", "memo", "block"}
                and type(row["block"]) == bool
                and type(row["features"]) == list
                and len(row["features"]) <= len(ids)
                and all(type(k) == str and k in ids for k in row["features"]),
                "批注缺少阻断状态或引用未知特征",
            )
            expect(row["memo"], 250)
            comments.append(row)
            if row["block"]:
                diff.append("/notes/" + str(len(comments)))
    data = {
        "notes": comments,
        "elapsed_s": elapsed,
        "candidate": a["id"],
        "reviewer": reviewer,
        "basis": expect(d["basis"], 500),
        "second_sha256": fingerprint(d["second"]),
        "operator": a["operator"],
        "identity": "local-declaration",
        "differences": diff,
        "approved": not diff and d["approved"] is True,
        "sample": a["sample"],
        "manufacturing_approved": False,
    }
    if data["approved"]:
        with cad._LOCK:
            report, proof = build(ctx, a["model"])
        data.update(
            report=report,
            proof=proof,
            mesh_sha256=digest(ctx.out / "registered.glb"),
            position=a["position"],
            dimensions=a["dimensions"],
        )
    data["id"] = fingerprint(data)
    dump(ctx, "registered-review.json", data)
    if not data["approved"]:
        return result(
            "有差异或未签认 · 禁止建模", [{"差异路径": p} for p in diff], **data
        )
    csv, _, trace = sample(data, True)
    (ctx.out / "cmm-template.csv").write_bytes(csv)
    dump(ctx, "trace-template.json", trace)
    return result(
        f"1 个实体 · {len(proof['walls'])} 个侧壁 · {proof['mesh']['triangles']} 个三角面",
        [
            {"核验侧壁": v["id"], "最大误差_mm": v["max_error_mm"]}
            for v in proof["walls"]
        ],
        ["回读通过只适用于标称几何。双录身份未认证。禁止制造放行。"],
        **data,
    )
