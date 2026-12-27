"""Every take and anchor refers to an exact script, clock and glossary revision."""

from .n045 import *
from .v400 import source, report
from .v402 import manifest
from .v403 import raw, save, expiry
from .v404 import master, remux, replace
from datetime import timedelta
import wave, io

SPEC = spec(
    "逐句数字与术语校音",
    "从已生成影片导出录音台本。填写原词及指定读法，按最长匹配优先。读法建议不改变原字幕。",
    option("industry", "行业候选词，须人工核读", "不预填", "矿业", "电力", "卡中心"),
    grid("mapping", "术语 → 送读稿", {}),
    kind="film",
)


def annotate(lines, table):
    need(type(table) == dict and len(table) <= 120, "术语表应为键值字典")
    mapping = {expect(k, 32): expect(v, 96) for k, v in table.items()}
    need(len(mapping) == len(table), "术语重复")
    pattern = (
        re.compile("|".join(map(re.escape, sorted(mapping, key=len, reverse=True))))
        if mapping
        else None
    )
    rows = []
    for r in lines:
        txt = r["text"]
        spans = list(pattern.finditer(txt)) if pattern else []
        spoken = pattern.sub(lambda m: mapping[m[0]], txt) if spans else r["read"]
        rows.append(
            r
            | dict(
                proposed=spoken,
                terms=[
                    dict(start=m.start(), end=m.end(), word=m[0], spoken=mapping[m[0]])
                    for m in spans
                ],
                numbers=re.findall(
                    r"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万亿两]+)(?:千瓦|摄氏度|开尔文|[%℃])?",
                    txt,
                ),
            )
        )
    return rows


def run(ctx, d):
    presets = {
        "不预填": {},
        "矿业": {
            "CaF₂": "氟化钙",
            "CaF2": "氟化钙",
            "萤石": "萤石",
            "t/h": "吨每小时",
            "矿石品位": "矿石品位",
        },
        "电力": {
            "kWh": "千瓦时",
            "kW": "千瓦",
            "MW": "兆瓦",
            "MWh": "兆瓦时",
            "kV": "千伏",
            "℃": "摄氏度",
        },
        "卡中心": {
            "持卡行": "持卡杭",
            "发卡行": "发卡杭",
            "银行": "银杭",
            "还款": "环款",
            "CVV": "C V V",
            "账单日": "账单日",
            "APR": "A P R",
        },
    }
    preset = d.get("industry", "不预填")
    need(preset in presets and isinstance(d["mapping"], dict), "行业或字表无效")
    rows = annotate(manifest(ctx), presets[preset] | d["mapping"])
    dump(ctx, "cue-sheet.json", rows)
    (ctx.out / "recording.md").write_text(
        "\n\n".join(
            f"## {r['id']} · {r['start']}–{r['end'] - 1} 帧\n\n{r['proposed']}"
            for r in rows
        )
    )
    return result(
        f"{len(rows)} 句 · 48 kHz 录音单",
        [
            {
                "句号": r["id"],
                "送读稿": r["proposed"],
                "数值": "、".join(r["numbers"]),
                "秒": round(r["samples"] / 48000, 3),
            }
            for r in rows
        ],
        ["原文替换与已有读法有重叠时需逐句听审"],
        industry=preset,
        lines=rows,
        sha256=fingerprint([rows, preset, presets[preset], d["mapping"]]),
    )
