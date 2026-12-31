"""Assemble a revision-scoped circuit preview from trusted local runs."""

import json
import re

from ..production import dump, fingerprint, grid, need, option, result, spec, text
from ..workbench import checked, unpack
from . import circuit, slurry
from .catalog import validate_object

SPEC = spec(
    "工艺回路动效",
    "主线和返料路径独立，验证后才出图",
    text("rid", "原流程"),
    text("basis", "原流程摘要"),
    grid("flow", "节点与连线", None),
    grid("binding", "流股绑定", None),
    option("theme", "底色", "graphite", "midnight"),
)


def _receipt(ctx, rid, op, file):
    need(type(rid) is str and re.fullmatch("[a-f0-9]{32}", rid), "无效的来源编号")
    with ctx.store.tx() as db:
        row = db.execute(
            "select * from studio_run where pid=? and v=? and rid=? and op=?",
            (ctx.pid, ctx.v, rid, op),
        ).fetchone()
    need(row, "请重新选取本工程同一修订的来源")
    parent = unpack(row)
    raw = json.loads(checked(ctx.store, parent, file).read_bytes())
    ctx.dependencies[rid] = parent
    return raw


def snapshot(flow):
    return {"source": flow, "basis": fingerprint(flow)}


def _source(ctx, d):
    record = _receipt(ctx, d["rid"], "x602", "advisor.json")
    step = next((s for s in record["steps"] if s["id"] == "plant_circuit"), None)
    need(step and "circuit" in step, "请先运行工艺主线与返料闭路检查")
    source = step["circuit"]["source"]
    need(
        snapshot(source) == step["circuit"] and step["circuit"]["basis"] == d["basis"],
        "原流程摘要不符，请重新选择",
    )
    return record["demo"], source


def _verified_balance(ctx, binding, demo):
    """Every persisted binding must refer to a current, same-project review."""
    proof = _receipt(ctx, binding["review"], "slurry", "review.json")
    need(
        proof["consistent"] and not proof["issues"] and not proof["over_limit"],
        "该流股记录未通过内部一致性检查",
    )
    raw, _, balance = slurry.retrieve(ctx, proof["source_run"], proof["basis"])
    need(proof["demo"] == demo == raw["demo"], "样例数据和项目材料不能混用")
    need(
        balance["ok"]
        and balance == proof["balance"]
        and not slurry.crosscheck(balance, proof["reference"], proof["basis"]),
        "物料衡算已变化，请先复算并核稿",
    )
    return balance, proof["basis"]


def _streams(flow, binding, verified):
    """A boundary consumes every adjacent edge and every measured stream exactly once."""
    if binding is None:
        return {}, None
    balance, binding_basis = verified
    station = binding["boundary"]
    need(station in flow["stages"], "工况边界已移除，请重新指定")
    sides = {(a, b) for a, b in flow["main"] + flow["recycle"] if station in (a, b)}
    by_id = {r["id"]: r for r in balance["rows"]}
    edges = binding["edges"]
    need(
        type(edges) is dict and set(edges) == set(by_id) and len(sides) == len(by_id),
        "边界连线与原表流股必须一一对应",
    )
    captions = {}
    records = []
    for key, row in by_id.items():
        pair = edges[key]
        need(
            type(pair) is list and len(pair) == 2 and all(type(s) is str for s in pair),
            "请选择对应流股的连线",
        )
        a, b = pair
        need((a, b) in sides and (a, b) not in captions, "流股指向已删除或重复的边")
        need(
            (a == station) == (row["direction"] == "out"),
            f"流股 {key} 与工况边界进出方向相反",
        )
        captions[a, b] = f"{key} · {row['kg_s']} kg/s · 含固率 {row['solids_pct']}%"
        records.append(
            {
                "edge": [a, b],
                "stream": key,
                "source": row["source"],
                "kg_s": row["kg_s"],
                "solids_pct": row["solids_pct"],
                "solid_kg_s": row["solid_kg_s"],
                "liquid_kg_s": row["liquid_kg_s"],
            }
        )
    return captions, {
        "basis": binding_basis,
        "boundary": station,
        "condition": balance["condition"],
        "start": balance["start"],
        "end": balance["end"],
        "rows": records,
    }


def _quiz(cues, material):
    """Generate the review questions from exactly the edges and values on screen."""
    quiz = []
    for c in cues:
        if c["kind"] == "recycle":
            quiz.append(
                {
                    "cue": c["key"],
                    "question": f"从 {c['from']} 发出的{c.get('line_label', '这条返料线')}回到哪里？",
                    "answer": c["to"],
                }
            )
    by_edge = {(c["from"], c["to"]): c["key"] for c in cues}
    for r in material["rows"] if material else ():
        quiz.append(
            {
                "cue": by_edge[tuple(r["edge"])],
                "question": f"流股 {r['stream']} 的矿浆流量与含固率分别是多少？",
                "answer": f"{r['kg_s']} kg/s · {r['solids_pct']}%",
                "source": r["source"],
            }
        )
    return quiz


def run(ctx, d):
    validate_object(d)
    demo, original = _source(ctx, d)
    flow = d["flow"]
    need(
        type(flow) is dict and set(flow) == {"stages", "main", "recycle"},
        "需提供有序节点、主线及返料，不接受自带数值",
    )
    check = circuit.analyze(flow)
    binding = d["binding"]
    if binding is not None:
        need(
            type(binding) is dict
            and set(binding) == {"review", "boundary", "edges"}
            and type(binding["review"]) is str
            and re.fullmatch("[a-f0-9]{32}", binding["review"])
            and type(binding["boundary"]) is str
            and type(binding["edges"]) is dict
            and all(
                type(pair) is list
                and len(pair) == 2
                and all(type(part) is str for part in pair)
                for pair in binding["edges"].values()
            ),
            "请完整选择核稿记录、边界和流股",
        )
    # The workbench saves input references even when the topology is invalid.
    # Validate provenance first, but allow a broken edge to produce diagnostics.
    verified = _verified_balance(ctx, binding, demo) if binding is not None else None
    data = {
        "source_run": d["rid"],
        "basis": d["basis"],
        "flow": flow,
        "binding": None,
        "theme": d["theme"],
        "audit": check,
        "internal_only": True,
        "approved": False,
        "independent_acceptance": False,
        "demo": demo,
        "changed": flow != original,
        "material": None,
        "cues": [],
        "quiz": [],
    }
    if check["ok"]:
        captions, material = _streams(flow, binding, verified)
        cues = circuit.cues(flow, captions)
        data.update(
            binding=binding, material=material, cues=cues, quiz=_quiz(cues, material)
        )
        for path, animated in (("motion.svg", True), ("still.svg", False)):
            graphic = circuit.render(
                flow, captions, animated=animated, theme=d["theme"], material=material
            )
            (ctx.out / path).write_text(graphic, encoding="utf8")
        dump(
            ctx, "cues.json", {"cues": cues, "quiz": data["quiz"], "material": material}
        )
        label = f"{len(flow['stages'])} 节点 · {len(flow['main'])} 主线 · {len(flow['recycle'])} 返料"
    else:
        label = "回路方向或可达性异常，暂停出图"
    data["content_sha256"] = fingerprint(
        [flow, data["material"], data["cues"], data["quiz"]]
    )
    dump(ctx, "circuit.json", data)
    return result(label, **data)
