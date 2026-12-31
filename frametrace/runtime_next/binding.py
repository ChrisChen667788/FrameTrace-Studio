"""Context isolation, stage-specific cache keys and text-page recovery."""

from __future__ import annotations

from copy import deepcopy

from ..pipeline_registry.catalog import RESTRICTIONS, STEPS
from ..pipeline_registry.guard import digest, need
from .common import fields, flag, name, number, outcome, vector


def context(d):
    fields(d, "project domain revision layers", ["expected"])
    project, domain = name(d["project"]), name(d["domain"])
    number(d["revision"], 1)
    levels = ("global", "org", "project", "stage", "shot")
    fields(d["layers"], " ".join(levels))
    policy = {"cap": 10**9, "forbid": set()}
    source = {}
    ignored = []
    for level in levels:
        row = fields(d["layers"][level], "", ["cap", "forbid", "target", "style"])
        if "cap" in row:
            cap = number(row["cap"])
            if cap > policy["cap"]:
                ignored.append(level)
            else:
                policy["cap"] = cap
                source["cap"] = level
        for rule in vector(row.get("forbid", []), len(RESTRICTIONS)):
            need(rule in RESTRICTIONS, "限制未登记")
            policy["forbid"].add(rule)
            source.setdefault(rule, level)
        for key in ("target", "style"):
            if key in row:
                policy[key] = name(row[key])
                source[key] = level
    policy["forbid"] = sorted(policy["forbid"])
    need("target" in policy, "缺少目标")
    bound = digest({k: v for k, v in d.items() if k != "expected"})
    stale = d.get("expected", bound) != bound
    return outcome(
        "项目配置继承",
        ["已切换域或修订，请重新打开"] if stale else [],
        binding=bound,
        applied=None if stale else policy,
        provenance=source,
        ignored=ignored,
        route=None if stale else digest([domain, project, policy["target"]]),
    )


def snapshot(d):
    fields(d, "context workflow stages material", ["approval", "cache"])
    ctx = context(d["context"])
    name(d["workflow"])
    need(bool(d["material"]), "材料摘要不能为空")
    material = digest(d["material"])
    prepared = {}
    for row in vector(d["stages"], len(STEPS), 1):
        fields(row, "stage model version region quote price")
        key = name(row["stage"])
        need(key in STEPS and key not in prepared, "工序重复或未知")
        for attr in ("model", "version", "region", "quote"):
            name(row[attr])
        number(row["price"])
        prepared[key] = digest([ctx["binding"], d["workflow"], row, material])
    fingerprint = digest(list(prepared.items()))
    cache = d.get("cache", {})
    need(type(cache) is dict, "缓存格式错误")
    issues = ctx["issues"].copy()
    if d.get("approval", fingerprint) != fingerprint:
        issues.append("模型、计费、范围或流程变动，请重新确认")
    if not issues and sum(r["price"] for r in d["stages"]) > ctx["applied"]["cap"]:
        issues.append("超出项目限额")
    return outcome(
        "计划指纹预检",
        issues,
        plan=fingerprint,
        cache=prepared,
        unchanged=[]
        if ctx["issues"]
        else [k for k, v in prepared.items() if cache.get(k) == v],
        requires_confirmation=True,
    )


def pages(d):
    fields(d, "domain project source count pages now mode", ["receipts"])
    key = [name(d[k]) for k in ("domain", "project", "source")]
    count = number(d["count"], 1, 1000)
    now = number(d["now"], 0, 2**40)
    mode = d["mode"]
    need(mode in ("local", "share", "convert"), "材料分区错误")
    pending = set(range(1, count + 1))
    manifest = []
    missing = []
    receipts = {}
    for r in vector(d.get("receipts", []), 1000):
        fields(r, "hash until")
        h = r["hash"]
        need(type(h) is str and h not in receipts, "重复回执")
        receipts[h] = number(r["until"], 0, 2**40)
    for p in vector(d["pages"], count):
        fields(p, "page text referenced")
        idx = number(p["page"], 1, count)
        need(idx in pending and type(p["text"]) is str, "重复原页或文字格式错误")
        pending.remove(idx)
        text = p["text"].replace("\r\n", "\n").strip()
        h = digest([key, idx, text])
        valid = bool(text)
        used = flag(p["referenced"])
        uploaded = valid and mode == "share" and receipts.get(h, 0) > now
        row = {
            "page": idx,
            "hash": h,
            "readable": valid,
            "uploaded": uploaded,
            "referenced": used,
        }
        if not valid:
            missing.append(idx)
        manifest.append(row)
    manifest.sort(key=lambda row: row["page"])
    missing = sorted(pending.union(missing))
    todo = [
        p["page"]
        for p in manifest
        if mode == "share" and p["readable"] and not p["uploaded"]
    ]
    return outcome(
        "文字页映射与续传预检",
        ["请补齐不可读或缺失的原页"] if missing else [],
        mapping=manifest,
        missing=missing,
        resume=todo,
        area=mode,
    )


def examples():
    project = {
        "project": "A",
        "domain": "plant",
        "revision": 1,
        "layers": dict(
            **{"global": {"cap": 120, "target": "studio", "forbid": ["no_external"]}},
            org={"cap": 60},
            project={"style": "ink"},
            stage={"cap": 80},
            shot={"style": "line"},
        ),
    }
    stage = {
        "stage": "research",
        "model": "local",
        "version": "r1",
        "region": "desk",
        "quote": "q1",
        "price": 1,
    }
    return {
        71: project,
        72: {
            "context": deepcopy(project),
            "workflow": "w1",
            "stages": [stage, stage | {"stage": "script"}],
            "material": "rev3",
        },
        73: {
            "source": "deck",
            "domain": "plant",
            "project": "A",
            "count": 2,
            "mode": "share",
            "now": 90,
            "pages": [
                {"page": 1, "text": "校核依据", "referenced": True},
                {"page": 2, "text": "受控物料", "referenced": False},
            ],
        },
    }
