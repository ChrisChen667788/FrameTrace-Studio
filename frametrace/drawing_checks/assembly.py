"""Revision-scoped references and measured local annotations on assembly trees."""

import math

from ..asset_review.camera import project
from ..industrial_review.common import (
    digest,
    fields,
    ident,
    items,
    need,
    number,
    outcome,
    unit,
    vector,
)
from ..industrial_review.paths import _rotate


def tree(d):
    fields(d, "project revision parts")
    ident(d["project"])
    ident(d["revision"])
    nodes = {}
    for p in items(d["parts"], 256):
        fields(p, "id parent material_ref status origin_mm axis angle_deg features")
        name = ident(p["id"])
        ident(p["material_ref"])
        need(name not in nodes, "部件 ID 重复")
        need(p["status"] in ("pending", "checked", "rejected"), "审核状态不明确")
        if p["parent"] is not None:
            ident(p["parent"])
        features = {}
        for f in items(p["features"], 80, 0):
            fields(f, "id xyz_mm")
            k = ident(f["id"])
            need(k not in features, "同件上的局部特征号重复")
            features[k] = list(vector(f["xyz_mm"]))
        nodes[name] = {
            "id": name,
            "parent": p["parent"],
            "material_ref": p["material_ref"],
            "status": p["status"],
            "origin_mm": list(vector(p["origin_mm"])),
            "axis": unit(vector(p["axis"])),
            "angle_deg": number(p["angle_deg"], -36000, 36000),
            "features": features,
        }
    need(sum(p["parent"] is None for p in nodes.values()) == 1, "须恰有一个总装根节点")
    for name, row in nodes.items():
        path = []
        current = name
        while current is not None:
            need(
                current in nodes and current not in path and len(path) < 32,
                "装配缺父项、循环或深度超限",
            )
            path.append(current)
            current = nodes[current]["parent"]
        row["path"] = path[::-1]
        row["review_current"] = all(nodes[k]["status"] == "checked" for k in path)
        row["ancestry_sha256"] = digest(
            [d["project"], d["revision"], [(k, nodes[k]["material_ref"]) for k in path]]
        )
    return nodes


def world(nodes, name, p):
    for key in reversed(nodes[name]["path"]):
        part = nodes[key]
        v = _rotate(p, part["axis"], math.radians(part["angle_deg"]))
        p = [a + b for a, b in zip(v, part["origin_mm"])]
    return p


def snapshot(d):
    nodes = tree(d)
    for name, q in nodes.items():
        q["world_mm"] = world(nodes, name, [0, 0, 0])
    pending = [k for k, v in nodes.items() if not v["review_current"]]
    return outcome(
        ["装配层级含待复核或已驳回的部件"] if pending else [],
        parts=nodes,
        pending=pending,
        project=d["project"],
        revision=d["revision"],
        scope="保留父子坐标和原审核状态。审核来源为输入声明，未认证身份。",
    )


def selection(d):
    fields(d, "old current part feature")
    before, after = tree(d["old"]), tree(d["current"])
    part = ident(d["part"])
    feature = ident(d["feature"])
    need(part in before and feature in before[part]["features"], "原选择不存在")
    # Order also matters when a previous operation stored a positional index.
    same = digest(d["old"]) == digest(d["current"])
    stale = not same or not after[part]["review_current"]
    return outcome(
        ["装配、修订、特征或审核状态已变化，请重新选择"] if stale else [],
        selected=None if stale else [part, feature],
        stale=stale,
        old_digest=digest(d["old"]),
        current_digest=digest(d["current"]),
        scope="仅按相同工程、修订、父链、顺序和几何恢复选择。",
    )


def overlay(d):
    fields(
        d,
        "assembly part feature local_measured_mm tolerance_mm step_mm ticks direction camera",
    )
    nodes = tree(d["assembly"])
    name = ident(d["part"])
    feature = ident(d["feature"])
    nominal = nodes[name]["features"][feature]
    measured = list(vector(d["local_measured_mm"]))
    direction = unit(vector(d["direction"]))
    tol = number(d["tolerance_mm"], 0, 1000)
    step = number(d["step_mm"], 1e-6, 1000)
    n = d["ticks"]
    need(type(n) is int and 2 <= n <= 64, "刻度数无效")
    fields(d["camera"], "matrix projection")

    def anchor(p):
        xyz = world(nodes, name, p)
        return {"local_mm": p, "world_mm": xyz, "xy_px": project(d["camera"], xyz)}

    ticks = []
    for i in range(n):
        q = anchor([a + i * step * b for a, b in zip(nominal, direction)])
        need(
            not ticks or math.dist(q["xy_px"], ticks[-1]["xy_px"]) >= 2,
            "投影后的相邻刻度过密",
        )
        ticks.append(dict(offset_mm=i * step, **q))
    error = math.dist(nominal, measured)
    issues = []
    if error > tol:
        issues.append("工程坐标偏差超限")
    if not nodes[name]["review_current"]:
        issues.append("父件或目标未复核")
    return outcome(
        issues,
        part_path=nodes[name]["path"],
        feature=feature,
        nominal=ticks[0],
        measured=anchor(measured),
        ticks=ticks,
        error_mm=error,
        vector_mm=[x - y for x, y in zip(measured, nominal)],
        tolerance_mm=tol,
        scope="1920×1080 刚体相机投影，距离在工程空间量测。不检查深度遮挡。",
    )


def migration(d):
    fields(d, "before after threshold_mm")
    limit = number(d["threshold_mm"], 0, 1)
    unsupported = {}
    data = []
    for key in ("before", "after"):
        record = d[key]
        need(
            type(record) is dict
            and {"part", "unit", "origin", "holes"} <= record.keys(),
            "缺少零件、尺度、原点或孔表",
        )
        unsupported[key] = sorted(set(record) - {"part", "unit", "origin", "holes"})
        scale = {"in": 25.4, "mm": 1, "m": 1000, "cm": 10, "um": 0.001}[record["unit"]]
        holes = {}
        for h in items(record["holes"], 1024, 0):
            need(type(h) is dict, "孔记录错误")
            k = ident(h["id"])
            need(k not in holes, "孔号重复")
            unsupported[key].extend(
                f"{k}.{f}" for f in sorted(set(h) - {"id", "centre", "diameter"})
            )
            holes[k] = [
                *(scale * x for x in vector(h["centre"])),
                scale * number(h["diameter"], 1e-9),
            ]
        data.append(
            {
                "part": ident(record["part"]),
                "holes_mm": holes,
                "count": len(holes),
                "origin_mm": [x * scale for x in vector(record["origin"])],
            }
        )
    a, b = data
    ha, hb = a["holes_mm"], b["holes_mm"]
    changed = sorted(
        k
        for k in ha.keys() & hb.keys()
        if math.dist(ha[k][:3], hb[k][:3]) > limit or abs(ha[k][3] - hb[k][3]) > limit
    )
    added, removed = sorted(hb.keys() - ha.keys()), sorted(ha.keys() - hb.keys())
    issues = []
    if a["part"] != b["part"]:
        issues.append("零件身份变化")
    if added or removed or changed:
        issues.append("孔特征变化")
    if math.dist(a["origin_mm"], b["origin_mm"]) > limit:
        issues.append("工程原点漂移")
    if any(unsupported.values()):
        issues.append("存在不支持的字段")
    return outcome(
        issues,
        records=data,
        added=added,
        removed=removed,
        changed=changed,
        unsupported=unsupported,
        scope="相同局部坐标系、单位换算后逐孔比对。不推定未识别字段等价。",
    )


def recover(d):
    fields(d, "archive_sha256 archive current locked_holes blocked_revisions")
    original = d["archive"]
    need(digest(original) == d["archive_sha256"], "归档摘要不符")
    report = migration({"before": d["current"], "after": original, "threshold_mm": 0})
    locked = [ident(k) for k in items(d["locked_holes"], 1024, 0)]
    need(set(locked) <= report["records"][0]["holes_mm"].keys(), "锁定孔已失效")
    quarantined = [ident(k) for k in items(d["blocked_revisions"], 1000, 0)]
    issues = []
    if original["part"] != d["current"]["part"] or any(report["unsupported"].values()):
        issues.append("归档仅供查看")
    if set(locked) & set(report["removed"] + report["changed"]):
        issues.append("恢复将覆盖锁定特征")
    if digest(original) in quarantined:
        issues.append("归档处于隔离清单")
    return outcome(
        issues,
        candidate=None if issues else original,
        difference=report,
        public_export=False,
        scope="只恢复历史孔表候选。摘要须由调用方提供，未授权任何文件导出。",
    )
