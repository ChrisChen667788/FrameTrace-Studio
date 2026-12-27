from .v400 import spec, field, require, number, clean, dump
from .v402 import line
import re

SPEC = spec(
    "术语对词锚点",
    "实听后录入相对于句首的毫秒值。时间来自人工标记，未做自动语音识别。",
    field("id", "句号", "S01-01"),
    field("term", "术语（原送读文本）", ""),
    field("nth", "第几次出现", 1, "number", min=1, max=100, step=1),
    field("offset", "句内词首毫秒", 0, "number", min=0, max=60000),
    field("span", "动作长度帧", 12, "number", min=1, max=240, step=1),
)


def run(ctx, d):
    row = line(ctx, d["id"])
    term = clean(d["term"], 40)
    matches = list(re.finditer(re.escape(term), row["text"]))
    nth = number(d["nth"], 1, 100)
    require(nth <= len(matches), "该句送读中找不到指定词或序号")
    lo, hi = matches[nth - 1].span()
    sample = row["first_sample"] + round(number(d["offset"], 0, 60000, False) * 48)
    start = sample // 2000
    end = start + number(d["span"], 1, 240)
    require(start < end <= row["end"], "动作超出句窗，请核对起点和时长")
    data = dict(
        id=d["id"],
        key=row["key"],
        term=term,
        chars=[lo, hi],
        sample=sample,
        start=start,
        end=end,
    )
    dump(ctx, "anchor.json", data)
    return dict(
        summary=f"{term} · F{start} 至 F{end - 1}",
        data=data,
        rows=[
            {
                "句号": row["id"],
                "原句": row["text"],
                "起始样点": sample,
                "所在帧": start,
                "帧内偏移样点": sample % 2000,
            }
        ],
    )
