"""Run drawing truth pairs without trusting per-sheet parser success claims."""

import json
import re
import zipfile
from io import BytesIO

from ..geometry_next.multiview import DEMO_FIT, demo, reference_record
from ..production import dump, expect, need, real, result, seq, spec, upload
from .n017 import members, sha, slug
from .x212 import POSITION, make
from .x213 import differences, record
from .x214 import strict

SPEC = spec(
    "图纸盲样 · 漏检与误收",
    "导入 ZIP。每张三视图 DXF 须绑定真值、人工分钟及文件摘要。留空生成合成样例及可替换模板。统计仅覆盖抽取与真值对比，未进行制造认证。",
    upload("archive", "truth.json 与同目录 DXF", ".zip", False),
    kind="cad",
)


def examples():
    d = demo()
    neg = [
        (
            "wrong-depth",
            d.replace(
                b"FRONT\n10\n15.0\n20\n-38\n11\n25.0\n21\n-38",
                b"FRONT\n10\n15.0\n20\n-35\n11\n25.0\n21\n-35",
            ),
        ),
        ("wrong-side", d.replace(b"RIGHT\n10\n155.0", b"RIGHT\n10\n153.0")),
        ("no-tolerance", d.replace("深9±0.05".encode(), "深9".encode())),
        ("wrong-view", d.replace("第三角法".encode(), "第一角法".encode())),
        ("wrong-slot", d.replace("38×12".encode(), "37×12".encode())),
    ]
    truth = reference_record()
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        rows = []
        for i, (name, raw) in enumerate([("different-depths", d), *neg]):
            filename = name + ".dxf"
            rows.append(
                {
                    "file": filename,
                    "sha256": sha(raw),
                    "position": POSITION,
                    "table": DEMO_FIT,
                    "truth": None if i else truth,
                    "minutes": None,
                    "reason": name,
                }
            )
            z.writestr(filename, raw)
        z.writestr(
            "truth.json",
            json.dumps(
                {"operator": "DEMO-01", "reviewer": "DEMO-02", "cases": rows},
                ensure_ascii=False,
                indent=2,
            ),
        )
    return out.getvalue()


def evaluate(raw):
    docs = dict(members(raw))
    need(
        "truth.json" in docs and len(docs["truth.json"]) <= 3_000_000,
        "请提供 ≤3 MB 的 truth.json",
    )
    manifest = json.loads(docs.pop("truth.json"), object_pairs_hook=strict)
    need(
        type(manifest) == dict and set(manifest) == {"operator", "reviewer", "cases"},
        "清单字段不完整",
    )
    operator = slug(manifest["operator"])
    reviewer = slug(manifest["reviewer"])
    need(operator.casefold() != reviewer.casefold(), "盲样真值须由不同人员录入")
    seen = set()
    rows = []
    for c in seq(manifest["cases"], 32):
        need(
            type(c) == dict
            and set(c)
            == {"file", "sha256", "position", "table", "truth", "minutes", "reason"},
            "图纸清单字段不完整",
        )
        name = expect(c["file"])
        need(
            re.fullmatch(r"[\w-]+\.dxf", name) and name in docs,
            "图纸缺失、重名或文件名不规范",
        )
        blob = docs.pop(name)
        h = sha(blob)
        need(h == c["sha256"] and h not in seen, "文件摘要不符或重复样本")
        seen.add(h)
        expect(c["reason"])
        m = c["minutes"]
        if m is not None:
            real(m, 0, 14400)
        truth = c["truth"]
        if truth is not None:
            need(
                type(truth) == dict
                and set(truth) == {"header", "profile", "cuts", "dimensions"}
                and truth["dimensions"]
                and truth["header"]
                and truth["profile"],
                "真值表结构不完整",
            )
        diff = []
        try:
            rec = record(make(blob, c["table"], c["position"]))
        except ValueError as e:
            decision = "miss" if truth else "reject"
            explanation = str(e)[:150]
        else:
            if truth:
                diff = list(differences(rec, truth))[:100]
            decision = "false_accept" if not truth or diff else "correct"
            explanation = " / ".join(diff[:4])
        rows.append(
            {
                "file": name,
                "sha256": h,
                "expected": truth is not None,
                "decision": decision,
                "reason": explanation,
                "minutes": m,
                "differences": diff,
            }
        )
    need(not docs, "清单之外还有未登记文件")
    positive = sum(r["expected"] for r in rows)
    misses = sum(r["decision"] == "miss" for r in rows)
    false = sum(r["decision"] == "false_accept" for r in rows)
    correct = sum(r["decision"] == "correct" for r in rows)
    annotated = [r["minutes"] for r in rows if r["minutes"] is not None]
    count = len(rows)
    metrics = {
        "count": count,
        "correct": correct,
        "accepted": correct + false,
        "eligible": positive,
        "missed": misses,
        "false_accepts": false,
        "miss_rate": misses / positive if positive else None,
        "incorrect_fraction_of_accepts": false / (correct + false)
        if correct + false
        else None,
        "correct_fraction_of_all": correct / count,
        "minutes_recorded": len(annotated),
        "minutes_sum": sum(annotated) if annotated else None,
    }
    return {
        "sha256": sha(raw),
        "operator": operator,
        "reviewer": reviewer,
        "metrics": metrics,
        "cases": rows,
        "externally_verified": False,
    }


def run(ctx, d):
    template = not d.get("archive")
    raw = examples() if d.get("archive") is None else d["archive"]
    out = evaluate(raw)
    out["demo"] = template or any(row["sha256"] == sha(demo()) for row in out["cases"])
    if template:
        (ctx.out / "truth-demo.zip").write_bytes(raw)
    dump(ctx, "drawing-benchmark.json", out)
    m = out["metrics"]
    return result(
        f"正确抽取 {m['correct']} / {m['count']} · 漏检 {m['missed']} · 误收 {m['false_accepts']} · 人工分钟 {m['minutes_sum'] if m['minutes_recorded'] else '未记录'}",
        [
            {
                "图纸": r["file"],
                "判定": {
                    "correct": "正确抽取",
                    "reject": "正确拒绝",
                    "miss": "漏检",
                    "false_accept": "误收",
                }[r["decision"]],
                "原因": r["reason"],
                "分钟": r["minutes"],
            }
            for r in out["cases"]
        ],
        [
            "以图纸为单位。人工分钟与真值由录入者声明，正确抽取占比含应拒绝件在内。模板数值不可外推到真实生产。"
        ],
        **out,
    )
