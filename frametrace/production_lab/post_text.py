"""Caption, pickup and spoken-term edits without invoking speech services."""

import html
import re
from fractions import Fraction

from .core import Result
from .post_base import card, csv_bytes, packet, real, require, schema, seq, whole, word

LIMIT = 86_399_999
CUES = [
    {"start": 80, "end": 1330, "text": "进入磨矿工序"},
    {"start": 1520, "end": 3430, "text": "随后进行分级"},
]
CAPS = ("按时间排序的单行字幕，起止单位毫秒", CUES)


def cues(items):
    out = []
    end = 0
    for item in schema(items, "start end text", hi=1000):
        start = whole(item["start"], end, LIMIT, "字幕起始毫秒")
        end = whole(item["end"], start + 1, LIMIT, "字幕终止毫秒")
        out.append({"start": start, "end": end, "text": word(item["text"], 250)})
    return out


def clock(ms, sep="."):
    s, m = divmod(ms, 1000)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}{sep}{m:03d}"


def srt(d):
    rows = cues(d["cues"])
    chunks = []
    for i, row in enumerate(rows):
        require(
            not any(marker in row["text"] for marker in ("{", "}", "<", ">")),
            "纯文本 SRT 请去掉样式标记",
        )
        chunks.append(
            f"{i + 1}\r\n{clock(row['start'], ',')} --> {clock(row['end'], ',')}\r\n{row['text']}\r\n\r\n"
        )
    return Result(
        "已按毫秒编号排列字幕",
        {"lines": len(rows), "end_ms": rows[-1]["end"]},
        [],
        {"captions.srt": "".join(chunks).encode("utf-8-sig")},
    )


def vtt(d):
    rows = cues(d["cues"])
    speakers = [word(t, 24) for t in seq(d["speakers"], len(rows), len(rows))]
    blocks = ["WEBVTT"]
    for row, s in zip(rows, speakers, strict=True):
        require(not any(c in s for c in "<>&"), "说话人标签不能含标记符号")
        blocks.append(
            f"{clock(row['start'])} --> {clock(row['end'])}\n<v {s}>{html.escape(row['text'])}</v>"
        )
    return Result(
        "输出带说话人标记的 WebVTT",
        {"speakers": sorted(set(speakers)), "count": len(rows)},
        [],
        {"speaker.vtt": ("\n\n".join(blocks) + "\n").encode()},
    )


ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,PingFang SC,42,&H00A5E8FF,&H00FFFFFF,&H001D1710,&H001D1710,0,0,0,0,100,100,0,0,1,2,0,2,64,64,55,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def karaoke(d):
    groups = schema(d["lines"], "start words", hi=300)
    rows = [ASS]
    finish = 0
    for row in groups:
        start = whole(row["start"], finish, 3_599_999, "起始厘秒")
        body = ""
        chars = 0
        finish = start
        for w in schema(row["words"], "text duration", hi=40):
            text = word(w["text"], 24)
            require(not any(c in text for c in "{}\\"), "逐词字幕不能含 ASS 控制字符")
            chars += len(text)
            n = whole(w["duration"], 1, 10000, "词时长（厘秒）")
            body += f"{{\\kf{n}}}{text}"
            finish += n
        require(chars <= 26 and finish < 3600000, "单行过长或累计时长超过 ASS 范围")

        def stamp(v):
            return clock(v * 10)[1:-1]

        rows.append(f"Dialogue: 0,{stamp(start)},{stamp(finish)},Main,,0,0,0,,{body}\n")
    return Result(
        "已将词时长写入 ASS 高亮指令",
        {"lines": len(groups), "end_cs": finish},
        [],
        {"words.ass": "".join(rows).encode()},
    )


def split(d):
    limit = whole(d["length"], 3, 42, "每行字数")
    result = []

    def fragments(text):
        chunks = []
        while len(text) > limit:
            k = max(
                (
                    i + 1
                    for i, c in enumerate(text[:limit])
                    if c in "。？！、，；,.?!; "
                ),
                default=limit,
            )
            chunks.append(text[:k])
            text = text[k:]
        return chunks + [text]

    for row in cues(d["cues"]):
        parts = fragments(row["text"])
        a = row["start"]
        total = row["end"] - a
        n = 0
        for part in parts:
            n += len(part)
            b = row["start"] + round(n * total / len(row["text"]))
            require(a < b and bool(part.strip()), "字幕内容无法均分到当前时窗")
            result.append({"start": a, "end": b, "text": part})
            a = b
    require(len(result) <= 1000, "拆分后字幕过多，请分批")
    return packet(
        "已按标点和字数分配时间窗",
        "split_captions",
        {"cues": result},
        ["按字数估算，需复听词首。"],
    )


def reading(d):
    speed = real(d["cps"], 1, 60, "每秒字数")
    minimum = whole(d["min_gap"], 0, 5000, "安全间隔毫秒")
    rows = cues(d["cues"])
    issues = []
    for i, c in enumerate(rows):
        n = sum(not s.isspace() for s in c["text"])
        duration = c["end"] - c["start"]
        if n * 1000 > speed * duration:
            issues.append(
                {"line": i + 1, "kind": "过快", "cps": round(n * 1000 / duration, 2)}
            )
        if i and (gap := c["start"] - rows[i - 1]["end"]) < minimum:
            issues.append({"line": i + 1, "kind": "间隔不足", "gap_ms": gap})
    return packet(
        f"需复核 {len(issues)} 个字幕时长问题",
        "readability",
        {"issues": issues},
        ["字幕未自动改写"] if issues else [],
    )


def glossary(d):
    terms = {}
    for item in schema(d["terms"], "term reading", hi=100):
        term = word(item["term"], 64)
        require(term not in terms, "术语重复")
        terms[term] = word(item["reading"], 128)
    pattern = re.compile(
        "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    )
    changes = []
    rows = cues(d["cues"])
    for i, row in enumerate(rows):
        source = row["text"]
        spoken = pattern.sub(lambda m: terms[m[0]], source)
        require(len(spoken) <= 300 and "[[" not in spoken, "送读过长或含语音控制符")
        changes.append(
            {
                "id": i + 1,
                "caption": source,
                "spoken": spoken,
                "start": row["start"],
                "end": row["end"],
            }
        )
    return packet(
        "已按最长匹配生成送读副本，保留屏幕文字", "pronunciation", {"lines": changes}
    )


def pickup(d):
    entries = cues(d["cues"])
    idx = whole(d["line"], 1, len(entries), "句序号") - 1
    margin = whole(d["handle"], 0, 2000, "保护毫秒")
    total = whole(d["length"], entries[-1]["end"], LIMIT, "时间线毫秒")
    target = entries[idx]
    start = max(entries[idx - 1]["end"] if idx else 0, target["start"] - margin)
    stop = min(
        entries[idx + 1]["start"] if idx + 1 < len(entries) else total,
        target["end"] + margin,
    )
    ms = whole(d["new_ms"], 1, stop - start, "补录毫秒")
    place = max(start, min(stop - ms, target["start"]))
    return packet(
        "补录窗口不覆盖相邻句",
        "pickup",
        {
            "line": idx + 1,
            "window": [start, stop],
            "insert": [place, place + ms],
            "original": [target["start"], target["end"]],
        },
    )


def retime(d):
    left, right = schema(d["anchors"], "source target", 2, 2)
    x0 = whole(left["source"], 0, LIMIT)
    x1 = whole(right["source"], x0 + 1, LIMIT)
    y0 = whole(left["target"], 0, LIMIT)
    y1 = whole(right["target"], y0 + 1, LIMIT)
    slope = Fraction(y1 - y0, x1 - x0)

    def change(x):
        return y0 + round((x - x0) * slope)

    rows = cues(d["cues"])
    for c in rows:
        c.update(start=change(c["start"]), end=change(c["end"]))
    return packet(
        "按双锚点校正字幕漂移",
        "retime",
        {"scale": [slope.numerator, slope.denominator], "cues": cues(rows)},
    )


def check_numbers(d):
    pattern = re.compile(
        r"[+\-−]?(?:\d+(?:[.]\d+)?|[.]\d+)(?:\s*(?:%|％|℃|°C|kWh|MWh|MW|kW|m³/h|t/h|mm|cm|kg|km|吨|元|秒|米|V|A))?"
    )

    def extract(text):
        return [s.replace(" ", "") for s in pattern.findall(text)]

    issues = []
    for i, r in enumerate(schema(d["pairs"], "script heard", hi=500)):
        a, b = extract(word(r["script"], 320)), extract(word(r["heard"], 320))
        if a != b:
            issues.append({"line": i + 1, "script": a, "transcript": b})
    return packet(
        f"比对发现 {len(issues)} 处数字或单位差异",
        "numbers",
        {"issues": issues},
        ["仅复核所列单位与阿拉伯数字，需对照原声检查口语数字。"],
    )


def bilingual(d):
    a, b = cues(d["main"]), cues(d["other"])
    require(len(a) == len(b), "字幕行数不一致，请先人工拆分或合并")
    rows = []
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        shared = min(x["end"], y["end"]) - max(x["start"], y["start"])
        total = max(x["end"], y["end"]) - min(x["start"], y["start"])
        require(shared * 2 >= total, "双语对应时间重合不足一半")
        rows.append(
            [i + 1, x["start"], x["end"], x["text"], y["text"], y["start"] - x["start"]]
        )
    return Result(
        "按主字幕时间轴合并双语对照表",
        {"lines": len(a), "max_offset_ms": max(abs(r[5]) for r in rows)},
        ["按序号配对，翻译内容需复核"],
        {
            "bilingual.csv": csv_bytes(
                ["line", "start_ms", "end_ms", "main", "other", "offset_ms"], rows
            )
        },
    )


def features():
    return [
        card(
            181,
            "毫秒字幕母版",
            "生成纯文本 SRT，保留片头留白",
            {"cues": CAPS},
            srt,
            "逐行编号，首条起点为 80 ms",
            "有重叠或样式注入时拒绝",
        ),
        card(
            182,
            "多说话人字幕",
            "按讲解者输出带声部标签的 WebVTT",
            {"cues": CAPS, "speakers": ("每句说话人", ["主讲", "工程师"])},
            vtt,
            "保留两位说话人和时码",
            "声部数量不符拒绝",
        ),
        card(
            183,
            "逐词亮起讲解稿",
            "按已核对词时长生成 ASS 动效字幕",
            {
                "lines": (
                    "每行起点与各词时长，单位均为厘秒",
                    [
                        {
                            "start": 35,
                            "words": [
                                {"text": "物料", "duration": 65},
                                {"text": "经过磨矿", "duration": 82},
                            ],
                        }
                    ],
                )
            },
            karaoke,
            "按词累计，末点为 1.82 秒",
            "拒绝未授权的 ASS 控制符或非正词时长",
        ),
        card(
            184,
            "长字幕呼吸点切分",
            "优先使用标点断句，保持原时窗不变",
            {
                "cues": (
                    "字幕时间毫秒",
                    [{"start": 100, "end": 4000, "text": "先核对图纸，再比较设备参数"}],
                ),
                "length": ("每行最多字符", 8),
            },
            split,
            "切分后各时窗首尾相接，首尾不变",
            "不足 1 毫秒的片段会阻止交付",
        ),
        card(
            185,
            "字幕阅读负荷",
            "核对每秒字数和连续字幕最短间隔",
            {
                "cues": CAPS,
                "cps": ("每秒字数上限", 4.5),
                "min_gap": ("最短间隔毫秒", 250),
            },
            reading,
            "标记过快字幕或间隔问题并给出位置",
            "无效速度上限拒绝",
        ),
        card(
            186,
            "术语送读副本",
            "最长词优先，字幕原文与送读文本分离",
            {
                "cues": CAPS,
                "terms": (
                    "术语及送读形式",
                    [
                        {"term": "磨矿", "reading": "磨矿作业"},
                        {"term": "磨", "reading": "摩"},
                    ],
                ),
            },
            glossary,
            "同一位置取最长词且不递归改写",
            "拒绝同名术语或超长读法",
        ),
        card(
            187,
            "句级补录窗口",
            "在临近边界内寻找不覆盖邻句的放置点",
            {
                "cues": CAPS,
                "line": ("替换句序号，从 1 起", 1),
                "handle": ("可用前后余量毫秒", 200),
                "new_ms": ("新录音时长毫秒", 1400),
                "length": ("片长毫秒", 3800),
            },
            pickup,
            "合法补录结束不越过下一句起点",
            "需侵入相邻对白时拒绝",
        ),
        card(
            188,
            "双锚点漂移修正",
            "根据两个实测锚点同步修正偏移与速度",
            {
                "cues": CAPS,
                "anchors": (
                    "原与目标时码，毫秒",
                    [{"source": 0, "target": 100}, {"source": 2000, "target": 2120}],
                ),
            },
            retime,
            "原 2000 ms 精确校至 2120 ms",
            "逆向锚点或负时间拒绝",
        ),
        card(
            189,
            "数字与单位复述核对",
            "对照脚本与已有转写，找出数字顺序和单位差异",
            {
                "pairs": (
                    "脚本与转录对照",
                    [{"script": "供电 12 MW", "heard": "供电 12 kW"}],
                )
            },
            check_numbers,
            "相同数值的单位差异仍被标记",
            "拒绝缺失转写原文",
        ),
        card(
            190,
            "双语对照交接",
            "按行合并中外文字幕并量化译文时间偏移",
            {
                "main": CAPS,
                "other": (
                    "译文时间毫秒",
                    [
                        {"start": 100, "end": 1360, "text": "Grinding"},
                        {"start": 1540, "end": 3400, "text": "Classification"},
                    ],
                ),
            },
            bilingual,
            "按主轨时间输出含偏移量的 CSV",
            "对应区间重合不足一半拒绝导出",
        ),
    ]
