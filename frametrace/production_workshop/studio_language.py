"""Offline caption timing, recording and bilingual QA. Never contacts a TTS provider."""

import itertools
import json
import re
import unicodedata
from collections import Counter
from fractions import Fraction

from ..production_lab.post_base import (
    csv_bytes,
    packet,
    require,
    schema,
    seq,
    whole,
    word,
)
from ..production_lab.post_text import ASS, CAPS, LIMIT, clock, cues, srt
from .base import Result, Task

BI = (
    "双语行，起止为毫秒",
    [
        {
            "start": 80,
            "end": 1330,
            "source": "矿浆进入磨机",
            "target": "Slurry enters the mill.",
        },
        {
            "start": 1520,
            "end": 3430,
            "source": "检查泵速",
            "target": "Check pump speed.",
        },
    ],
)


def bilingual(data):
    last = 0
    for row in schema(data, "start end source target"):
        start = whole(row["start"], last, LIMIT)
        last = whole(row["end"], start + 1, LIMIT)
        yield start, last, word(row["source"], 250), word(row["target"], 250)


def ass(d):
    def tc(ms):
        require(ms % 10 == 0 and ms < 36000000, "ASS 时间限十小时内，须对齐 10 ms")
        return clock(ms)[1:-1]

    lines = []
    for a, b, src, dst in bilingual(d["cues"]):
        require(not any(t in src + dst for t in "{}\\"), "不能含 ASS 控制字符")
        lines.append(
            f"Dialogue: 0,{tc(a)},{tc(b)},Main,,0,0,0,,{src}\\N{{\\fs32\\c&HFFFFFF&}}{dst}\n"
        )
    return Result(
        f"写入 {len(lines)} 条双语 ASS",
        {"count": len(lines)},
        files={"bilingual.ass": (ASS + "".join(lines)).encode("utf-8-sig")},
    )


def glossary(d):
    terms = {}
    for row in schema(d["terms"], "source target", 1, 120):
        src = word(row["source"], 40)
        require(src not in terms, "同一源术语有多条规则")
        terms[src] = word(row["target"], 80)
    missing = []
    for i, (_, _, src, dst) in enumerate(bilingual(d["cues"]), 1):
        for old, new in terms.items():
            if old in src and new.casefold() not in dst.casefold():
                missing.append([i, old, new])
                require(len(missing) <= 2500, "缺项过多，请分段检查")
    return Result(
        f"逐字比对发现 {len(missing)} 个术语未命中",
        {"missing": missing},
        ["子串核对不判断译义或变形。"],
        {"glossary.csv": csv_bytes(["line", "source", "required"], missing)},
    )


def align(d):
    original = cues(d["original"])
    translation = cues(d["translation"])
    rows = []
    for i, c in enumerate(original):
        matches = []
        for j, v in enumerate(translation):
            overlap = min(c["end"], v["end"]) - max(c["start"], v["start"])
            if overlap > 0:
                matches.append([j + 1, overlap])
        rows.append(
            {
                "line": i + 1,
                "matches": matches,
                "uncovered_ms": c["end"] - c["start"] - sum(m[1] for m in matches),
            }
        )
    return packet(
        f"{sum(v['uncovered_ms'] > 0 for v in rows)} 条原文未被译轨完全覆盖",
        "overlap",
        {"coverage": rows},
    )


def stretch(d):
    a, b = [whole(v, 1, 120) for v in seq(d["rates"], 2, 2)]
    shift = whole(d["offset"], -LIMIT, LIMIT)
    rows = []
    for row in cues(d["cues"]):
        rows.append(
            row | {k: round(Fraction(row[k] * a, b)) + shift for k in ["start", "end"]}
        )
    output = srt({"cues": rows})
    output.data["cues"] = rows
    output.summary = f"{a} 转 {b} fps 逐帧套底，时长系数 {a}/{b}"
    return output


def split(d):
    cuts = [whole(x, 1, LIMIT) for x in seq(d["cuts"])]
    require(cuts == sorted(set(cuts)), "切点须严格递增")
    out = []
    for row in cues(d["cues"]):
        times = [
            row["start"],
            *(v for v in cuts if row["start"] < v < row["end"]),
            row["end"],
        ]
        out.extend(row | {"start": a, "end": b} for a, b in itertools.pairwise(times))
    master = srt({"cues": out})
    master.summary = f"按画面切点切为 {len(out)} 条，保留原文"
    master.data["cues"] = out
    return master


def punctuation(d):
    pairs = {"（": "）", "【": "】", "「": "」", "“": "”", "(": ")", "[": "]"}
    issues = []
    for i, c in enumerate(cues(d["cues"]), 1):
        stack = []
        for j, x in enumerate(c["text"], 1):
            if x in pairs:
                stack.append((j, pairs[x]))
            elif x in pairs.values():
                if stack and x == stack[-1][1]:
                    stack.pop()
                else:
                    issues.append([i, j, "孤立右符号", x])
            require(len(issues) + len(stack) <= 10000, "标记过多")
        issues.extend([i, j, "缺失右符号", v] for j, v in stack)
    return packet(f"逐条发现 {len(issues)} 个配对问题", "brackets", {"issues": issues})


def numbers(d):
    digits = re.compile(r"[-+]?\d+(?:[.,]\d+)*%?")

    def tokens(s):
        return Counter(
            digits.findall(unicodedata.normalize("NFKC", s).replace("−", "-"))
        )

    rows = []
    for i, (_, _, a, b) in enumerate(bilingual(d["cues"]), 1):
        x, y = tokens(a), tokens(b)
        if x != y:
            rows.append(
                {
                    "line": i,
                    "missing": list((x - y).elements()),
                    "added": list((y - x).elements()),
                }
            )
    return Result(
        f"源译数字差异 {len(rows)} 行",
        {"changes": rows},
        ["仅按数字、符号、百分号与次数对照，不换算小数分隔符或单位。"],
        {"numerals.json": json.dumps(rows, ensure_ascii=False).encode()},
    )


def voice_map(d):
    terms = {}
    for row in schema(d["terms"], "text reading", 1, 150):
        key = word(row["text"], 60)
        require(key not in terms, "发音条目重复")
        terms[key] = word(row["reading"], 80)
    pattern = re.compile(
        "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    )
    hits = []
    for i, c in enumerate(cues(d["cues"]), 1):
        for m in pattern.finditer(c["text"]):
            hits.append(
                [i, c["start"], m.start(), m.end(), m.group(), terms[m.group()]]
            )
            require(len(hits) <= 5000, "术语过密，需分段")
    return Result(
        f"定位 {len(hits)} 个提词提示",
        {"hits": hits},
        files={
            "prompts.csv": csv_bytes(
                ["line", "cue_start_ms", "first_char", "stop_char", "term", "read_as"],
                hits,
            )
        },
    )


def slate(d):
    fps = whole(d["fps"], 1, 120)
    rows = []
    previous = 0
    for i, c in enumerate(cues(d["cues"]), 1):
        start = c["start"] * fps // 1000
        stop = (c["end"] * fps + 999) // 1000
        rows.append([i, start, stop, max(0, previous - start), c["text"]])
        previous = stop
    return Result(
        f"向外取整后 {sum(r[3] > 0 for r in rows)} 处共帧",
        {"rows": rows},
        files={
            "cue-frames.csv": csv_bytes(
                ["line", "start", "stop_exclusive", "overlap", "text"], rows
            )
        },
    )


def takes(d):
    spans = cues(d["cues"])
    seen = set()
    groups = {}
    for take in schema(d["takes"], "line id duration"):
        idx = whole(take["line"], 1, len(spans))
        take_id = word(take["id"], 60)
        require(take_id not in seen, "录音编号重复")
        seen.add(take_id)
        delta = (
            spans[idx - 1]["end"]
            - spans[idx - 1]["start"]
            - whole(take["duration"], 1, LIMIT)
        )
        if delta >= 0:
            groups.setdefault(idx, []).append((delta, take_id))
    selected = []
    for i in range(1, len(spans) + 1):
        opts = groups.get(i, [])
        best = min((x[0] for x in opts), default=None)
        selected.append(
            {
                "line": i,
                "padding_ms": best,
                "choices": sorted(name for n, name in opts if n == best),
            }
        )
    return packet(
        f"{len(spans) - len(groups)} 条缺少可容纳的录音",
        "takes",
        {"selected": selected},
    )


def features():
    return [
        Task(
            481,
            "双语 ASS 双行母版",
            "上下行同一时间窗，译文使用次级字号",
            {"cues": BI},
            ass,
            "输出两条事件，精度为 10 ms",
            "含样式注入拒绝",
        ),
        Task(
            482,
            "译文术语漏项表",
            "按原文中的术语定位译文未命中行",
            {
                "cues": BI,
                "terms": ("源词与必选译法", [{"source": "泵速", "target": "pump rpm"}]),
            },
            glossary,
            "仅第二句缺指定译法",
            "重复源术语拒绝",
        ),
        Task(
            483,
            "译轨时间覆盖",
            "按时间交集匹配一对多字幕并计算空缺时长",
            {
                "original": CAPS,
                "translation": (
                    "已翻译字幕",
                    [{"start": 100, "end": 2000, "text": "Grinding and grading"}],
                ),
            },
            align,
            "首条未覆盖 20 ms",
            "译轨叠压拒绝",
        ),
        Task(
            484,
            "帧率重解释字幕套底",
            "同一帧序列重解释为另一整数帧率，逐点换算毫秒后移位",
            {
                "cues": CAPS,
                "rates": ("源和目标帧率", [24, 25]),
                "offset": ("平移毫秒", 100),
            },
            stretch,
            "首句从第 177 ms 开始",
            "负时间拒绝",
        ),
        Task(
            485,
            "切点拆分字幕事件",
            "切断跨剪辑点的显示事件并保持文字连续",
            {"cues": CAPS, "cuts": ("切点毫秒", [600, 900])},
            split,
            "拆成四个显示事件",
            "切点重复拒绝",
        ),
        Task(
            486,
            "字幕成对标点核对",
            "按嵌套次序检查单行括号和中文引号",
            {"cues": ("字幕", [{"start": 0, "end": 900, "text": "观察（回水管"}])},
            punctuation,
            "第 3 字缺右括号",
            "空行拒绝",
        ),
        Task(
            487,
            "双语数字保真清单",
            "忽略全半角后按次数核对正负号、数字及百分号",
            {
                "cues": (
                    "双语字幕",
                    [
                        {
                            "start": 10,
                            "end": 1990,
                            "source": "增长１２％",
                            "target": "Increase of 21%",
                        }
                    ],
                )
            },
            numbers,
            "缺少 12%，新增 21%",
            "空译文拒绝",
        ),
        Task(
            488,
            "录音术语逐字定位",
            "最长优先匹配原稿中的读音提示，输出行与字符区间",
            {
                "cues": CAPS,
                "terms": (
                    "词形与读音",
                    [
                        {"text": "磨矿", "reading": "mó kuàng"},
                        {"text": "磨", "reading": "mó"},
                    ],
                ),
            },
            voice_map,
            "首行从字符偏移 2 到 4，只取长词",
            "重复词形拒绝",
        ),
        Task(
            489,
            "字幕帧边界共帧检查",
            "时间窗向两侧扩展到整帧，标注相邻字幕重合范围",
            {"cues": CAPS, "fps": ("整数帧率", 24)},
            slate,
            "首句覆盖第 1 到 31 帧",
            "零帧率拒绝",
        ),
        Task(
            490,
            "补录条次适配",
            "按时间窗找出不变速且空白最短的条次，保留并列",
            {
                "cues": CAPS,
                "takes": (
                    "行号、条次和时长毫秒",
                    [
                        {"line": 1, "id": "B", "duration": 1100},
                        {"line": 1, "id": "C", "duration": 1200},
                    ],
                ),
            },
            takes,
            "第一句选 C，第二句待录",
            "重用录音编号拒绝",
        ),
    ]
