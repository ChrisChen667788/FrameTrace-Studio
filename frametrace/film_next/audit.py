"""57–59. Inspect declared traces, retrieval, and per-material routes without executing them."""

import itertools
from collections import Counter
from html import escape
from math import hypot
from unicodedata import normalize

from ..advisor.datafilm import (
    boolean,
    check,
    checksum,
    choice,
    code,
    digest,
    film_boundary,
    film_citations,
    film_trace,
    index,
    integer,
    num,
    rows,
    text,
)
from ..power_review.common import binary, fields, sha256
from .charts import canvas
from .comparison import identity

FAULTS = {
    "denied": "授权",
    "timeout": "工具超时",
    "quota": "预算",
    "decode": "媒体解码",
    "interrupted": "进程中断",
}


def _public_inputs(raw):
    # Free text, paths, account names, prompts and nested arguments never enter the replay.
    shape = {}
    for k, limit in (
        ("frames", 1_000_000),
        ("width", 16384),
        ("height", 16384),
        ("fps", 240),
    ):
        if k in raw:
            shape[k] = integer(raw[k], 1, limit)
    return shape


def trace(d):
    fields(d, "jobs events stop_diagnostics")
    jobs = index(d["jobs"], hi=64)
    stopped = boolean(d["stop_diagnostics"])
    events = rows(d["events"])
    normalized = []
    records = []
    last = {}
    pending = {}
    costs = Counter(total_fen=0, failed_fen=0, labor_s=0, accepted_ms=0)
    waits = []
    issues = []
    for pos, event in enumerate(events):
        fields(
            event, "id actor kind frame ms", "output duration_ms fee_fen labor_s fault"
        )
        key = code(event["id"])
        job = fields(jobs[key], "id tool lane inputs")
        lane = choice(job["lane"], ("diagnostic", "production"))
        tool = choice(job["tool"], ("render", "compose", "probe", "review", "subtitle"))
        check(type(job["inputs"]) is dict, "需本机输入摘要")
        now = integer(event["ms"], 0, 10**12)
        check(now >= last.get(key, 0), "执行时间倒序")
        last[key] = now
        kind = code(event["kind"])
        normalized.append(
            {
                "id": key,
                "frame": integer(event["frame"]),
                "actor": identity(event["actor"]),
                "kind": kind,
            }
        )
        if kind == "execute":
            pending[key] = now
        if kind in ("fail", "success"):
            elapsed = now - pending.pop(key)
            fee = integer(event["fee_fen"])
            costs["total_fen"] += fee
            costs["labor_s"] += integer(event["labor_s"])
            fault = None
            output = None
            duration = 0
            if kind == "fail":
                fault = FAULTS[event["fault"]]
                costs["failed_fen"] += fee
                check(
                    "output" not in event and "duration_ms" not in event,
                    "失败产物不得计入",
                )
            else:
                check("fault" not in event, "成功记录含故障")
                output = checksum(event["output"])
                if lane == "production":
                    duration = integer(event["duration_ms"], 1)
            waits.append(elapsed)
            records.append(
                {
                    "id": key,
                    "node": pos,
                    "lane": lane,
                    "tool": tool,
                    "elapsed_ms": elapsed,
                    "fee_fen": fee,
                    "fault": fault,
                    "output": output,
                    "duration_ms": duration,
                    "inputs": _public_inputs(job["inputs"]),
                    "input_digest": digest(job["inputs"]),
                }
            )
        elif kind == "accept":
            # film_trace checks the actual edge and every normalized actor before return.
            attempt = next(a for a in reversed(records) if a["id"] == key)
            costs["accepted_ms"] += attempt["duration_ms"]
        if kind not in ("fail", "success"):
            check(
                set(event) == {"id", "actor", "kind", "frame", "ms"},
                "非结束节点携带无效结果",
            )
    graph = film_trace({"events": normalized})
    check(set(jobs) == set(last), "存在未登记事件的任务")
    issues.extend(f"{k} 尚未独立复核" for k in graph["pending"])
    controls = {
        "diagnostic": "pause" if stopped else "continue",
        "production": "unchanged",
    }
    costs = dict(costs)
    costs["fen_per_reviewed_minute"] = (
        costs["total_fen"] * 60000 / costs["accepted_ms"]
        if costs["accepted_ms"]
        else None
    )
    return {
        "issues": issues,
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "retries": graph["retries"],
        "reported_accepts": graph["accepted"],
        "attempts": records,
        "costs": costs,
        "max_wait_ms": max(waits, default=None),
        "controls": controls,
        "scope": "输入仅保留帧数、分辨率和帧率。控制项只供重放器解析，不终止制作进程。费用与验收来自输入事件。",
    }


def _vector(data):
    values = [num(x, -1e6, 1e6) for x in rows(data, 1, 4096)]
    length = hypot(*values)
    check(length > 0, "特征向量不可为零")
    return [v / length for v in values]


def _canon(s):
    return normalize("NFKC", s).casefold()


def retrieve(d):
    fields(d, "permitted corpus terms vector manual algorithm claims")
    corpus = index(d["corpus"], hi=500)
    permitted = {code(i) for i in rows(d["permitted"], 0)}
    check(permitted <= corpus.keys(), "许可索引失效")
    terms = {_canon(text(k)) for k in rows(d["terms"], 1, 32)}
    query = _vector(d["vector"])
    keyword = []
    cosine = []
    for k in sorted(permitted):
        doc = corpus[k]
        body = _canon(text(doc["body"], 10000))
        count = sum(t in body for t in terms)
        if count:
            keyword.append((count, k))
        vec = _vector(doc["vector"])
        check(len(vec) == len(query), "向量维度不同")
        cosine.append((sum(q * x for q, x in zip(query, vec, strict=True)), k))

    def rank(values):
        return [k for _, k in sorted(values, key=lambda it: (-it[0], it[1]))[:5]]

    manual = rows(d["manual"], 0)
    check(len(set(manual)) == len(manual), "人工候选重复")
    top = {
        "keyword": rank(keyword),
        "vector": rank(cosine),
        "manual": [k for k in manual if k in permitted][:5],
    }
    found = top[choice(d["algorithm"], top)]
    claims, links = [], []
    denied = False
    for key, c in index(d["claims"], hi=100).items():
        refs = []
        for a in rows(c["anchors"], 0, 32):
            doc = code(a["document"])
            if doc not in found:
                denied = True
                continue
            body = corpus[doc]["body"]
            if digest(body) != a["version"]:
                denied = True
                continue
            start = integer(a["start"], 0, len(body) - 1)
            end = integer(a["end"], start + 1, min(len(body), start + 200))
            refs.append(doc)
            links.append(
                {
                    "claim": key,
                    "document": doc,
                    "quote": body[start:end],
                    "start": start,
                    "end": end,
                    "version": a["version"],
                }
            )
        if not set(c["support"]) <= permitted:
            denied = True
        claims.append({"id": key, "support": c["support"], "cited": refs})
    if denied:
        return {
            "issues": ["引用超出权限、检索范围或文本版本已失效"],
            "links": [],
            "scope": "隔离异常批次，不返回引用内容。",
        }
    scores = {}
    for engine, group in top.items():
        payload = {
            "permitted": sorted(permitted),
            "retrieved": group,
            "claims": [
                {**c, "cited": [k for k in c["cited"] if k in group]} for c in claims
            ],
        }
        result = film_citations(payload)
        scores[engine] = result["recall"]
        if engine == d["algorithm"]:
            report = result
    issues = [] if report["ok"] else ["缺少支持文档或引用与支持记录不符"]
    body = []
    for i, a in enumerate(links[:10]):
        y = 98 + i * 40
        body.append(
            f'<text x="48" y="{y}">{escape(a["document"][:10])} → {escape(a["claim"][:10])}</text><text x="495" y="{y}" fill="#69d6c6">{escape(a["quote"][:19])}</text>'
        )
    return {
        "top5": top,
        "recall": scores,
        "links": links,
        "issues": issues,
        "report": report,
        "svg": canvas(
            "来源框 · " + d["algorithm"] + " · 最多预览前十条", "".join(body)
        ),
        "scope": "先按申报的可读片段过滤，再比较三路召回。向量由输入提供，支持关系和实际权限需独立核实。",
    }


def route_pin(asset, components, path, policy):
    return digest(
        [
            asset["id"],
            asset["kind"],
            asset["tenant"],
            asset["sensitive"],
            sha256(binary(asset["base64"])),
            [components[k] for k in path],
            policy,
        ]
    )


def boundary(d):
    fields(d, "materials components routes policy")
    components = index(d["components"], hi=50)
    for c in components.values():
        fields(c, "id tenant zone endpoint")
        code(c["tenant"])
        checksum(c["endpoint"])
    assets = index(d["materials"], hi=50)
    routes = index(d["routes"], hi=50)
    check(routes.keys() == assets.keys(), "逐件指定唯一流向")
    policy = fields(d["policy"], "tenant revision network egress offline observation")
    tenant = code(policy["tenant"])
    code(policy["revision"])
    network = boolean(policy["network"])
    outgoing = boolean(policy["egress"])
    offline = boolean(policy["offline"])
    records = []
    issues = []
    for key, asset in assets.items():
        fields(asset, "id tenant kind base64 sensitive")
        kind = choice(
            asset["kind"], ("drawing", "mask", "text", "link", "voice", "image")
        )
        sensitive = boolean(asset["sensitive"])
        route = fields(routes[key], "id path permission")
        path = rows(route["path"], 2, 32)
        check(all(code(k) in components for k in path), "未知端点")
        check(components[path[0]]["zone"] == "local", "需从本机开始")
        pin = route_pin(asset, components, path, policy)
        evidence = film_boundary(
            {
                "components": [components[k] for k in dict.fromkeys(path)],
                "flows": [
                    {"src": a, "dst": b, "sensitive": sensitive}
                    for a, b in itertools.pairwise(path)
                ],
                "offline": offline,
                "observation": policy["observation"],
            }
        )
        reasons = evidence["risks"]
        if code(asset["tenant"]) != tenant or any(
            components[k]["tenant"] != tenant for k in path
        ):
            reasons.append("租户冲突")
        remote = any(components[k]["zone"] != "local" for k in path)
        if remote and not (network and outgoing and not offline):
            reasons.append("不允许网络流出")
        if route["permission"] != pin:
            reasons.append("本件授权摘要缺失或失效")
        records.append(
            {
                "id": key,
                "kind": kind,
                "pin": pin,
                "hops": evidence["hops"],
                "issues": reasons,
            }
        )
        issues.extend(f"{key} {s}" for s in reasons)
    return {
        "issues": issues,
        "materials": records,
        "sent": [],
        "dispatch": False,
        "fallback": "local-readonly" if issues else None,
        "scope": "只读复核。按原件字节、逐跳端点摘要、租户和策略版本对照许可。声明摘要不能代替实际授权或网络取证。",
    }
