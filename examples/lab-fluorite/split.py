"""Run from a FrameTrace development checkout. Only bundled example inputs."""

import argparse
import json
import math
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from frametrace.production_lab.__main__ import package, verify
from frametrace.production_lab.core import feature


def make(root):
    root.mkdir(mode=0o700, exist_ok=False)
    log = {}

    def compute(step, key, data):
        d = root / key
        rec = package(feature(step), data, d)
        verify(d, rec["manifest_sha256"])
        log[key] = rec
        return json.loads((d / "result.json").read_bytes())["data"]

    # Fixed synthetic teaching scenario. Keep the slurry fractions and the
    # assessment thresholds explicit, independent of future UI example edits.
    a = {
        "limit": 0.001,
        "streams": [
            {"id": "给矿", "direction": "in", "slurry": 100, "solids": 40},
            {"id": "精矿", "direction": "out", "slurry": 20, "solids": 80},
            {"id": "尾矿", "direction": "out", "slurry": 80, "solids": 30},
        ],
    }
    for r, g in zip(a["streams"], (42, 90, 10), strict=True):
        r["grade"] = g
    balance = compute(134, "balance", a)
    if balance["failed"]:
        raise ValueError("不闭合")
    f, c, t = balance["streams"]
    g0, g1, g2 = (s["grade"] for s in a["streams"])
    ratio = compute(
        133,
        "ratio",
        {"feed": f["solid"], "feed_grade": g0, "concentrate": g1, "tail": g2},
    )
    for actual, expected in [
        (ratio["concentrate_t_h"], c["solid"]),
        (ratio["tail_t_h"], t["solid"]),
        (ratio["recovered_t_h"], c["target"]),
        (ratio["loss_t_h"], t["target"]),
    ]:
        if not math.isclose(actual, expected, abs_tol=1e-9):
            raise ValueError("分流依据不一致")
    compute(
        140,
        "diagram",
        {
            "lines": [
                {"id": "F", "start": "给料", "end": "分选", "dry": f["solid"]},
                {"id": "C", "start": "分选", "end": "精矿", "dry": c["solid"]},
                {"id": "T", "start": "分选", "end": "尾矿", "dry": t["solid"]},
            ],
            "tolerance": 0.001,
        },
    )
    compute(
        173,
        "composition",
        {
            "rows": [
                {"name": r["id"] + "浆", "values": [r["solid"], r["liquid"]]}
                for r in (f, c, t)
            ],
            "series": ["干矿", "水"],
            "title": "矿浆里有多少干矿？",
        },
    )
    for key, title, col in [
        ("dry", "干矿去了哪里？", "solid"),
        ("target", "跟踪同一组分  /  CaF₂", "target"),
    ]:
        compute(
            176,
            key,
            {
                "branches": [
                    {
                        "name": r["id"] if col == "solid" else r["id"] + "中 CaF₂",
                        "value": r[col],
                    }
                    for r in (c, t)
                ],
                "input": f[col],
                "title": title,
                "unit": "t/h",
            },
        )
    compute(
        171,
        "ratios",
        {
            "rows": [
                {"name": label, "value": round(val, 1)}
                for label, val in [
                    ("精矿品位", g1),
                    ("回收率", ratio["recovery_pct"]),
                    ("精矿产率", ratio["yield_pct"]),
                ]
            ],
            "unit": "%",
            "title": "品位、回收率和产率，分母各不同",
        },
    )
    vals = [
        ("F", f["wet"], 0, "吨"),
        ("W", f["liquid"], 0, "吨"),
        ("C", c["solid"], 0, "吨"),
        ("T", t["solid"], 0, "吨"),
        ("A", f["target"], 1, "吨"),
        ("R", c["target"], 1, "吨"),
        ("G", g1, 0, "%"),
        ("P", ratio["recovery_pct"], 1, "%"),
    ]
    sentences = [
        "每小时给入{F}矿浆，其中有{W}水。",
        "每小时干矿分成{C}精矿和{T}尾矿。",
        "每小时给入{A}氟化钙，精矿收回{R}。",
        "精矿品位为{G}，氟化钙回收率约为{P}。",
    ]
    script = compute(
        210,
        "script",
        {
            "metrics": [
                {
                    "id": i,
                    "value": v,
                    "decimals": d,
                    "source": "L133" if i == "P" else "L134",
                    "unit": u,
                }
                for i, v, d, u in vals
            ],
            "script": "\n".join(sentences),
        },
    )["text"].splitlines()
    cues = [
        {"start": i * 6000 + 250, "end": (i + 1) * 6000 - 250, "text": text}
        for i, text in enumerate(script)
    ]
    compute(181, "captions", {"cues": cues})
    if compute(185, "qc", {"cues": cues, "cps": 5.5, "min_gap": 250})["issues"]:
        raise ValueError("字幕密度或间隔不合格")
    (root / "sources.json").write_text(json.dumps(log, ensure_ascii=False, indent=2))
    fs, cs = f["solid"], c["solid"]
    ft, ct = f["target"], c["target"]
    recovery, yield_pct = ratio["recovery_pct"], ratio["yield_pct"]
    notes = [
        "",
        f"干基平衡  /  {fs:g} = {cs:g} + {t['solid']:g}",
        f"组分平衡  /  {ft:g} = {ct:g} + {t['target']:g}",
        "",
    ]

    def boxes(rows, subtitle):
        return (
            "".join(
                "<div><em>" + desc + "</em><b>" + val + "</b></div>"
                for desc, val in rows
            )
            + "<label>"
            + subtitle
            + "</label>"
        )

    notes[0] = boxes(
        [
            (
                r["id"] + " · 固体与水",
                f"{r['solid']:g} + {r['liquid']:g} = {r['wet']:g} t/h",
            )
            for r in (f, c, t)
        ],
        "三股矿浆分别计量，图中条带表示各股的质量分数",
    )
    notes[-1] = boxes(
        [
            ("精矿品位 · 氟化钙 / 精矿", f"{ct:g} ÷ {cs:g} = {g1:g}%"),
            ("回收率 · 回收量 / 给入量", f"{ct:g} ÷ {ft:g} ≈ {recovery:.1f}%"),
            ("精矿产率 · 精矿 / 干矿", f"{cs:g} ÷ {fs:g} = {yield_pct:g}%"),
        ],
        "各式质量流量均以 t/h 计，条形以本组最大值为基准",
    )
    pages = []
    for i, key in enumerate(["composition", "dry", "target", "ratios"]):
        svg = next((root / key).glob("*.svg")).read_text()
        pages.append(
            "<section>"
            + svg
            + "<aside>"
            + notes[i]
            + "</aside><p>"
            + escape(script[i])
            + "</p></section>"
        )
    template = (Path(__file__).with_name("split.html")).read_text()
    (root / "index.html").write_text(template.replace("{{PAGES}}", "".join(pages)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    make(p.parse_args().out)
