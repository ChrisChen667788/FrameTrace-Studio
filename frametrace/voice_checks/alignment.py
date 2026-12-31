"""Revision-controlled pronunciation and imported ASR word windows."""

import re
from bisect import bisect_right
from fractions import Fraction
from math import ceil

from ..advisor.cases_core import (
    amount,
    digest,
    enum,
    integer,
    items,
    need,
    ratio,
    rows,
    sha,
    text,
    token,
)
from ..advisor.cases_power import _timestamp
from ..power_review.common import artifact, fields
from ..power_review.energy import read_numbers
from .rights import RATE

DEFAULT = {
    "mining": {
        "CaF₂": "氟化钙",
        "CaF2": "氟化钙",
        "t/h": "吨每小时",
        "重选": "重选（zhòng xuǎn）",
        "矿浆": "矿浆",
        "μm": "微米",
        "萤石": "萤石",
    },
    "power": {
        "MWh": "兆瓦时",
        "MW": "兆瓦",
        "kWh": "千瓦时",
        "kW": "千瓦",
        "kV": "千伏",
        "厂用电": "厂用电",
        "AGC": "自动发电控制",
        "调度": "调度（diào dù）",
    },
    "bank": {
        "银行": "银行（yín háng）",
        "行长": "行长（háng zhǎng）",
        "信用卡": "信用卡",
        "IVR": "交互式语音应答",
        "OCR": "光学字符识别",
        "T+1": "次日（口径待复核）",
    },
}


def terms(d):
    fields(d, "industry lines overrides", "approved_revision")
    domain = enum(d["industry"], DEFAULT)
    table = dict(DEFAULT[domain])
    changes = {}
    for k, r in (
        rows(d["overrides"]) if items(d["overrides"], 100, True) else {}
    ).items():
        fields(r, "id term reading reviewer")
        label = text(r["term"], 64)
        need(label not in changes, "同一术语有不同修订")
        table[label] = text(r["reading"], 96)
        changes[label] = {"id": k, "reviewer": token(r["reviewer"])}
    version = digest([domain, table, changes])
    pinned = d.get("approved_revision")
    invalid = pinned is not None and sha(pinned) != version
    pattern = re.compile(
        "|".join(
            ("(?<![a-zA-Z])" if x[0].isascii() and x[0].isalpha() else "")
            + re.escape(x)
            + ("(?![a-zA-Z])" if x[-1].isascii() and x[-1].isalpha() else "")
            for x in sorted(table, key=len, reverse=True)
        )
    )
    output = []
    issues = []
    for k, row in rows(items(d["lines"], 100)).items():
        fields(row, "id script")
        line = text(row["script"], 500)
        matches = []
        chunks = []
        cursor = 0
        for m in pattern.finditer(line):
            term = m.group()
            value = table[term]
            value, _, note = value.partition("（")
            chunks.append(read_numbers(line[cursor : m.start()]))
            chunks.append(value)
            matches.append(
                {
                    "term": term,
                    "index": [m.start(), m.end()],
                    "reading": value,
                    "note": note.rstrip("）"),
                    "review": changes.get(term),
                }
            )
            cursor = m.end()
        chunks.append(read_numbers(line[cursor:]))
        spoken = "".join(chunks)
        need(len(spoken) <= 1600, "读法展开过长")
        if re.search("[A-Za-z]", spoken) or any("待复核" in x["note"] for x in matches):
            issues.append(k + " 含未决缩写或口径，须核对")
        output.append(
            {
                "id": k,
                "script": line,
                "spoken": spoken,
                "matches": matches,
                "revision": digest([line, version]),
            }
        )
    if invalid:
        issues.append("术语表已修订，撤销旧审阅")
    return {
        "revision": version,
        "lines": output,
        "issues": issues,
        "state": "blocked" if issues else "review",
        "needs_listening": True,
    }


def alignment(d):
    """Import Whisper-style segments (seconds). Warp monotonically between manual anchors."""
    fields(d, "fps samples segments anchors")
    fps = ratio(d["fps"])
    total = integer(d["samples"], 1, 10**11)
    need(1 <= fps <= 240, "帧率不受支持")
    words = []
    last = 0
    for n, seg in enumerate(items(d["segments"], 100)):
        fields(seg, "words")
        for w in items(seg["words"]):
            fields(w, "word start end", "probability object")
            a, b = [round(amount(w[t]) * RATE) for t in ("start", "end")]
            need(last <= a < b <= total, "识别词窗重叠或越界")
            last = b
            confidence = amount(w.get("probability", 1))
            need(confidence <= 1, "置信度不在范围内")
            label = text(w["word"], 80)
            need("-->" not in label, "词中不允许字幕时间标记")
            words.append((n, a, b, label, w.get("object"), confidence))
            need(len(words) <= 3000, "词数过多，请分章校准")
    anchors = []
    for p in items(d["anchors"], 100, True):
        fields(p, "word_index sample")
        src = words[integer(p["word_index"], 0, len(words) - 1)][1]
        target = integer(p["sample"], 0, total - 1)
        if anchors:
            need(src > anchors[-1][0] and target > anchors[-1][1], "人工锚点次序冲突")
        anchors.append((src, target))
    pos = [s for s, _ in anchors]

    def correct(t):
        i = bisect_right(pos, t)
        if not anchors:
            return t
        if i in (0, len(pos)):
            s, a = anchors[0 if not i else -1]
            return t + a - s
        s, a = anchors[i - 1]
        e, b = anchors[i]
        return a + round(Fraction((t - s) * (b - a), e - s))

    out = []
    issues = []
    for i, (seg, begin, end, label, obj, p) in enumerate(words):
        a, b = correct(begin), correct(end)
        need(0 <= a < b <= total, "人工调整令词窗越界或为空")
        frame = a * fps // RATE
        if p < Fraction(7, 10):
            issues.append(f"第 {i + 1} 词置信度低，请听审")
        out.append(
            {
                "word": label,
                "segment": seg,
                "samples": [a, b],
                "frames": [frame, ceil(b * fps / RATE)],
                "shift_frames": frame - begin * fps // RATE,
                "target": token(obj) if obj else None,
            }
        )
    lines = []
    for i in range(len(d["segments"])):
        group = [x for x in out if x["segment"] == i]
        a, b = group[0]["samples"][0], group[-1]["samples"][1]
        start, end = round(Fraction(a * 1000, RATE)), round(Fraction(b * 1000, RATE))
        need(start < end, "语句不足一毫秒")
        lines.append(
            f"{i + 1}\n{_timestamp(start)} --> {_timestamp(end)}\n{''.join(x['word'] for x in group)}\n"
        )
    return {
        "words": out,
        "issues": issues,
        "artifacts": [
            artifact("aligned.srt", "application/x-subrip", "\n".join(lines))
        ],
        "anchors": len(anchors),
        "frames": ceil(total * fps / RATE),
        "rate": RATE,
    }
