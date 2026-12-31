"""Diff two local asset manifests and propagate invalidation all the way to dependent projects."""

from collections import Counter
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter

from ..advisor.plant import _digest, _id, _int, _items, _table
from ..production import fingerprint, need

KINDS = {
    "model",
    "pose",
    "shot",
    "source",
    "word",
    "voice",
    "font",
    "grade",
    "render",
    "engine",
    "sample",
    "music",
    "code",
    "subtitle",
    "package",
    "annotation",
}


def manifest(records):
    rows = _table(records, limit=20000)
    graph = {}
    for key, row in rows.items():
        need(
            set(row)
            == {
                "id",
                "project",
                "kind",
                "digest",
                "inputs",
                "write",
                "locked",
                "enabled",
                "edition",
                "machine_ms",
                "fee_minor",
            },
            "请核对资产字段",
        )
        _id(row["project"])
        _digest(row["digest"])
        need(
            row["kind"] in KINDS and row["edition"] in ("preview", "master", "shared"),
            "资产类型或输出域未登记",
        )
        need(
            type(row["locked"]) is bool and type(row["enabled"]) is bool,
            "锁定或启用状态缺失",
        )
        _int(row["machine_ms"], 0, 10**9)
        _int(row["fee_minor"], 0, 10**9)
        allowed = [_id(r) for r in _items(row["write"], 32, 0)]
        need(len(set(allowed)) == len(allowed), "角色重复")
        links = [_id(x) for x in _items(row["inputs"], 128, 0)]
        need(
            len(set(links)) == len(links) and set(links) <= rows.keys(),
            "重复引用或依赖缺件",
        )
        graph[key] = links
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("引用成环，请检查 " + str(exc.args[1][:8])) from exc
    keys = {}
    denied = {}
    scopes = {}
    for k in order:
        r = rows[k]
        deps = graph[k]
        scopes[k] = set().union(*(scopes[p] for p in deps))
        if r["edition"] != "shared":
            scopes[k].add(r["edition"])
        keys[k] = fingerprint(
            [
                k,
                r["project"],
                r["kind"],
                r["digest"],
                r["edition"],
                [keys[p] for p in deps],
            ]
        )
        denied[k] = not r["enabled"] or any(denied[p] for p in deps)
    return rows, order, keys, denied, scopes


def run(n, data):
    try:
        need(n == 121, "未知回算类型")
        role = _id(data["role"])
        old, _, a, was, _ = manifest(data["before"])
        new, order, b, off, scopes = manifest(data["after"])
        currency = _id(data["currency"])
        need(currency in {"CNY", "USD", "EUR"}, "费用需以同一种货币最小单位计算")
        changes = []
        blocked = set()
        affected = set()
        fees = ms = 0
        counts = Counter()
        plan = []
        for k in order + sorted(old.keys() - new.keys()):
            before = old.get(k)
            after = new.get(k)
            parents = [p for p in after["inputs"] if p in affected] if after else []
            attrs = [
                f
                for f in (
                    "kind",
                    "project",
                    "inputs",
                    "digest",
                    "edition",
                    "enabled",
                    "write",
                    "locked",
                    "machine_ms",
                    "fee_minor",
                )
                if not before or not after or before[f] != after[f]
            ]
            if not attrs and not parents and not off.get(k):
                continue
            previous = before or after
            row = after or before
            reasons = []
            if before and after and before["project"] != after["project"]:
                reasons.append("不可沿用编号跨项目换主")
            if (
                before
                and after
                and (
                    before["write"] != after["write"]
                    or before["locked"] != after["locked"]
                )
            ):
                reasons.append("权限或锁的变化须分开处理")
            if off.get(k):
                reasons.append("该节点或上游已停用")
            if len(scopes.get(k, ())) > 1:
                reasons.append("预览与母片依赖交叉")
            dirty = a.get(k) != b.get(k) or off.get(k) != was.get(k) or bool(parents)
            if dirty or reasons or attrs:
                if previous["locked"] or row["locked"]:
                    reasons.append("已锁定")
                if role not in previous["write"] or role not in row["write"]:
                    reasons.append("角色只读")
            if set(parents) & blocked:
                reasons.append("依赖未获准")
            if dirty or reasons:
                affected.add(k)
            if reasons:
                blocked.add(k)
            action = (
                "blocked"
                if reasons
                else ("remove" if not after else ("build" if dirty else "metadata"))
            )
            if action == "build":
                fees += row["fee_minor"]
                ms += row["machine_ms"]
                plan.append(k)
            changes.append(
                {
                    "id": k,
                    "project": row["project"],
                    "kind": row["kind"],
                    "action": action,
                    "difference": {
                        f: [before[f] if before else None, after[f] if after else None]
                        for f in attrs
                    },
                    "upstream": parents,
                    "previous_key": a.get(k),
                    "candidate_key": b.get(k),
                    "issues": reasons,
                }
            )
            counts[action] += 1
        return {
            "state": "blocked" if blocked else "review",
            "issues": [k + " 暂停" for k in sorted(blocked)],
            "delta": changes,
            "batch": [] if blocked else plan,
            "impacted_projects": sorted({c["project"] for c in changes}),
            "preserved": len(new) - len(new.keys() & affected),
            "counts": dict(counts),
            "estimate": {
                "currency": currency,
                "minor": fees,
                "machine_ms": ms,
                "partial": bool(blocked),
            },
            "rollback_sha256": fingerprint(data["before"]),
            "submit_allowed": False,
            "independent_acceptance": False,
            "scope": "按提供的本地清单推导。耗时与费用来自清单估值。跨库引用缺失、角色真实性及实际扣费须核实。",
        }
    except (KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        raise ValueError("资产清单或依赖类型错误") from exc


def examples():
    rows = []
    for k, p, kind, links, edition in [
        ("A", "factory", "model", [], "shared"),
        ("B", "film", "pose", ["A"], "shared"),
        ("F", "studio", "font", [], "shared"),
        ("C", "film", "shot", ["B", "F"], "master"),
        ("D", "lesson", "shot", ["A", "F"], "preview"),
        ("E", "lesson", "package", ["D"], "preview"),
    ]:
        rows.append(
            {
                "id": k,
                "project": p,
                "kind": kind,
                "digest": fingerprint(k),
                "inputs": links,
                "write": ["maker"],
                "locked": False,
                "enabled": True,
                "edition": edition,
                "machine_ms": 800,
                "fee_minor": 0,
            }
        )
    return {
        121: {
            "before": rows,
            "after": [{**rows[0], "digest": fingerprint("R2")}, *deepcopy(rows[1:])],
            "currency": "CNY",
            "role": "maker",
        }
    }
