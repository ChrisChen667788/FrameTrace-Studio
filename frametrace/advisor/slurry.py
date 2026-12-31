"""Revision-bound internal narration proofs. Never interpret a draft as an approval."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from html import escape
from itertools import zip_longest

from ..production import dump, fingerprint, grid, need, result, spec, text
from ..slurry_balance import calculate
from ..workbench import checked, unpack
from .catalog import validate_object

PHASES = {"total": "总量", "solid": "固相", "liquid": "液相"}
AUDIENCES = ("入门讲解", "技术复核")
SPEC = spec(
    "固液收支逐句复核",
    "以同修订冻结的计算记录为准",
    text("rid", "原记录"),
    text("basis", "原表摘要"),
    text("audience", "受众"),
    grid("draft", "逐句讲解和画面", []),
    grid("reference", "另行提供的核准数值", None),
)


def lesson(balance, audience):
    """One immutable row per spoken sentence and on-screen cue."""
    need(audience in AUDIENCES, "请选择受众")
    technical = audience == AUDIENCES[1]
    lines = []

    def add(key, spoken, screen, evidence):
        lines.append(
            {"key": key, "spoken": spoken, "screen": screen, "evidence": evidence}
        )

    period = f"{balance['start']} 至 {balance['end']}"
    add(
        "B01",
        "以同一边界、稳态、无积累、无相变为前提，计算各流股的平均质量流量。"
        if technical
        else "先看同一时段里每秒进来和出去的矿浆，假定内部没有积存变化，固液也不相互转化。",
        f"{balance['condition']} · {period} · {balance['seconds']} s",
        "各流股的工况和时间窗",
    )
    add(
        "B02",
        "把含固率换成小数后乘以矿浆流量得到固相流量，再从矿浆流量中扣除固相流量得到液相流量。"
        if technical
        else "先按含固率算出每秒通过的固体质量，再用矿浆总质量减去它，就得到同一秒通过的液体质量。",
        "含固率按质量计 · 不能据此推断萤石品位或回收率",
        "计量口径",
    )
    for i, row in enumerate(balance["rows"], 1):
        name = ("入口" if row["direction"] == "in" else "出口") + " " + row["id"]
        total, pct, solid, liquid = (
            row[k] for k in ("kg_s", "solids_pct", "solid_kg_s", "liquid_kg_s")
        )
        add(
            f"S{i:03}",
            (
                f"{name} 的矿浆流量为 {total} 千克每秒，含固率为 {pct}%，折算固相 {solid}、液相 {liquid} 千克每秒。"
                if technical
                else f"{name} 每秒通过 {total} 千克矿浆，固体占 {pct}%，其中固体 {solid} 千克，液体 {liquid} 千克。"
            ),
            f"{name} · 矿浆 {total} kg/s × {pct}% = 固相 {solid} kg/s · 液相 {liquid} kg/s",
            row["source"],
        )
    for i, (phase, title) in enumerate(PHASES.items(), 1):
        t = balance["totals"][phase]
        a, b, d = t["in"], t["out"], t["residual"]
        verdict = "在容差内" if t["ok"] else "超出容差"
        phrase = (
            "进出相等"
            if d == "0"
            else ("出口多 " if d.startswith("-") else "入口多 ")
            + d.lstrip("-")
            + " 千克每秒"
        )
        add(
            f"T{i:02}",
            (
                f"{title}入口减出口为 {d} 千克每秒，窗内累计差 {t['residual_kg']} 千克，{verdict}。"
                if technical
                else f"看{title}，{phrase}，{verdict}。"
            ),
            f"{title} · 入口 {a} − 出口 {b} = {d} kg/s · {verdict}",
            f"S001 至 S{len(balance['rows']):03} · {title}分别按方向求和",
        )
    ok = balance["ok"]
    add(
        "V01",
        "三项差额均在指定容差内，结论仅适用于这张表。"
        if ok
        else (
            "总量在容差内，但分相不符，请核对各流股的流量和含固率。"
            if balance["totals"]["total"]["ok"]
            else "总量超出容差，请先核对边界、流股和计量记录。"
        ),
        f"绝对差额上限 {balance['tolerance_kg_s']} kg/s · "
        + ("仅供内审" if ok else "暂停出图"),
        "T01 至 T03 · 逐项比较绝对值",
    )
    return lines


def freeze(args, balance):
    return {
        "source": args,
        "basis": fingerprint(args),
        "lessons": {aud: lesson(balance, aud) for aud in AUDIENCES},
    }


def compare(lines, draft):
    need(type(draft) is list and len(draft) <= 320, "核稿最多 320 句")
    issues = []
    for pos, (line, actual) in enumerate(zip_longest(lines, draft), 1):
        if pos <= len(draft):
            need(
                type(actual) is dict
                and set(actual) == {"key", "spoken", "screen"}
                and all(type(v) is str and len(v) <= 1000 for v in actual.values()),
                f"第 {pos} 句格式错误",
            )
        for key in ("key", "spoken", "screen"):
            want = line[key] if line else None
            got = actual[key] if actual else None
            if want != got:
                issues.append(
                    {
                        "position": pos,
                        "key": line["key"] if line else "额外内容",
                        "channel": key,
                        "expected": want,
                        "actual": got,
                        "evidence": line["evidence"] if line else "无对应行",
                    }
                )
                if key == "key":
                    break
    return issues


def retrieve(ctx, rid, basis):
    with ctx.store.tx() as db:
        row = db.execute(
            "select * from studio_run where pid=? and v=? and op='x602' and rid=?",
            (ctx.pid, ctx.v, rid),
        ).fetchone()
    need(row, "找不到本修订的原计算记录")
    parent = unpack(row)
    raw = json.loads(checked(ctx.store, parent, "advisor.json").read_bytes())
    step = next((s for s in raw["steps"] if s["id"] == "plant_slurry"), None)
    need(step and "worksheet" in step, "原记录缺计量依据，请重新计算")
    sheet = step["worksheet"]
    need(sheet["basis"] == basis, "工况或来源已变化，请选回对应的原表")
    balance = calculate(sheet["source"])
    need(
        freeze(sheet["source"], balance) == sheet
        and all(step["output"].get(k) == v for k, v in balance.items()),
        "计算或文案已更新，请按原表复算后再审",
    )
    ctx.dependencies[rid] = parent
    return raw, sheet, balance


def graphic(balance, demo, basis):
    # Retain the recomputed condition and window. Never draw draft text or meter locations.
    title = "样例核稿" if demo else "内部核稿"
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900" role="img">',
        "<title>矿浆固液收支 · 入口减出口</title>",
        '<rect width="1600" height="900" fill="#10222b"/>',
        '<g fill="#eff7f8" font-family="system-ui, sans-serif">',
    ]

    def put(x, y, value, size=32, color="#eff7f8", **props):
        attrs = " ".join(f'data-{k}="{v}"' for k, v in props.items())
        svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" {attrs}>{escape(value)}</text>'
        )

    put(80, 95, f"矿浆固液收支  /  {title}", 52)
    put(1090, 90, "来源  /  " + basis[:16], 25, "#a9c9d3")
    put(
        80,
        158,
        f"{balance['start']}  —  {balance['end']}   ·   {balance['seconds']} s",
        28,
        "#a9c9d3",
    )
    # Measured condition identifiers use the worksheet's 64-character limit.
    put(80, 209, f"工况  /  {balance['condition']}", 19, "#a9c9d3")
    for x, label in zip(
        (80, 285, 712, 1139), ("质量流量", "入口", "出口", "入口 − 出口")
    ):
        put(x, 266, label + "  kg/s" if x == 80 else label, 26, "#a9c9d3")
    for i, (phase, label) in enumerate(PHASES.items()):
        y = 374 + 130 * i
        svg.append(f'<path stroke="#39525f" d="M80 {y - 75} H1520"/>')
        put(80, y, label, 36)
        for x, key in zip((285, 712, 1139), ("in", "out", "residual")):
            value = balance["totals"][phase][key]
            put(
                x,
                y,
                value,
                min(49, 580 // len(value)),
                "#82e0cf" if key == "residual" else "#eff7f8",
                phase=phase,
                field=key,
            )
    put(80, 750, f"三项绝对差额均 ≤ {balance['tolerance_kg_s']} kg/s", 30, "#82e0cf")
    put(
        80,
        818,
        "稳态 · 同一计量边界 · 无积累及相变      含固率按质量计，不能推断品位或回收率",
        27,
        "#a9c9d3",
    )
    return "".join(svg) + "</g></svg>"


def crosscheck(data, ref, basis):
    if ref is None:
        return []
    need(
        type(ref) is dict
        and set(ref) == {"basis", "record", "kg_s"}
        and ref["basis"] == basis
        and type(ref["record"]) is str
        and re.fullmatch(r"[\w.-]{1,64}", ref["record"]),
        "请核对批准表代号和原表摘要",
    )
    numbers = ref["kg_s"]
    need(
        type(numbers) is dict and set(numbers) == set(PHASES), "请逐项提供三组核准流量"
    )
    issues = []
    for i, (phase, title) in enumerate(PHASES.items(), 1):
        parts = numbers[phase]
        need(
            type(parts) is dict and set(parts) == {"in", "out", "residual"},
            "每组须有入口、出口和带符号差额",
        )
        for part in ("in", "out", "residual"):
            value = parts[part]
            need(
                type(value) is str
                and re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,20})?", value),
                "核准值须为十进制字符串，最多 20 位小数",
            )
            actual = data["totals"][phase][part]
            if Decimal(value) != Decimal(actual):
                issues.append(
                    {
                        "position": 2 + len(data["rows"]) + i,
                        "key": f"T{i:02}",
                        "channel": "reference",
                        "expected": value,
                        "actual": actual,
                        "evidence": f"{ref['record']} · {title} · {part} kg/s",
                    }
                )
    return issues


def run(ctx, d):
    validate_object(d, 1_500_000)
    need(re.fullmatch("[a-f0-9]{32}", d["rid"]), "无效的来源编号")
    raw, sheet, balance = retrieve(ctx, d["rid"], d["basis"])
    lines = lesson(balance, d["audience"])
    issues = compare(lines, d["draft"]) + crosscheck(
        balance, d["reference"], d["basis"]
    )
    flags = [PHASES[k] for k, v in balance["totals"].items() if not v["ok"]]
    good = not issues and not flags
    evidence = {
        "source_run": d["rid"],
        "basis": d["basis"],
        "demo": raw["demo"],
        "audience": d["audience"],
        "reference": d["reference"],
        "issues": issues,
        "over_limit": flags,
        "internal_only": True,
        "independent_acceptance": False,
        "approved": False,
        "consistent": good,
    }
    dump(
        ctx,
        "review.json",
        dict(
            **evidence,
            worksheet=sheet["source"],
            balance=balance,
            lines=lines,
            draft=d["draft"],
        ),
    )
    if good:
        (ctx.out / "balance.svg").write_text(
            graphic(balance, raw["demo"], d["basis"]), encoding="utf8"
        )
        (ctx.out / "narration.txt").write_text(
            "\n".join(line["spoken"] for line in lines) + "\n", encoding="utf8"
        )
    return result(
        f"文案差异 {len(issues)} 处 · 超限 {len(flags)} 项 · "
        + ("可内审" if good else "暂停出图"),
        **evidence,
    )
