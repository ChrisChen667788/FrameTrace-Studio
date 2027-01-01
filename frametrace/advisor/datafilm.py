"""Evidence-first operations for model release and comparison films.

No account or filesystem access. All frame intervals are half-open.
"""

import hashlib
import itertools
import json
import re
import unicodedata
from collections import Counter
from datetime import date
from fractions import Fraction
from functools import wraps
from html import escape
from math import ceil
from statistics import median
from urllib.parse import urlsplit

ACTIONS = {}
LABELS = {
    "measured": "当前实测",
    "historical-local": "历史本地",
    "vendor-reported": "厂商披露",
    "fixture": "测试样例",
    "illustrative": "示意",
    "planned": "规划目标",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def action(title, hint, tags, links, /, **example):
    def register(fn):
        @wraps(fn)
        def run(d):
            check(
                type(d) is dict and d.keys() == example.keys(),
                "请按样例填入完整参数，不要增加额外字段",
            )
            try:
                result = fn(d)
                result.setdefault("ok", True)
                return result
            except (
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                ArithmeticError,
            ) as e:
                raise ValueError("请核对条目、类型和数值范围") from e

        ACTIONS[fn.__name__] = {
            "title": title,
            "hint": hint,
            "tags": tags.split(),
            "upstream": links.split(),
            "example": json.loads(json.dumps(example)),
            "requires": list(example),
            "run": run,
        }
        return run

    return register


def text(s, n=96):
    check(
        type(s) is str
        and 0 < len(s) <= n
        and s == s.strip()
        and not re.search(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", s),
        "请输入有效单行文字",
    )
    return s


def code(s):
    check(re.fullmatch(r"[\w-][\w.-]{0,47}", text(s)), "请使用简短代号")
    return s


def num(v, lo=0, hi=10**12):
    check(type(v) in (int, float) and lo <= v <= hi, "数字超出范围")
    return v


def integer(v, lo=0, hi=10**9):
    check(type(v) is int and lo <= v <= hi, "整数超出范围")
    return v


def boolean(v):
    check(type(v) is bool, "请提供布尔值")
    return v


def choice(v, opts):
    check(text(v) in opts, "选项不在允许范围")
    return v


def rows(v, lo=1, hi=500):
    check(type(v) is list and lo <= len(v) <= hi, "条目数量超出范围")
    return v


def index(items, key="id", lo=1, hi=500):
    r = {}
    for a in rows(items, lo, hi):
        k = code(a[key])
        check(k not in r, "条目标识重复")
        r[k] = a
    return r


def digest(item):
    return hashlib.sha256(
        json.dumps(
            item,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def pointer(obj, path):
    check(
        text(path, 180).startswith("/") and not re.search(r"~(?![01])", path),
        "无效 JSON 指针",
    )
    for k in path[1:].split("/"):
        k = k.replace("~1", "/").replace("~0", "~")
        if type(obj) is list:
            check(re.fullmatch("0|[1-9][0-9]{0,7}", k), "数组下标无效")
            k = int(k)
        else:
            check(type(obj) is dict, "不能继续读取标量")
        obj = obj[k]
    return obj


@action(
    "核验屏幕指标来源",
    "核对内嵌证据与指标原值，给实测、历史、演示及计划加上可见标签。",
    "模型发布片 指标来源 历史实测 证据分级 JSON指针",
    "n045 n047",
    documents={"run": {"samples": [8]}},
    metrics=[
        {
            "id": "count",
            "value": 8,
            "unit": "例",
            "label": "评测样本",
            "source": {"file": "run", "pointer": "/samples/0"},
            "evidence": {"category": "fixture", "caption": "教学样本"},
        }
    ],
)
def film_sources(d):
    docs = d["documents"]
    check(type(docs) is dict, "请提供嵌入式证据表")
    hashes = {code(k): digest(v) for k, v in docs.items()}
    out = []
    for k, m in index(d["metrics"], hi=100).items():
        e = m["evidence"]
        category = choice(e["category"], LABELS)
        context = [LABELS[category], text(e["caption"])]
        if category in ("measured", "historical-local"):
            context.extend(
                text(e[i], 48)
                for i in ("date", "model", "hardware", "workload", "boundary")
            )
            check(
                date.fromisoformat(e["date"]).isoformat() == e["date"],
                "请填完整实测日期",
            )
            check("source" in m, "实测需来源与指针")
        ref = None
        if category == "vendor-reported":
            url = urlsplit(text(e["url"], 400))
            check(
                url.scheme == "https"
                and url.hostname
                and not url.username
                and not url.password,
                "需要厂商原始公开链接",
            )
            context.append(url.hostname)
            ref = e["url"]
        if "source" in m:
            s = m["source"]
            name = code(s["file"])
            check(
                num(pointer(docs[name], s["pointer"])) == num(m["value"]),
                "屏幕数值与来源不一致",
            )
            ref = {"document": name, "pointer": s["pointer"], "sha256": hashes[name]}
        out.append(
            {
                "id": k,
                "category": category,
                "label": text(m["label"]),
                "value": num(m["value"]),
                "unit": text(m["unit"], 24),
                "caption": " · ".join(context),
                "ref": ref,
            }
        )
    return {
        "metrics": out,
        "review": "仅核对所供数据。厂商身份、测量真实性与发布范围仍需人工复核。",
    }


TOPICS = [
    {
        "id": f"m{i}",
        "topic": t,
        "category": "fixture",
        "weight": w,
        "caption": "教学样例",
    }
    for i, (t, w) in enumerate([("训练曲线", 3), ("评分复核", 2), ("串行时延", 4)], 1)
]


@action(
    "按受众初选证据点",
    "按受众权重去重，分开呈现实证、示意和待开发目标。",
    "受众选题 卖点筛选 证据点 发布会",
    "n045",
    audience="工程师",
    candidates=[
        {**t, "scores": {"工程师": t["weight"]}, "evidence": "R" + str(i)}
        for i, t in enumerate(TOPICS, 1)
    ],
)
def film_shortlist(d):
    selected = {}
    skipped = {}
    audience = text(d["audience"])
    for k, c in index(d["candidates"]).items():
        topic = text(c["topic"], 32)
        category = choice(c["category"], LABELS)
        if not c.get("evidence") or audience not in c["scores"]:
            skipped[k] = "缺少证据索引或受众评分"
            continue
        weight = integer(c["scores"][audience], 1, 100)
        key = unicodedata.normalize("NFKC", topic).casefold().replace(" ", "")
        if key in selected:
            if selected[key]["weight"] >= weight:
                skipped[k] = "同题已有更高或相同评分"
                continue
            skipped[selected[key]["id"]] = "已由更高分同题替换"
        selected[key] = {
            "id": k,
            "topic": topic,
            "weight": weight,
            "caption": text(c["caption"]),
            "category": category,
            "evidence": code(c["evidence"]),
        }
    order = sorted(selected.values(), key=lambda c: -c["weight"])
    check(len(order) >= 3, "至少需要三类可追溯的独立选题")
    skipped.update({c["id"]: "超出五项" for c in order[5:]})
    groups = {"evidence": [], "demo": [], "planned": [], "vendor": []}
    for c in order[:5]:
        groups[
            {
                "planned": "planned",
                "fixture": "demo",
                "illustrative": "demo",
                "vendor-reported": "vendor",
            }.get(c["category"], "evidence")
        ].append(c["id"])
    return {
        "topics": order[:5],
        "groups": groups,
        "skipped": [{"id": k, "reason": v} for k, v in skipped.items()],
    }


@action(
    "生成检查点曲线",
    "保留实际步距，用帧点控制折线显现。最低损失仅代表当前序列。",
    "训练曲线 验证损失 检查点 loss LoRA 微调",
    "n050 n052",
    series="validation",
    category="fixture",
    frames=90,
    points=[[0, 1.9], [10, 1.3], [40, 0.8], [50, 0.9]],
)
def film_checkpoints(d):
    title = (
        {"validation": "验证损失", "train": "训练损失"}[d["series"]]
        + " · "
        + LABELS[d["category"]]
    )
    pairs = [
        (integer(x), num(y))
        for x, y in (rows(a, 2, 2) for a in rows(d["points"], 2, 1200))
    ]
    frames = integer(d["frames"], len(pairs), 100000)
    first, last = pairs[0][0], pairs[-1][0]
    ceiling = max(y for _, y in pairs) or 1
    prev = -1
    keys = []
    for i, (step, loss) in enumerate(pairs):
        check(not i or pairs[i - 1][0] < step, "检查点必须按步数递增")
        ratio = (step - first) / (last - first)
        frame = min(frames - len(pairs) + i, max(prev + 1, round((frames - 1) * ratio)))
        keys.append(
            {
                "step": step,
                "loss": loss,
                "frame": frame,
                "x": round(56 + 848 * ratio, 3),
                "y": round(468 - 378 * loss / ceiling, 3),
            }
        )
        prev = frame
    best = min(keys, key=lambda k: k["loss"])
    points = " ".join(f"{a['x']},{a['y']}" for a in keys)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="960" height="540" fill="#13202c"/><text x="56" y="52" fill="white" font-size="25">{title} · 最低点 {best["step"]} / {best["loss"]}</text><path d="M56 80V468H910" stroke="#768799" fill="none"/><polyline fill="none" stroke="#68dfd0" stroke-width="5" points="{points}"/><circle fill="#ffbf69" r="9" cx="{best["x"]}" cy="{best["y"]}"/><text x="56" y="510" fill="white">{first}</text><text x="904" y="510" fill="white" text-anchor="end">{last} 步</text></svg>'
    return {
        "svg": svg,
        "keys": keys,
        "best": best,
        "title": title,
        "warning": "损失值不可代替任务准确率",
    }


def rate(n, total):
    return {"count": n, "total": total, "ratio": n / total if total else None}


@action(
    "绘制评测样本矩阵",
    "按样本逐格着色，分别展示判分覆盖、任务准确率与评分器回放一致率。",
    "模型准确率 样本矩阵 回放一致率 评分器 评测集",
    "n050 n052",
    samples=[
        {"id": "A", "correct": True, "replay": True},
        {"id": "B", "correct": False, "replay": False},
        {"id": "C", "correct": None, "replay": None},
    ],
)
def film_scores(d):
    samples = index(d["samples"], hi=2000)
    scored = correct = replayed = agreed = 0
    cells = []
    for i, (k, s) in enumerate(samples.items()):
        a, b = s["correct"], s["replay"]
        if a is None:
            check(b is None, "未判分样本不可参加回放")
        else:
            scored += 1
            correct += boolean(a)
            if b is not None:
                replayed += 1
                agreed += boolean(b) == a
        cells.append(
            {
                "id": k,
                "row": i // 20,
                "col": i % 20,
                "color": {None: "#64748b", True: "#21bb96", False: "#ef805a"}[a],
                "label": {None: "未判", True: "正确", False: "错误"}[a],
            }
        )
    return {
        "cells": cells,
        "accuracy": rate(correct, scored),
        "coverage": rate(scored, len(samples)),
        "agreement": rate(agreed, replayed),
    }


SCOPE = {
    "model": "Demo-Q",
    "hardware": "Demo-X",
    "quant": "Q4",
    "workload": "短问答",
    "concurrency": 1,
}


@action(
    "核算串行请求耗时",
    "独立计算首词与总耗时分位数，截断和失败单列，吞吐按总耗时加权。",
    "首词延迟 TTFT 吞吐 tokens 推理速度 性能测试",
    "n045 n050",
    runs=[
        {
            "id": f"r{i}",
            "scope": SCOPE,
            "status": status,
            "ttft_ms": 200,
            "total_ms": ms,
            "tokens": 24,
        }
        for i, (ms, status) in enumerate(
            [(1200, "ok"), (1800, "ok"), (2200, "truncated")]
        )
    ],
)
def film_throughput(d):
    counts = Counter()
    scope = None
    first = []
    total = []
    tokens = 0
    for a in index(d["runs"]).values():
        s = a["scope"]
        for k in ("hardware", "quant", "workload", "model"):
            text(s[k])
        integer(s["concurrency"], 1, 1)
        check(scope is None or s == scope, "仅支持同条件串行请求")
        scope = s
        status = choice(a["status"], ("ok", "failed", "truncated"))
        counts[status] += 1
        t = num(a["total_ms"], 0.0001)
        if status == "failed" and a["ttft_ms"] is None:
            continue
        f = num(a["ttft_ms"], 0, t)
        n = integer(a["tokens"], 1 if status == "ok" else 0)
        if status == "ok":
            first.append(f)
            total.append(t)
            tokens += n
    check(total, "没有可用结果")

    def stats(values):
        x = sorted(values)
        return {
            "p50": x[ceil(0.5 * len(x)) - 1],
            "p95": x[ceil(0.95 * len(x)) - 1],
            "max": x[-1],
        }

    return {
        "valid": len(total),
        "failed": counts["failed"],
        "truncated": counts["truncated"],
        "scope": scope,
        "ttft_ms": stats(first),
        "total_ms": stats(total),
        "tokens_per_second": tokens * 1000 / sum(total),
        "basis": "有效输出词元除以有效请求总秒数，包含首词等待。仅代表本组串行请求。",
    }


@action(
    "同题盲测配对",
    "按题目指纹配对，保留截断、缺票、延迟差和不可比原因。",
    "日常模型比较 同题盲测 双盲偏好 截断 答案对比",
    "n045 n050",
    left=[{"id": "Q1", "prompt": "示例题", "status": "ok", "ms": 760}],
    right=[{"id": "Q1", "prompt": "示例题", "status": "ok", "ms": 880}],
    votes=[
        {"id": "Q1", "judge": "J01", "blind": True, "independent": True, "pick": "tie"}
    ],
    min_votes=1,
)
def film_compare(d):
    a, b = index(d["left"], lo=0), index(d["right"], lo=0)
    check(a or b, "需要至少一侧回答")
    minimum = integer(d["min_votes"], 1, 100)
    votes = {}
    pairs = []
    preference = Counter(left=0, right=0, tie=0)
    for v in rows(d["votes"], 0, 1500):
        k = code(v["id"])
        check(k in a or k in b, "投票没有对应题目")
        ballots = votes.setdefault(k, {})
        j = unicodedata.normalize("NFKC", code(v["judge"])).casefold()
        check(j not in ballots, "同题重复评审")
        ballots[j] = (
            choice(v["pick"], preference)
            if boolean(v["blind"]) and boolean(v["independent"])
            else None
        )
    for k in sorted(a.keys() | b.keys()):
        p = {"id": k, "issues": [], "delta_ms": None}
        if k not in a or k not in b:
            p["issues"].append("缺一侧回答")
        else:
            if text(a[k]["prompt"], 2048) != text(b[k]["prompt"], 2048):
                p["issues"].append("题面不一致")
            contracts = [a[k].get("contract"), b[k].get("contract")]
            p["declared_contracts"] = all(x is not None for x in contracts)
            if any(x is not None for x in contracts):
                if None in contracts:
                    p["issues"].append("一侧缺少同题约定")
                else:
                    for item in contracts:
                        check(
                            type(item) is dict
                            and set(item)
                            == {
                                "brief_sha256",
                                "currency",
                                "cap_minor",
                                "used_minor",
                                "licensed",
                            }
                            and type(item["brief_sha256"]) is str
                            and re.fullmatch("[0-9a-f]{64}", item["brief_sha256"])
                            and item["currency"] in ("CNY", "USD", "EUR"),
                            "缺少同题约定、素材摘要或费用单位",
                        )
                        if integer(item["used_minor"]) > integer(item["cap_minor"]):
                            p["issues"].append("本题超支")
                        if not boolean(item["licensed"]):
                            p["issues"].append("缺少使用许可")
                    if any(
                        contracts[0][f] != contracts[1][f]
                        for f in ("brief_sha256", "currency", "cap_minor")
                    ):
                        p["issues"].append("素材、币种或预算上限不一致")
            for side, row in (("左", a[k]), ("右", b[k])):
                status = choice(row["status"], ("ok", "truncated", "failed"))
                if status != "ok":
                    p["issues"].append(
                        side + ("侧截断" if status == "truncated" else "侧失败")
                    )
            if not p["issues"]:
                p["delta_ms"] = num(b[k]["ms"]) - num(a[k]["ms"])
        valid = [v for v in votes.get(k, {}).values() if v]
        p["independent_votes"] = len(valid)
        if len(valid) < minimum:
            p["issues"].append("独立盲票不足")
        if not p["issues"]:
            preference.update(valid)
        pairs.append(p)
    return {
        "ok": all(not p["issues"] for p in pairs),
        "pairs": pairs,
        "preference": dict(preference),
        "comparable": sum(not p["issues"] for p in pairs),
        "budget_comparable": sum(
            bool(p.get("declared_contracts")) and not p["issues"] for p in pairs
        ),
        "external_win_rate_verified": False,
        "basis": "右侧耗时减左侧耗时。独立与盲评身份由输入声明，需人工复核。",
    }


@action(
    "回放智能体执行链",
    "按帧连接授权、调用、重试和独立验收，逐个请求核对状态。",
    "智能体轨迹 Agent 工具调用 重试 独立验收",
    "n050 n056",
    events=[
        {"id": "job", "actor": a, "kind": k, "frame": 10 * i}
        for i, (k, a) in enumerate(
            [
                ("request", "A"),
                ("authorize", "B"),
                ("execute", "A"),
                ("fail", "A"),
                ("retry", "A"),
                ("execute", "A"),
                ("success", "A"),
                ("accept", "C"),
            ]
        )
    ],
)
def film_trace(d):
    allowed = {
        None: ["request"],
        "request": ["authorize"],
        "authorize": ["execute"],
        "execute": ["fail", "success"],
        "fail": ["retry"],
        "retry": ["execute"],
        "success": ["accept"],
        "accept": [],
    }
    nodes = []
    edges = []
    latest = {}
    authors = {}
    counts = Counter()
    last = -1
    for i, e in enumerate(rows(d["events"])):
        f = integer(e["frame"])
        k = code(e["id"])
        actor = code(e["actor"])
        kind = code(e["kind"])
        check(f >= last, "事件帧必须按序")
        last = f
        prev = latest.get(k)
        check(kind in allowed[prev["kind"] if prev else None], "请求状态跨步或未经授权")
        if kind == "accept":
            check(actor not in authors[k], "验收人需独立于本次制作")
        authors.setdefault(k, set()).add(actor)
        if prev:
            edges.append([prev["node"], i])
        node = {"node": i, "id": k, "actor": actor, "frame": f, "kind": kind}
        latest[k] = node
        nodes.append(node)
        counts[kind] += 1
    pending = [k for k, v in latest.items() if v["kind"] != "accept"]
    return {
        "ok": not pending,
        "nodes": nodes,
        "edges": edges,
        "pending": pending,
        "retries": counts["retry"],
        "failed": counts["fail"],
        "succeeded": counts["success"],
        "accepted": counts["accept"],
    }


@action(
    "检查检索与引用链",
    "分离检索命中、有效引用和声明支持度。支持关系由复核记录提供。",
    "检索增强 RAG 引用溯源 检索命中 漏引",
    "n045 n050",
    permitted=["D1", "D2"],
    retrieved=["D1", "D2"],
    claims=[{"id": "A", "support": ["D1"], "cited": ["D1"]}],
)
def film_citations(d):
    def ids(values):
        s = {code(k) for k in rows(values, 0)}
        check(len(s) == len(values), "文档重复")
        return s

    allowed = ids(d["permitted"])
    found = ids(d["retrieved"])
    check(found <= allowed, "检索集合包含未授权文档")
    relevant = set()
    missing = []
    edges = []
    good = 0
    for k, v in index(d["claims"]).items():
        refs, proof = ids(v["cited"]), ids(v["support"])
        check(refs <= found and proof <= allowed, "引用未检索或未授权文档")
        relevant.update(proof)
        if not refs & proof:
            missing.append(k)
        for r in sorted(refs):
            good += r in proof
            edges.append({"document": r, "claim": k, "supported": r in proof})
            check(len(edges) <= 3000, "请按章节拆分引用")
    return {
        "ok": not missing and good == len(edges),
        "recall": rate(len(relevant & found), len(relevant)),
        "citations": rate(good, len(edges)),
        "unsupported": missing,
        "edges": edges,
    }


@action(
    "审查端云数据边界",
    "逐跳标注位置，跨域敏感数据与缺少证据的离线宣传单独拦截。",
    "端侧推理 离线部署 隐私审查 数据流向 云端",
    "n045 n050",
    components=[{"id": "A", "zone": "local"}, {"id": "B", "zone": "local"}],
    flows=[{"src": "A", "dst": "B", "sensitive": True}],
    offline=True,
    observation="R1",
)
def film_boundary(d):
    zones = {
        k: choice(r["zone"], ("local", "intranet", "cloud", "unknown"))
        for k, r in index(d["components"]).items()
    }
    hops = []
    risks = []
    for r in rows(d["flows"]):
        a, b = code(r["src"]), code(r["dst"])
        u, v = zones.get(a, "unknown"), zones.get(b, "unknown")
        hops.append({"src": a, "dst": b, "zones": [u, v], "crossing": u != v})
        if "unknown" in (u, v):
            risks.append(f"{a}→{b} 位置不明")
        if boolean(r["sensitive"]) and u != v:
            risks.append(f"{a}→{b} 敏感跨域")
    if boolean(d["offline"]):
        if set(zones.values()) != {"local"}:
            risks.append("包含非本机组件")
        if not d["observation"]:
            risks.append("缺少离线观察记录")
        else:
            code(d["observation"])
    return {
        "ok": not risks,
        "hops": hops,
        "risks": risks,
        "review": "依据申报的组件与观察编号，仍需独立审查网络记录。",
    }


@action(
    "编排品牌与证据分镜",
    "按权重分配整帧，片头片尾各保留两秒，支持送入四轨草剪。",
    "数据片分镜 品牌片 发布片 时间分配 证据章节",
    "n045",
    brand="模型工坊",
    closing="模型工坊",
    seconds=30,
    topics=TOPICS,
)
def film_storyboard(d):
    brand = text(d["brand"], 26)
    check(brand == d["closing"], "收尾品牌不一致")
    fps = 24
    frames = integer(d["seconds"], 1, 1800) * fps
    topics = index(d["topics"], lo=3, hi=5)
    weights = [integer(t["weight"], 1, 100) for t in topics.values()]
    extra = frames - 96 - 48 * len(weights)
    check(extra >= 0, "每章至少两秒")
    shares = [Fraction(extra * w, sum(weights)) for w in weights]
    lengths = [48 + int(x) for x in shares]
    for i in sorted(range(len(lengths)), key=lambda i: -(shares[i] % 1))[
        : frames - 96 - sum(lengths)
    ]:
        lengths[i] += 1
    cuts = []
    brief = []

    def add(label, n, k=None, ref=None):
        check(
            n <= 1440 and len(label) <= 68 and not re.search("[。！？!?]", label),
            "单镜超过草剪上限或文案含分句符号，请拆分",
        )
        start = cuts[-1]["end"] if cuts else 0
        cuts.append(
            {
                "id": f"C{len(cuts) + 1:03}",
                "start": start,
                "end": start + n,
                "frames": n,
                "claim": k,
                "evidence": ref,
                "label": label,
            }
        )
        brief.append(label)

    add(brand + " · 开场", 48)
    for (k, t), n in zip(topics.items(), lengths):
        add(
            f"{text(t['topic'], 32)} · {LABELS[t['category']]} · {text(t['caption'], 32)}",
            n,
            k,
            code(t.get("evidence", k)),
        )
    add(brand + " · 查阅证据", 48)
    return {
        "cuts": cuts,
        "frames": frames,
        "fps": fps,
        "n045": {
            "goal": brand + " 证据复核",
            "brief": "\n".join(brief),
            "audience": "工程师",
            "chapter": len(cuts),
            "seconds": 0,
            "target": d["seconds"],
        },
        "review": "简报可另起草剪。精确时长以 cuts 为准，导入草剪会按旁白重新估时。",
    }


@action(
    "追踪跨镜对象与状态",
    "验证对象色标、变化触发与有向链路，并生成逐项揭示参数。",
    "对象连续性 镜头卡 流程箭头 状态触发 跨镜",
    "n050 n056",
    shots=[
        {
            "id": "C002",
            "frames": 72,
            "objects": [
                {"id": "问题", "color": "#22bbcc", "state": "已输入"},
                {"id": "索引", "color": "#efaa44", "state": "待查"},
            ],
            "path": ["问题", "索引"],
            "trigger": "输入",
        }
    ],
)
def film_shots(d):
    states = {}
    changes = []
    overlays = []
    for cut, s in index(d["shots"], hi=100).items():
        check(re.fullmatch("C[0-9]{3}", cut), "镜号采用 C001 格式")
        present = index(s["objects"], hi=24)
        for k, obj in present.items():
            color = obj["color"].lower()
            check(re.fullmatch("#[0-9a-f]{6}", color), "对象颜色无效")
            state = text(obj["state"])
            if k in states:
                old, prior = states[k]
                check(color == old, "同一对象跨镜换色")
                if state != prior:
                    changes.append(
                        {
                            "cut": cut,
                            "id": k,
                            "before": prior,
                            "after": state,
                            "trigger": text(s["trigger"]),
                        }
                    )
            states[k] = (color, state)
        path = rows(s["path"], 2, 24)
        check(
            all(k in present for k in path)
            and all(a != b for a, b in itertools.pairwise(path)),
            "箭头悬空或自连",
        )
        n = integer(s["frames"], len(path), 1440)
        overlays.append(
            {
                "cut": cut,
                "kind": "流程",
                "ink": [],
                "items": path,
                "in": 0,
                "gap": min(72, n // len(path)),
                "y": 120,
            }
        )
    return {
        "changes": changes,
        "n050": overlays,
        "review": "按镜号关联已有草剪，长流程仍需遮挡复核",
    }


@action(
    "排版横竖版指标卡",
    "输出两份独立排版 SVG，标题、数字与来源语境保持可编辑。",
    "数字美术 SVG 排版 竖版 海报 指标卡",
    "n049 n051",
    title="已评测样本",
    metric="128 例",
    category="fixture",
    caption="单机演示",
)
def film_typography(d):
    strings = [
        text(d["title"]),
        text(d["metric"]),
        LABELS[d["category"]] + " · " + text(d["caption"]),
    ]
    output = {}
    for name, w, h, align, ys, sizes in [
        ("wide", 1920, 1080, "start", [275, 650, 836], [68, 240, 46]),
        ("portrait", 1080, 1920, "middle", [536, 1010, 1260], [56, 180, 42]),
    ]:
        x = w // 2 if align == "middle" else 135
        body = []
        for s, y, target in zip(strings, ys, sizes):
            em = sum(0.70 if a.isascii() else 1.08 for a in s)
            size = min(target, int((w * 0.82) / em))
            check(size >= target * 0.62, "文字过长，请精简后重排")
            body.append(
                f'<text x="{x}" y="{y}" text-anchor="{align}" font-size="{size}" fill="{"#65e7c2" if target > 100 else "#f4f6ff"}" textLength="{round(size * em)}" lengthAdjust="spacingAndGlyphs">{escape(s)}</text>'
            )
        output[name] = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}"><rect fill="#111a25" width="{w}" height="{h}"/>{"".join(body)}</svg>'
        )
    return dict(**output, review="采用估算字宽，请在目标设备复核字体和安全区")


def fps(d):
    v = text(d["fps"], 24)
    check(
        re.fullmatch(r"[1-9][0-9]{0,7}(/[1-9][0-9]{0,6})?", v), "帧率需要整数或分数文本"
    )
    f = Fraction(v)
    check(1 <= f <= 240, "帧率超出范围")
    return f


def nearest(f):
    return int(f + Fraction(1, 2))


@action(
    "生成双语字幕与送读稿",
    "同一帧窗生成中英 SRT，按最长术语匹配送读音并标记疑似超时。",
    "中英字幕 补录 术语校音 旁白 SRT",
    "n057 n058",
    fps="24",
    frames=144,
    terms={"AI": "诶艾", "AI Studio": "诶艾工作室"},
    cues=[{"start": 0, "end": 96, "zh": "打开 AI Studio", "en": "Open AI Studio"}],
)
def film_dubbing(d):
    f = fps(d)
    n = integer(d["frames"], 1)

    def stamp(frame):
        t = nearest(1000 * frame / f)
        check(t < 360000000, "请拆分长片")
        return (
            f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02},{t % 1000:03}"
        )

    terms = d["terms"]
    check(type(terms) is dict and len(terms) <= 150, "术语表格式无效")
    for k, v in terms.items():
        text(k, 48)
        text(v, 60)
    regex = (
        re.compile("|".join(map(re.escape, sorted(terms, key=len, reverse=True))))
        if terms
        else None
    )
    prev = 0
    files = {"zh": [], "en": []}
    takes = []
    for i, c in enumerate(rows(d["cues"]), 1):
        a = integer(c["start"], prev, n - 1)
        b = integer(c["end"], a + 1, n)
        prev = b
        for lang, lines in files.items():
            line = text(c[lang], 350)
            check(
                "-->" not in line and not re.search(r"[<>]", line),
                "字幕中请移除控制标记",
            )
            lines.append(f"{i}\n{stamp(a)} --> {stamp(b)}\n{line}\n")
        read = regex.sub(lambda m: terms[m[0]], c["zh"]) if regex else c["zh"]
        check(len(read) <= 750, "术语扩展过长")
        estimate = max(len(re.sub(r"\s", "", read)) / 4.5, len(c["en"]) / 17)
        takes.append(
            {
                "cue": i,
                "read": read,
                "start": a,
                "end": b,
                "estimated_seconds": round(estimate, 3),
                "review": estimate > (b - a) / f,
            }
        )
    return {
        "srt": {k: "\n".join(v) for k, v in files.items()},
        "takes": takes,
        "retake": [t["cue"] for t in takes if t["review"]],
        "basis": "估算中文每秒 4.5 字及英文每秒 17 字符，最终以录音为准",
    }


@action(
    "校准语音到动作帧",
    "以音轨样点与分数帧率求最近帧，按词序定位需要复听的动作。",
    "词首对齐 样点 时基 动作锚 语音同步",
    "n060",
    fps="30000/1001",
    hz=48000,
    frames=180,
    tolerance=1,
    words=[{"id": "W1", "word": "开始", "sample": 48000, "action": 31}],
)
def film_anchor(d):
    f = fps(d)
    hz = integer(d["hz"], 8000, 384000)
    n = integer(d["frames"], 1)
    tol = integer(d["tolerance"], 0, 12)
    out = []
    last = -1
    for k, w in index(d["words"]).items():
        sample = integer(w["sample"], last + 1, 10**12)
        last = sample
        exact = sample * f / hz
        check(exact < n, "样点在镜外")
        target = min(n - 1, nearest(exact))
        delta = integer(w["action"], 0, n - 1) - target
        out.append(
            {
                "id": k,
                "word": text(w["word"]),
                "nearest": target,
                "shift": -delta,
                "error_ms": round(float((w["action"] - exact) * 1000 / f), 4),
                "review": abs(delta) > tol,
            }
        )
    return {
        "ok": not any(a["review"] for a in out),
        "anchors": out,
        "listen": [a["id"] for a in out if a["review"]],
    }


@action(
    "核算预跑与分批预算",
    "按冷启动和稳态中位数估算时间，保护成片空间，显存或磁盘不足时停止。",
    "渲染预算 冷启动 显存 分批渲染 磁盘空间",
    "n062",
    frames=720,
    frame_seconds=[4.2, 1.2, 1.3, 1.4],
    encode_fps=30,
    frame_bytes=4000000,
    free_bytes=3500000000,
    reserve_bytes=2000000000,
    output_bytes=100000000,
    vram_free_mb=6400,
    vram_peak_mb=4700,
    vram_reserve_mb=500,
)
def film_budget(d):
    n = integer(d["frames"], 1)
    cold, *rest = [num(t, 0.0001, 86400) for t in rows(d["frame_seconds"], 3, 500)]
    steady = median(rest)
    encode = n / num(d["encode_fps"], 0.0001, 10000)
    space = (
        integer(d["free_bytes"], 0, 10**16)
        - integer(d["reserve_bytes"], 0, 10**16)
        - integer(d["output_bytes"], 1, 10**16)
    )
    vram = (
        num(d["vram_free_mb"]) - num(d["vram_peak_mb"], 1) - num(d["vram_reserve_mb"])
    )
    cap = min(n, space // integer(d["frame_bytes"], 1, 10**12))
    reasons = []
    if cap < 1:
        reasons.append("工作空间不足一帧")
    if vram < 0:
        reasons.append("显存保护余量不足")
    if reasons:
        return {"ok": False, "issues": reasons, "batch": None}
    batches = ceil(n / cap)
    return {
        "batch": cap,
        "batches": batches,
        "last_batch": n - (batches - 1) * cap,
        "cold_s": cold,
        "steady_s": steady,
        "encode_s": encode,
        "total_s": batches * cold + (n - batches) * steady + encode,
        "available_bytes": space,
        "vram_margin_mb": vram,
        "assumptions": "每批重新冷启，分段编码并核准回收后才启动下一批。未测全片峰值。",
    }


STATE = {
    "id": "A",
    "value": 8,
    "unit": "例",
    "src": "Q",
    "dst": "R",
    "permission": "内部",
    "frame": 32,
}


@action(
    "精修前后技术一致性",
    "按对象比对字段、端点、数值、权限与时序，异常时保留原技术代理。",
    "代理精修 Seedance 对象一致性 技术真值 二次渲染",
    "n056 n064",
    proxy=[STATE],
    fine=[STATE],
)
def film_invariants(d):
    a = index(d["proxy"])
    b = index(d["fine"])
    changes = []
    for store in [a, b]:
        for r in store.values():
            for k in ("unit", "src", "dst", "permission"):
                text(r[k])
            num(r["value"], -(10**12))
            integer(r["frame"])
    for k in sorted(a.keys() | b.keys()):
        if k not in a or k not in b:
            changes.append({"id": k, "change": "新增对象" if k in b else "对象缺失"})
            continue
        for key in sorted(a[k].keys() | b[k].keys()):
            if (
                key not in a[k]
                or key not in b[k]
                or digest(a[k][key]) != digest(b[k][key])
            ):
                changes.append(
                    {
                        "id": k,
                        "field": text(key),
                        "change": "缺字段"
                        if key not in a[k] or key not in b[k]
                        else "内容差异",
                    }
                )
                check(len(changes) <= 3000, "差异过多，请分组复核")
    return {
        "ok": not changes,
        "changes": changes,
        "retain": "proxy" if changes else "fine",
        "review": "比较提交的技术状态，仍需检查画面是否正确表达。",
    }


LAYERS = {
    "model": ["visual"],
    "camera": ["visual"],
    "knowledge": ["labels", "review"],
    "narration": ["audio", "timing"],
    "captions": ["subtitles"],
    "font": ["labels", "subtitles"],
    "mask": ["composite"],
    "subtitle_timing": ["subtitles"],
    "engine": ["visual"],
    "timing": ["anchors", "subtitles"],
    "anchors": ["visual", "labels"],
    "visual": ["composite"],
    "labels": ["composite"],
    "audio": ["composite"],
    "subtitles": ["composite"],
    "composite": ["review"],
    "review": [],
}
DEPS = {
    "model": "M1",
    "camera": "C1",
    "knowledge": "K1",
    "narration": "V1",
    "captions": "S1",
    "engine": "E1",
    "timing": "T1",
}
EXTENDED_DEPS = DEPS.keys() | {"font", "mask", "subtitle_timing"}


@action(
    "增量重建与锁冲突",
    "按素材版本精确定位直接变更，沿层依赖传播并返回被锁定的冲突项。",
    "增量重渲染 字幕改稿 重建缓存 旁白变更 轨道锁",
    "n046 n061",
    shots=[
        {
            "id": "C001",
            "before": DEPS,
            "after": {**DEPS, "captions": "S2"},
            "locks": [],
        },
        {"id": "C002", "before": DEPS, "after": DEPS, "locks": ["model"]},
    ],
)
def film_redo(d):
    plans = []
    conflicts = []
    reuse = []
    for k, s in index(d["shots"]).items():
        a, b = s["before"], s["after"]
        check(
            a.keys() == b.keys() and a.keys() in (DEPS.keys(), EXTENDED_DEPS),
            "素材依赖不完整",
        )

        def revision(v):
            return checksum(v) if type(v) is str and len(v) == 64 else code(v)

        direct = {layer for layer in a if revision(a[layer]) != revision(b[layer])}
        dirty = set(direct)
        reasons = {layer: {layer} for layer in direct}
        queue = list(dirty)
        while queue:
            parent = queue.pop()
            for layer in LAYERS[parent]:
                why = reasons.setdefault(layer, set())
                if not reasons[parent] <= why:
                    why.update(reasons[parent])
                    dirty.add(layer)
                    queue.append(layer)
        locked = {choice(l, LAYERS) for l in rows(s["locks"], 0, len(LAYERS))}
        if dirty & locked:
            conflicts.append({"id": k, "locks": sorted(dirty & locked)})
        if not dirty:
            reuse.append(k)
        plans.append(
            {
                "id": k,
                "direct": sorted(direct),
                "rebuild": [l for l in LAYERS if l in dirty],
                "reasons": {
                    layer: sorted(reasons[layer])
                    for layer in LAYERS
                    if layer in reasons
                },
                "cache": "invalidated" if dirty else "unchanged_dependencies",
                "signature": digest(b),
            }
        )
    return {
        "ok": not conflicts,
        "plans": plans,
        "reuse": reuse,
        "conflicts": conflicts,
        "execute": [] if conflicts else [p["id"] for p in plans if p["rebuild"]],
        "review": "版本号须随内容变化，知识更新需人工复核关联口播与画面。",
    }


def checksum(v):
    check(re.fullmatch("[0-9a-f]{64}", v), "需 64 位小写十六进制摘要")
    return v


@action(
    "检验同机定位与画面变化",
    "复核同机 A→B→A 像素摘要、非空覆盖、运动预期和关键帧抽样。",
    "画面空帧 确定性 寻帧 回看 重复定位 静帧",
    "n064 n065",
    shots=[
        {
            "id": "C001",
            "frames": 48,
            "motion": True,
            "keyframes": [0, 47],
            "samples": [
                {"frame": i, "pixels": 1000, "hash": h * 64}
                for i, h in [(0, "a"), (47, "b"), (0, "a")]
            ],
        }
    ],
)
def film_seek(d):
    reports = []
    for k, s in index(d["shots"], hi=120).items():
        n = integer(s["frames"], 2)
        required = {integer(i, 0, n - 1) for i in rows(s["keyframes"])}
        seen = {}
        issues = set()
        data = rows(s["samples"], 3, 500)
        for entry in data:
            f = integer(entry["frame"], 0, n - 1)
            key = checksum(entry["hash"])
            pixels = integer(entry["pixels"])
            if not pixels:
                issues.add("空帧")
            if f in seen and seen[f] != (key, pixels):
                issues.add("定位不稳定")
            seen[f] = (key, pixels)
        a, b, c = [entry["frame"] for entry in data[:3]]
        if a != c or a == b:
            issues.add("缺少 A→B→A 复查")
        if boolean(s["motion"]) and len({v[0] for v in seen.values()}) < 2:
            issues.add("未观察到运动")
        missing = sorted(required - seen.keys())
        if missing:
            issues.add("关键帧漏检")
        reports.append(
            {
                "id": k,
                "missing": missing,
                "issues": sorted(issues),
                "coverage": rate(len(seen), n),
            }
        )
    return {
        "ok": not any(a["issues"] for a in reports),
        "reports": reports,
        "basis": "仅覆盖提交的同机样帧，不证明全片或跨机一致。",
    }


@action(
    "核对成片探针",
    "对照期望与探针摘要，检查画幅、编码、帧率、帧数、声音和尾点。",
    "媒体探针 成片质检 ffprobe 音画同步 音轨 母版",
    "n065 n066",
    target={
        "fps": "30000/1001",
        "width": 1920,
        "height": 1080,
        "frames": 300,
        "video": "h264",
        "audio": "aac",
        "hz": 48000,
        "tolerance_ms": 25,
    },
    probe={
        "fps": "30000/1001",
        "width": 1920,
        "height": 1080,
        "frames": 300,
        "video": "h264",
        "video_end_ms": 10010,
        "audio": {"codec": "aac", "hz": 48000, "end_ms": 10010},
        "container_end_ms": 10010,
    },
)
def film_delivery(d):
    target, p = d["target"], d["probe"]
    f = fps(target)
    actual = fps(p)
    checks = {}
    for field in ("width", "height", "frames"):
        checks[field] = integer(target[field], 1) == integer(p[field], 1)
    checks["fps"] = actual == f
    checks["video"] = code(target["video"]) == code(p["video"])
    tolerance = num(target["tolerance_ms"], 0, 1000)
    expected = float(1000 * target["frames"] / f)
    video = num(p["video_end_ms"], 0.0001)
    container = num(p["container_end_ms"], 0.0001)
    offsets = {
        "video_ms": video - expected,
        "container_ms": container - expected,
        "container_vs_video_ms": container - video,
    }
    audio = p.get("audio")
    if target["audio"] == "silent":
        checks["silence"] = audio is None
    elif audio is None:
        checks["audio"] = False
    else:
        checks["audio"] = code(target["audio"]) == code(audio["codec"])
        checks["hz"] = integer(target["hz"], 8000, 384000) == integer(
            audio["hz"], 8000, 384000
        )
        end = num(audio["end_ms"], 0.0001)
        offsets.update(
            audio_ms=end - expected,
            audio_vs_video_ms=end - video,
            audio_vs_container_ms=end - container,
        )
    checks.update({k: abs(v) <= tolerance for k, v in offsets.items()})
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "offsets": offsets,
        "failed": [k for k, v in checks.items() if not v],
        "basis": "同一时间原点的探针摘要，未直接解码或听审。",
    }


PARTS = ("project", "data", "video", "subtitles", "poster", "review")
RECEIPT = {
    v: {"sha256": f"{i + 10:x}" * 64, "revision": "R2"} for i, v in enumerate(PARTS)
}


@action(
    "整理本地交接清单",
    "核对源件快照、六类接管物、修订、听审和画审，输出本地交接摘要。",
    "源码交接 产物核验 发布检查 封面 README 视频交付",
    "n066 n067",
    revision="R2",
    before={"script": "a" * 64},
    after={"script": "a" * 64},
    expected=RECEIPT,
    received=RECEIPT,
    review={"heard": True, "watched": True, "revision": "R2"},
)
def film_handoff(d):
    rev = code(d["revision"])
    violations = []
    a = d["before"]
    b = d["after"]
    check(a and type(a) is dict and type(b) is dict, "缺少源件快照")
    for k in sorted(a.keys() | b.keys()):
        if k not in a or k not in b or checksum(a[k]) != checksum(b[k]):
            violations.append("源件差异 " + code(k))
    for group in (d["expected"], d["received"]):
        check(type(group) is dict and group.keys() <= set(PARTS), "仅接收规定的交接物")
    manifest = []
    for part in PARTS:
        e = d["expected"].get(part)
        r = d["received"].get(part)
        if not e or not r:
            violations.append("缺少 " + part)
            continue
        if not (
            rev == code(e["revision"]) == code(r["revision"])
            and checksum(e["sha256"]) == checksum(r["sha256"])
        ):
            violations.append("修订或摘要不符 " + part)
        else:
            manifest.append({"role": part, "revision": rev, "sha256": r["sha256"]})
    review = d["review"]
    if not (
        boolean(review["heard"])
        and boolean(review["watched"])
        and review["revision"] == rev
    ):
        violations.append("须按交付修订完成听审和画审")
    return {
        "ok": not violations,
        "manifest": manifest,
        "issues": violations,
        "published": False,
        "status": "暂缓接管" if violations else "本地清单匹配，待接收方确认",
        "basis": "仅对照声明摘要和审片记录，不代替源件验证、客户签收或公开发布。",
    }
