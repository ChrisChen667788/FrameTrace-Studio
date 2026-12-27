from .v400 import spec, require, report, source, dump
import re
from .. import media

SPEC = spec(
    "旁白分句清单", "从本版实际字幕恢复逐句录音窗口。按帧取整，保留原句与术语读法。"
)


def frame(t):
    a, b, c, ms = map(int, re.split(r"[:,]", t))
    require(b < 60 and c < 60, "字幕时间格式错误")
    return round(((a * 3600 + b * 60 + c) * 1000 + ms) * 24 / 1000)


def cues(text, frames):
    out = []
    for block in re.split(r"\r?\n\r?\n", text.strip()):
        lines = block.splitlines()
        require(
            len(lines) >= 3
            and re.fullmatch(
                r"\d{2}:\d\d:\d\d,\d{3} --> \d{2}:\d\d:\d\d,\d{3}", lines[1]
            ),
            "字幕格式不符",
        )
        a, b = map(frame, lines[1].split(" --> "))
        require(
            0 <= a < b <= frames and (not out or a >= out[-1][1]), "字幕重叠或超出影片"
        )
        out.append((a, b, "\n".join(lines[2:])))
    return out


def manifest(ctx):
    r = report(ctx)
    parts = cues(source(ctx, "captions.srt").read_text(encoding="utf8"), r["frames"])
    lines = []
    for s, q in zip(ctx.project.shots, r["shots"], strict=True):
        texts = media._cues(" ".join(s.narration.split()))
        clock = [p for p in parts if q["start_frame"] <= p[0] < p[1] <= q["end_frame"]]
        require(len(texts) == len(clock), f"{s.id} 字幕与送读分段不同，请先按停顿对齐")
        for i, (t, (a, b, label)) in enumerate(zip(texts, clock), 1):
            uid = f"{s.id}-{i:02d}"
            read = media.pronounce(t, s.lexicon)
            key = media._key(ctx.pid, ctx.v, r["sha256"], uid, t, read, a, b)
            lines.append(
                dict(
                    id=uid,
                    start=a,
                    end=b,
                    first_sample=a * 2000,
                    samples=(b - a) * 2000,
                    text=t,
                    read=read,
                    label=label,
                    key=key,
                )
            )
    require(len(parts) == len(lines), "请检查跨镜字幕")
    return lines


def line(ctx, uid):
    row = next((s for s in manifest(ctx) if s["id"] == uid), None)
    require(row, "句号不在本版，请查看分句清单")
    return row


def run(ctx, d):
    q = manifest(ctx)
    dump(ctx, "pickup-list.json", q)
    return dict(
        summary=f"{len(q)} 句 · 48 kHz 录音单",
        rows=[
            {
                "句号": s["id"],
                "读法": s["read"],
                "入帧": s["start"],
                "可录秒": round(s["samples"] / 48000, 3),
                "指纹": s["key"][:10],
            }
            for s in q
        ],
        data=dict(cues=q),
    )
