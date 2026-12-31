"""Typed teaching facts and ordered transactions. No order, booking or external call."""

import re
from datetime import date
from fractions import Fraction

from ..advisor import cases_power as legacy
from ..advisor.cases_core import (
    amount,
    decimal,
    digest,
    enum,
    integer,
    items,
    need,
    rows,
    sha,
    text,
    token,
)
from .common import artifact, binary, fields, pcm, sha256

LABELS = {
    "measured": "实测",
    "replay": "交易回放",
    "simulated": "模拟",
    "assumed": "教学假设",
}
SCALE = {"MWh": 1, "kWh": 1000}


def _identifier(r):
    return token(r["site"]), date.fromisoformat(text(r["date"])).isoformat()


def origins(d):
    fields(d, "sources shots")
    facts = {}
    refs = []
    for key, s in rows(d["sources"]).items():
        fields(s, "id site date metric value unit kind auditor page line quote")
        site, day = _identifier(s)
        metric = text(s["metric"], 48)
        qty = decimal(amount(s["value"]))
        unit = enum(s["unit"], ["MWh", "kWh", "CNY", "CNY/MWh", "CNY/kWh", "MW", "kW"])
        kind = enum(s["kind"], LABELS)
        auditor = token(s["auditor"])
        page, line = integer(s["page"], 1), integer(s["line"], 1)
        quote = text(s["quote"], 500)
        need(
            metric in quote
            and re.search(
                r"(?<![.\d+\-])"
                + re.escape(str(s["value"]))
                + r"\s*"
                + re.escape(unit)
                + r"(?![a-zA-Z/\d])",
                quote,
            ),
            "原文缺少指定指标、数值或单位",
        )
        need(
            kind != "measured" or not re.search("假设|模拟|算例|预估|示例|估算", quote),
            "未经实测的假设不得标为实测",
        )
        tag = (
            f"{LABELS[kind]} · {site} · {day} · {metric} {qty} {unit} · 复核 {auditor}"
        )
        facts[key] = {
            "digest": digest(s),
            "site": site,
            "date": day,
            "kind": kind,
            "metric": metric,
            "unit": unit,
            "tag": tag,
            "anchor": f"P{page} L{line}",
            "quote": quote,
        }
    rejected = []
    for key, x in rows(d["shots"]).items():
        fields(x, "id source site date metric unit kind pinned")
        s = facts[token(x["source"])]
        need(
            _identifier(x) == (s["site"], s["date"])
            and all(x[f] == s[f] for f in ("metric", "unit", "kind")),
            "镜头主体、计量口径或证据等级与原件不符",
        )
        if sha(x["pinned"]) != s["digest"]:
            rejected.append(key)
        else:
            refs.append(
                {
                    "id": key,
                    "source": x["source"],
                    "corner": s["tag"],
                    "anchor": s["anchor"],
                }
            )
    subjects = {}
    counts = {}
    for link in refs:
        r = facts[link["source"]]
        subjects.setdefault(r["site"], []).append(link)
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {
        "state": "blocked" if rejected else "review",
        "source_index": facts,
        "subjects": subjects,
        "counts": counts,
        "issues": [f"{k} 原件变更，请重新认定" for k in rejected],
        "warning": "不同主体须分列" if len(subjects) > 1 else "",
    }


def energy(value, unit):
    return amount(value) / SCALE[enum(unit, SCALE)]


def balance(d):
    fields(d, "meter plans deals")
    m = fields(d["meter"], "site date basis unit load", "self_used")
    identity = _identifier(m)
    unit = enum(m["unit"], SCALE)
    load = energy(m["load"], unit)
    if enum(m["basis"], ["net", "gross"]) == "net":
        need("self_used" not in m, "净用电已扣自用量")
        net = load
    else:
        net = load - energy(m["self_used"], unit)
    need(net >= 0, "自用量超过用电量")
    plans = {}
    for k, r in rows(d["plans"]).items():
        fields(r, "id site date unit planned")
        qty = energy(r["planned"], r["unit"])
        need(_identifier(r) == identity and qty > 0, "计划主体或日期不符，或计划量无效")
        plans[k] = {"planned": qty, "filled": Fraction(0), "deals": []}
    need(sum(p["planned"] for p in plans.values()) <= net, "计划合计超过净量")
    for k, r in (rows(d["deals"]) if items(d["deals"], empty=True) else {}).items():
        fields(r, "id site date unit plan filled")
        p = plans[token(r["plan"])]
        need(_identifier(r) == identity, "成交与计量主体或日期不符")
        p["filled"] += energy(r["filled"], r["unit"])
        need(p["filled"] <= p["planned"], "已成交量超出计划")
        p["deals"].append(k)
    locked = sum(p["filled"] for p in plans.values())
    formula = " − ".join(
        [decimal(net), *(decimal(x["filled"]) for x in plans.values())]
    )
    result = decimal(net - locked)
    return {
        "site": identity[0],
        "date": identity[1],
        "unit": "MWh",
        "net": decimal(net),
        "locked": decimal(locked),
        "exposure": result,
        "formula": f"{formula} = {result} MWh",
        "spoken": read_numbers(f"{formula} = {result} MWh"),
        "sources": digest(d),
        "orders": [
            {
                "id": k,
                "planned": decimal(p["planned"]),
                "filled": decimal(p["filled"]),
                "unfilled": decimal(p["planned"] - p["filled"]),
                "deals": p["deals"],
            }
            for k, p in plans.items()
        ],
    }


def stress(d):
    fields(d, "forecast budget_cny step_mwh scenarios unit")
    unit = enum(d["unit"], ["CNY/MWh", "CNY/kWh"])
    scale = SCALE[unit[4:]]
    base, budget, step = (
        amount(d["forecast"]) * scale,
        amount(d["budget_cny"]),
        amount(d["step_mwh"]),
    )
    need(step > 0, "增量须大于零")
    curve = []
    for k, s in rows(d["scenarios"]).items():
        fields(s, "id price exposure unit")
        delta = amount(s["price"]) * scale - base
        need(delta > 0, "压力价差须大于零")
        exposed = energy(s["exposure"], s["unit"])
        allowed = budget // (step * delta) * step
        cost = delta * exposed
        phrase = f"假设价差 {decimal(delta)} 元每兆瓦时，敞口 {decimal(exposed)} 兆瓦时，额外费用 {decimal(cost)} 元。"
        curve.append(
            {
                "id": k,
                "delta_cny_per_mwh": decimal(delta),
                "exposure_mwh": decimal(exposed),
                "extra_cny": decimal(cost),
                "max_open_mwh": decimal(allowed),
                "gap_mwh": decimal(max(0, exposed - allowed)),
                "over_budget_cny": decimal(max(0, cost - budget)),
                "spoken": read_numbers(phrase),
            }
        )
    maximum = max(1, max(Fraction(p["extra_cny"]) for p in curve))
    path = " ".join(
        f"{60 + 600 * i / max(1, len(curve) - 1):.2f},{230 - 185 * float(Fraction(p['extra_cny']) / maximum):.2f}"
        for i, p in enumerate(curve)
    )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 260"><rect width="720" height="260" fill="#10212c"/><g fill="white" font-size="13"><text x="14" y="21">教学假设 · 额外费用 (元) · 上限 {decimal(maximum)}</text><text x="15" y="235">0</text><text x="610" y="249">情景序号</text></g><path d="M50 45V230H680" fill="none" stroke="#678299"/><polyline points="{path}" stroke="#62d8c7" stroke-width="3" fill="none"/><circle cx="{path.split()[0].split(",")[0]}" cy="{path.split()[0].split(",")[1]}" r="3" fill="#62d8c7"/></svg>'
    return {
        "assumed": True,
        "scenarios": curve,
        "artifacts": [artifact("scenario.svg", "image/svg+xml", svg)],
    }


DIGITS = "零一二三四五六七八九"


def number(s):
    left, _, fraction = s.partition(".")
    n = int(left)
    need(len(left) <= 28, "数值过大，需人工标读")
    parts = []
    while n:
        n, g = divmod(n, 10000)
        parts.append(g)
    out = ""
    zero = False
    for i in reversed(range(len(parts))):
        g = parts[i]
        if not g:
            zero = True
            continue
        if out and (zero or g < 1000):
            out += "零"
        zero = False
        chunk = ""
        missing = False
        for pos in range(3, -1, -1):
            v = (g // 10**pos) % 10
            if v:
                if missing and chunk:
                    chunk += "零"
                chunk += DIGITS[v] + ("", "十", "百", "千")[pos]
                missing = False
            else:
                missing = True
        out += chunk + ("", "万", "亿", "万亿", "亿亿", "万亿亿", "亿亿亿")[i]
    if out.startswith("一十"):
        out = out[1:]
    return (out or "零") + (
        "点" + "".join(DIGITS[int(t)] for t in fraction) if fraction else ""
    )


READ = {
    "MWh": "兆瓦时",
    "kWh": "千瓦时",
    "MW": "兆瓦",
    "kW": "千瓦",
    "CNY": "元",
    "°C": "摄氏度",
    "±": "正负",
    "−": "减",
    "=": "等于",
    "%": "百分之",
    "×": "乘以",
    "÷": "除以",
    "/": "每",
    "≤": "小于等于",
    "≥": "大于等于",
    "＋": "加",
    "+": "加",
}


def read_numbers(s):
    def speak(m):
        v = m.group()
        if v.endswith("%"):
            return "百分之" + number(v[:-1])
        return READ[v] if v in READ else number(v)

    return re.sub(r"[0-9]+(?:\.[0-9]+)?%?|" + "|".join(map(re.escape, READ)), speak, s)


def story(d):
    fields(d, "order exposure plan filled price frames fps engine", "recordings")
    e = enum(d["engine"], ["approved", "local", "moss"])
    base = legacy.story(d)
    rec = d.get("recordings", [])
    if rec:
        need(
            e == "approved" and len(items(rec)) == len(base["cuts"]), "每句需要独立源音"
        )
    else:
        need(e != "approved", "未提供已审原录音")
    materials = []
    for i, c in enumerate(base["cuts"]):
        c.update(
            spoken=read_numbers(c["line"]),
            pause_after_ms=250,
            engine=e,
            delivery="待配音",
        )
        if rec:
            r = fields(rec[i], "wave license spoken_sha256")
            raw, rate = pcm(r["wave"])
            need(sha(r["spoken_sha256"]) == digest(c["spoken"]), "语句已变更，需重录")
            need(
                Fraction(len(raw) // 2, rate) * Fraction(d["fps"])
                <= c["end"] - c["start"],
                "配音超出句窗",
            )
            need(any(raw), "静音不可冒充录音")
            c.update(
                license=token(r["license"]),
                pcm_sha256=sha256(raw),
                delivery="来源已关联，待听审",
            )
            materials.append(
                artifact(f"line-{i + 1}.wav", "audio/wav", binary(r["wave"]))
            )
    return {
        **base,
        "artifacts": materials,
        "state": "review" if rec else "pending_voice",
        "voice_verified": False,
    }
