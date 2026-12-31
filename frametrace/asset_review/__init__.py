"""Revision-bound asset inspection. No remote ordering, delivery, or manufacturing authority."""

import unicodedata
from datetime import date

from ..advisor.plant import (
    _digest,
    _id,
    _int,
    _items,
    _table,
    plant_coverage,
    plant_review,
)
from ..production import fingerprint, need
from . import camera


def windows(d):
    n = _int(d["frames"], 3, 3600)
    blocked = []
    visible = []
    # Split each view at occlusion boundaries before taking the union across views.
    for name, s in _table(d["shots"], limit=100).items():
        a = _int(s["start"], 0, n - 1)
        b = _int(s["end"], a + 1, n)
        spans = {}
        for tag in _items(s["visible"], 16):
            need(_id(tag) not in spans, "可见部件重复")
            spans[tag] = []
        for occ in _items(s.get("occluded", []), 200, 0):
            tag = _id(occ["part"])
            need(
                tag in spans and occ["cause"] in ("self", "other", "missing", "glare"),
                "遮挡来源或对象不明",
            )
            start = _int(occ["start"], a, b - 1)
            end = _int(occ["end"], start + 1, b)
            spans[tag].append((start, end))
            blocked.append(
                {
                    "shot": name,
                    "part": tag,
                    "cause": occ["cause"],
                    "start": start,
                    "end": end,
                }
            )
        for tag, items in spans.items():
            ptr = a
            for x, y in sorted(items) + [(b, b)]:
                if ptr < x:
                    visible.append(
                        {
                            "id": f"s{len(visible)}",
                            "start": ptr,
                            "end": x,
                            "visible": [tag],
                        }
                    )
                ptr = max(y, ptr)
    need(len(visible) <= 1000, "请分段核对，当前可见片段超过 1000")
    for row in _table(d["cues"]).values():
        _int(row["end"], 1, n)
    proof = plant_coverage(
        {
            "shots": visible or [{"id": "empty", "start": 0, "end": n, "visible": []}],
            "cues": d["cues"],
        }
    )
    issues = [] if proof["ok"] else ["讲解期间有关键部件不可见"]
    receipt = d.get("readback", {})
    checks = (
        type(receipt.get("verified_frames")) is int
        and receipt.get("verified_frames") == n
        and receipt.get("handoff_frames") == [0, n - 1]
        and all(type(x) is int for x in receipt["handoff_frames"])
        and type(receipt.get("locked_pixel_changes")) is int
        and receipt["locked_pixel_changes"] == 0
        and receipt.get("decoded_sha256")
        and _digest(receipt["decoded_sha256"])
        and _digest(d["source_sha256"]) == receipt.get("sha", {}).get("source")
    )
    if not checks:
        issues.append("缺完整锁区回读、交接帧或原片摘要不符")
    return {
        "state": "blocked" if issues else "review",
        "issues": issues,
        "windows": proof["cues"],
        "occlusions": blocked,
        "visible_segments": len(visible),
        "scope": "可见区间依据提供的标注，锁区请用 N087 或 X503 实际合成。外部记录须另行核对，未签收。",
    }


def _terms(text):
    need(type(text) is str and 0 < len(text.strip()) <= 96, "资产名应为 1–96 字")
    s = "".join(unicodedata.normalize("NFKC", text).casefold().split())
    return {s[i : i + 2] for i in range(len(s) - 1)} or {s}


def library(d):
    """Exact request and optional text similarity are different classes of evidence."""
    request = _digest(d["request_sha256"])
    usage = d["usage"]
    need(usage in ("visual", "engineering"), "用途不明")
    today = date.today()
    keys = _terms(d["name"])
    if usage == "engineering":
        _digest(d["drawing_sha256"])
    candidates = []
    quarantine = []
    ranking = []
    jobs = []
    seen = set()
    for r in _items(d["library"], 20000, 0):
        k = _id(r["id"])
        need(k not in seen, "库内资产编号重复")
        seen.add(k)
        same = _digest(r["request_sha256"]) == request
        need(r["usage"] in ("visual", "engineering"), "未记录资产用途")
        reason = []
        if r["usage"] != usage:
            reason.append("用途不符")
        if _digest(r["asset_sha256"]) != _digest(r["verified_sha256"]):
            reason.append("复核摘要不同")
        if (
            r.get("licensed") is not True
            or not r.get("until")
            or date.fromisoformat(r["until"]) < today
        ):
            reason.append("缺授权或授权过期")
        if r.get("topology") != "checked":
            reason.append("拓扑未复核")
        if usage == "engineering" and (
            r.get("origin") != "cad"
            or not r.get("drawing_sha256")
            or _digest(r["drawing_sha256"]) != _digest(d["drawing_sha256"])
        ):
            reason.append("不能作为工程原件")
        if reason:
            if same:
                quarantine.append({"id": k, "issues": reason})
            continue
        if same:
            candidates.append(k)
        else:
            terms = _terms(r["name"])
            overlap = len(terms & keys)
            if overlap:
                ranking.append((round(overlap / len(terms | keys), 4), k))
    order_ids = set()
    for row in _items(d.get("orders", []), 1000, 0):
        key = _id(row["id"])
        need(key not in order_ids, "受理编号重复")
        order_ids.add(key)
        need(
            row["state"]
            in ("unknown", "accepted", "running", "ready", "failed", "rejected"),
            "订单状态不明",
        )
        if _digest(row["request_sha256"]) == request and row["state"] != "rejected":
            jobs.append(key)
    route = "quote_only" if usage == "visual" else "request_drawing"
    if candidates:
        route = "inspect_candidate"
    if quarantine or len(candidates) > 1:
        route = "review_library"
    if jobs:
        route = "reconcile_existing"
    quote = None
    if route == "quote_only" and d.get("quote"):
        q = d["quote"]
        need(
            _digest(q["request_sha256"]) == request
            and date.fromisoformat(q["until"]) >= today,
            "报价已失效",
        )
        quote = {
            "currency": _id(q["currency"]),
            "upper_minor": _int(q["unit_minor"], 0, 10**8) * _int(q["count"], 1, 1000),
            "estimate_only": True,
        }
    return {
        "state": "review" if route == "inspect_candidate" else "blocked",
        "route": route,
        "candidates": candidates,
        "similar": [
            {"id": k, "similarity": value}
            for value, k in sorted(ranking, reverse=True)[:8]
        ],
        "quarantine": quarantine,
        "reconcile": jobs,
        "quote": quote,
        "submit_allowed": False,
        "generated_geometry_accepted": False,
        "checked_on": today.isoformat(),
        "scope": "仅查询导入的本地索引。相似名称只供寻找，未连接供应商或授权下单。",
    }


def inspection(d):
    src = d["measurement"]
    result = plant_review(src)
    issues = []
    if not result["ready_for_review"]:
        issues.append("身份、图纸版本或计量不确定度未通过")
    if (
        unicodedata.normalize("NFKC", src["author"]).casefold()
        == unicodedata.normalize("NFKC", src["reviewer"]).casefold()
    ):
        issues.append("测量人与复核人相同")
    records = (
        _table(d["certificates"], limit=300)
        if _items(d["certificates"], 300, 0)
        else {}
    )
    expected = {}
    for r in src["readings"]:
        expected.setdefault(r["certificate"], []).append(r)
    if set(records) != set(expected):
        issues.append("计量凭据缺失或多余")
    for k, row in records.items():
        cert = row["document"]
        if (
            _digest(row["sha256"]) != fingerprint(cert)
            or cert.get("id") != k
            or cert.get("drawing_sha256") != src["drawing_sha256"]
            or not cert.get("valid_through")
            or date.fromisoformat(cert["valid_through"]) < date.today()
            or not _id(cert["instrument"])
            or fingerprint(cert.get("readings")) != fingerprint(expected.get(k))
        ):
            issues.append(f"凭据 {k} 与本次测量不符或已过期")
    if d.get("revoked") is not False:
        issues.append("送审建议撤回或状态不明")
    reviewers = [
        _id(d["visual_reviewer"]),
        _id(d["engineering_reviewer"]),
        src["reviewer"],
    ]
    if (
        len(
            {
                unicodedata.normalize("NFKC", s).casefold()
                for s in [*reviewers, src["author"]]
            }
        )
        != 4
    ):
        issues.append("需分别指定外观、工程与计量复核人")
    if d.get("engineering_revision") != src["drawing_sha256"]:
        issues.append("装配与图纸修订不同")
    result.update(
        state="blocked" if issues else "review",
        issues=issues,
        ready_for_review=not issues,
        ok=not issues,
        request_digest=fingerprint(d),
        layers={
            "visual": reviewers[0],
            "engineering": reviewers[1],
            "metrology": reviewers[2],
            "manufacturing": "未授权",
        },
        scope="仅检查提供的记录与摘要一致。身份、计量机构和校准证书真实性须由独立人员复核。",
    )
    return result


def examples():
    sha = "a" * 64
    r = {
        "id": "bore",
        "measured_mm": 20.025,
        "uncertainty_mm": 0.01,
        "certificate": "C1",
    }
    doc = {
        "id": "C1",
        "drawing_sha256": sha,
        "valid_through": "2035-01-01",
        "instrument": "M1",
        "readings": [r.copy()],
    }
    return {
        27: camera.example(),
        28: {
            "frames": 60,
            "source_sha256": sha,
            "readback": {},
            "shots": [
                {
                    "id": "main",
                    "start": 0,
                    "end": 60,
                    "visible": ["rotor"],
                    "occluded": [
                        {"part": "rotor", "start": 21, "end": 25, "cause": "glare"}
                    ],
                },
                {"id": "detail", "start": 20, "end": 26, "visible": ["rotor"]},
            ],
            "cues": [{"id": "narration", "subject": "rotor", "start": 14, "end": 30}],
        },
        29: {
            "name": "主轴外壳",
            "usage": "visual",
            "request_sha256": sha,
            "orders": [],
            "library": [
                {
                    "id": "A1",
                    "name": "主轴外壳",
                    "usage": "visual",
                    "licensed": True,
                    "until": "2035-01-01",
                    "topology": "checked",
                    "origin": "tripo",
                    "request_sha256": sha,
                    "asset_sha256": "b" * 64,
                    "verified_sha256": "b" * 64,
                }
            ],
        },
        30: {
            "visual_reviewer": "V1",
            "engineering_reviewer": "E1",
            "engineering_revision": sha,
            "revoked": False,
            "measurement": {
                "drawing_sha256": sha,
                "inspection_sha256": sha,
                "author": "A1",
                "reviewer": "R1",
                "features": [{"id": "bore", "lower_mm": 20, "upper_mm": 20.05}],
                "readings": [r],
            },
            "certificates": [{"id": "C1", "document": doc, "sha256": fingerprint(doc)}],
        },
    }


def run(n, data):
    try:
        out = {27: camera.cameras, 28: windows, 29: library, 30: inspection}[n](data)
    except (KeyError, TypeError, IndexError, ArithmeticError, AttributeError) as exc:
        raise ValueError("请核对本工序的输入字段、类型和范围") from exc
    return {**out, "manufacturing_approved": False, "independent_acceptance": False}
