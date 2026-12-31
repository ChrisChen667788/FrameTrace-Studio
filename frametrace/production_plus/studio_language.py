"""Exchange files and language checks on supplied scripts. No translation service."""

import re
import unicodedata
from xml.etree.ElementTree import Element, SubElement, tostring

from ..production_lab.post_base import (
    binary_json,
    csv_bytes,
    require,
    schema,
    seq,
    whole,
    word,
)
from ..production_lab.post_cut import CL, track
from .base import Result, Task


def lang(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,3}", value),
        "语言标签示例 zh-CN 或 en",
    )
    return value


def xml(title, name, root, **data):
    return Result(
        title,
        data,
        files={name: tostring(root, encoding="utf-8", xml_declaration=True)},
    )


def checked(rows, keys="start end text"):
    stop = 0
    for row in schema(rows, keys, hi=200):
        require(whole(row["start"], 0, 86400000) >= stop, "时间窗须按顺序且互不重叠")
        stop = whole(row["end"], row["start"] + 1, 86400000)
        if "text" in row:
            word(row["text"], 500)
    return rows


def ttml(d):
    root = Element(
        "tt", {"xmlns": "http://www.w3.org/ns/ttml", "xml:lang": lang(d["lang"])}
    )
    div = SubElement(SubElement(root, "body"), "div")
    cues = checked(d["cues"])
    for i, c in enumerate(cues, 1):
        SubElement(
            div,
            "p",
            {"xml:id": f"cue{i}", "begin": f"{c['start']}ms", "end": f"{c['end']}ms"},
        ).text = c["text"]
    return xml(
        f"生成 {len(cues)} 条 TTML 字幕",
        "caption.ttml",
        root,
        count=len(cues),
        end=cues[-1]["end"],
    )


def languages(d):
    a, b = lang(d["source"]), lang(d["target"])
    require(a.lower() != b.lower(), "源语和目标语相同")
    return a, b


def xlf(d):
    a, b = languages(d)
    root = Element(
        "xliff", version="1.2", xmlns="urn:oasis:names:tc:xliff:document:1.2"
    )
    file = SubElement(
        root,
        "file",
        {
            "original": "captions",
            "datatype": "plaintext",
            "source-language": a,
            "target-language": b,
        },
    )
    body = SubElement(file, "body")
    cues = checked(d["cues"])
    for i, r in enumerate(cues, 1):
        unit = SubElement(body, "trans-unit", id=str(i))
        SubElement(unit, "source").text = r["text"]
        SubElement(unit, "note").text = f"{r['start']}–{r['end']} ms"
    return xml(
        f"已送译准备 {len(cues)} 个待填译文单元",
        "translate.xlf",
        root,
        count=len(cues),
        languages=[a, b],
    )


def translations(d):
    for r in schema(d["pairs"], "original translated"):
        yield word(r["original"], 500), word(r["translated"], 500)


def tmx(d):
    a, b = languages(d)
    root = Element("tmx", version="1.4")
    SubElement(
        root,
        "header",
        creationtool="FrameTrace",
        creationtoolversion="1",
        segtype="sentence",
        o_tmf="FrameTrace",
        adminlang="en",
        srclang=a,
        datatype="plaintext",
    )
    body = SubElement(root, "body")
    seen = set()
    for item in translations(d):
        if item in seen:
            continue
        seen.add(item)
        unit = SubElement(body, "tu", tuid=str(len(seen)))
        for tag, line in zip([a, b], item):
            SubElement(SubElement(unit, "tuv", {"xml:lang": tag}), "seg").text = line
    return xml(
        f"保留 {len(seen)} 个不同的翻译对",
        "memory.tmx",
        root,
        count=len(seen),
        duplicates=len(d["pairs"]) - len(seen),
    )


def conform(d):
    clips = track(d["clips"])
    fps = whole(d["fps"], 1, 120)
    source = word(d["reel"], 8)
    cues = checked(d["cues"])
    chosen = [c for c in clips if c["reel"] == source]
    require(chosen and len(chosen) * len(cues) <= 10000, "找不到源卷或匹配组合超过一万")
    out = []
    refs = []
    for c in chosen:
        first = c["source"] * 1000
        last = first + c["duration"] * 1000
        offset = c["start"] * 1000 - first
        for i, r in enumerate(cues, 1):
            a = max(first, r["start"] * fps)
            b = min(last, r["end"] * fps)
            if a >= b:
                continue
            start, end = [(x + offset + fps // 2) // fps for x in (a, b)]
            require(end > start, "裁切后存在不足一毫秒的字幕")
            out.append({"start": start, "end": end, "text": r["text"]})
            refs.append(
                {
                    "clip": c["id"],
                    "cue": i,
                    "truncated": b - a < (r["end"] - r["start"]) * fps,
                }
            )
            require(len(out) <= 200, "结果超过 200 条，请分卷、分段提交")
    require(out, "镜头未使用这些字幕所在的源帧")
    data = {"cues": out, "refs": refs}
    n = sum(r["truncated"] for r in refs)
    return Result(
        f"按源卷恢复 {len(out)} 条字幕，{n} 条经镜头边界裁切",
        data,
        ["切点截断的语句需重看。"] if n else [],
        {"conform.json": binary_json(data)},
    )


def tokens(d):
    def fields(s):
        pattern = r"\{[A-Za-z_][A-Za-z0-9_]*\}"
        require(not re.search(r"[{}]", re.sub(pattern, "", s)), "占位符格式须为 {name}")
        return sorted(re.findall(pattern, s))

    rows = []
    for i, (a, b) in enumerate(translations(d), 1):
        x, y = fields(a), fields(b)
        if x != y:
            rows.append({"row": i, "original": x, "translated": y})
    data = {"mismatches": rows, "checked": len(d["pairs"])}
    return Result(
        f"{len(rows)} 行变量名或出现次数不同",
        data,
        files={"variables.json": binary_json(data)},
    )


def variants(d):
    terms = {}
    for i, (a, b) in enumerate(translations(d), 1):
        key = unicodedata.normalize("NFC", " ".join(a.split()))
        terms.setdefault(key, {}).setdefault(b, []).append(i)
    rows = [
        [k, t, " ".join(map(str, ids))]
        for k, versions in terms.items()
        if len(versions) > 1
        for t, ids in versions.items()
    ]
    n = sum(len(v) > 1 for v in terms.values())
    return Result(
        f"{n} 个原句存在多种译法",
        {"conflicts": n, "variants": rows},
        files={"variants.csv": csv_bytes(["source", "target", "rows"], rows)},
    )


def wrap(d):
    limit = whole(d["limit"], 4, 100, "每行列宽")

    def width(s):
        return sum(
            0
            if unicodedata.combining(c)
            else 2
            if unicodedata.east_asian_width(c) in "WF"
            else 1
            for c in s
        )

    rows = []
    for value in seq(d["lines"], hi=200):
        s = word(value, 300)
        choices = []
        if width(s) > limit:
            for i in range(1, len(s)):
                a, b = s[:i].rstrip(), s[i:].lstrip()
                if (
                    b[0] in "。，、：；？！）】」』.,!?:;)"
                    or a[-1] in "（【「『("
                    or unicodedata.combining(b[0])
                ):
                    continue
                if (
                    s[i - 1].isascii()
                    and s[i - 1].isalnum()
                    and s[i].isascii()
                    and s[i].isalnum()
                ):
                    continue
                x, y = width(a), width(b)
                if max(x, y) <= limit:
                    choices.append((abs(x - y), i, [a, b]))
            require(choices, "存在无法在两行内完整排下的文字")
            lines = min(choices)[2]
        else:
            lines = [s]
        rows.append({"lines": lines, "widths": list(map(width, lines))})
    return Result(
        f"完成 {len(rows)} 条单行或双行排版",
        {"rows": rows},
        ["列宽是等宽估算，需按成片字体复核。"],
        {"layout.txt": "\n\n".join("\n".join(r["lines"]) for r in rows).encode()},
    )


def actor(d):
    cues = checked(d["lines"], "start end speaker text")
    who = word(d["speaker"])
    rows = []
    for i, r in enumerate(cues):
        if word(r["speaker"]) == who:
            rows.append(
                [
                    i + 1,
                    r["start"],
                    r["end"] - r["start"],
                    cues[i - 1]["text"] if i else "",
                    r["text"],
                ]
            )
    require(rows, "未找到该说话人的台词")
    return Result(
        f"{who} 共 {len(rows)} 段录制任务",
        {"count": len(rows), "ms": sum(r[2] for r in rows), "takes": rows},
        files={
            "takes.csv": csv_bytes(
                ["cue", "start_ms", "duration_ms", "lead_in", "line"], rows
            )
        },
    )


def pauses(d):
    total = whole(d["end"], 1, 86400000)
    pad = whole(d["guard"], 0, 5000)
    goal = whole(d["length"], 1, total)
    speech = checked(d["speech"], "start end")
    require(speech[-1]["end"] <= total, "对白超出片尾")
    rows = []
    prev = 0
    for s in speech + [{"start": total + pad, "end": total}]:
        stop = s["start"] - pad
        if stop - prev >= goal:
            rows.append({"start": prev, "end": stop, "slack": stop - prev - goal})
        prev = s["end"] + pad
    return Result(
        f"找到 {len(rows)} 处可完整容纳补充讲解的空档",
        {"slots": rows},
        files={
            "slots.csv": csv_bytes(
                ["start", "end", "slack_ms"], [r.values() for r in rows]
            )
        },
    )


def ssml(d):
    root = Element(
        "speak",
        {
            "xmlns": "http://www.w3.org/2001/10/synthesis",
            "version": "1.0",
            "xml:lang": lang(d["lang"]),
        },
    )
    total = 0
    for i, r in enumerate(schema(d["lines"], "text pause"), 1):
        SubElement(root, "mark", name=f"line_{i}").tail = word(r["text"], 500)
        p = whole(r["pause"], 0, 10000)
        if p:
            SubElement(root, "break", time=f"{p}ms")
        total += p
    return xml(
        f"生成带句号标记的送读文件，显式停顿合计 {total} ms",
        "speech.ssml",
        root,
        pauses_ms=total,
        count=len(d["lines"]),
    )


CUES = (
    "毫秒字幕，start 含、end 不含",
    [
        {"start": 0, "end": 1300, "text": "先看进料口。"},
        {"start": 1500, "end": 2900, "text": "再看筛网。"},
    ],
)
LANG = ("语言代码", "zh-CN")
PAIR = {"source": LANG, "target": ("目标语代码", "en")}
TRANS = (
    "双语表",
    [
        {"original": "进料口", "translated": "Inlet"},
        {"original": "进料口", "translated": "Feed inlet"},
        {"original": "进料口", "translated": "Inlet"},
    ],
)


def features():
    return [
        Task(
            331,
            "TTML 字幕交接",
            "导出含语言代码和毫秒时窗的 TTML 文本轨",
            {"cues": CUES, "lang": LANG},
            ttml,
            "两句均保留绝对毫秒和间隙",
            "拒绝交叠字幕",
        ),
        Task(
            332,
            "XLIFF 送译单",
            "将字幕拆成 XLIFF 1.2 单元，原时间窗写入备注，供译者填写",
            {"cues": CUES, **PAIR},
            xlf,
            "保留单元编号与两种语言",
            "拒绝相同语种",
        ),
        Task(
            333,
            "TMX 译句库",
            "对已有双语句对按原文与译文双列去重，导出 TMX",
            {"pairs": TRANS, **PAIR},
            tmx,
            "去除一组重复，保留两种译法",
            "拒绝空白译文",
        ),
        Task(
            334,
            "随剪辑套回源字幕",
            "按源卷和片段取用范围截取、复制并换算为成片毫秒",
            {
                "reel": ("字幕对应源卷", "P1"),
                "fps": ("整数帧率", 24),
                "clips": CL,
                "cues": CUES,
            },
            conform,
            "首句从 0 至 800 ms",
            "拒绝未知源卷",
        ),
        Task(
            335,
            "译文占位符核对",
            "允许变量调整语序，逐行核对变量名和重复次数",
            {
                "pairs": (
                    "带花括号变量的原译文",
                    [{"original": "电压 {v} {unit}", "translated": "Voltage {v}"}],
                )
            },
            tokens,
            "发现漏掉的 {unit}",
            "拒绝花括号不配对",
        ),
        Task(
            336,
            "重复原句译法归并",
            "归并空格和 Unicode 等价原句，按译文列出不同译法及行号",
            {"pairs": TRANS},
            variants,
            "Inlet 归并至 1、3 行",
            "拒绝不完整句对",
        ),
        Task(
            337,
            "字幕双行均衡",
            "按中西文字宽估算换行，避免行首常见标点和截开英文单词",
            {
                "lines": (
                    "逐条字幕",
                    ["检查入口压力，再确认出口流量。", "Read sensor A"],
                ),
                "limit": ("行宽上限，汉字占两列", 18),
            },
            wrap,
            "第一条均衡断行，第二条保留",
            "单词过长时拒绝",
        ),
        Task(
            338,
            "分角色录音单",
            "按角色提取台词和时窗，附上句作为接话提示",
            {
                "speaker": ("目标说话人", "乙"),
                "lines": (
                    "多人毫秒台本",
                    [dict(c, speaker=w) for c, w in zip(CUES[1], ["甲", "乙"])],
                ),
            },
            actor,
            "乙的台词含甲的上句提示",
            "拒绝找不到角色",
        ),
        Task(
            339,
            "口述影像空档",
            "从对白占用区扣除保护间隔，找出完整容纳补充解说的位置",
            {
                "speech": (
                    "对白毫秒时窗",
                    [{"start": 0, "end": 1200}, {"start": 3400, "end": 4900}],
                ),
                "end": ("片尾 ms", 6000),
                "guard": ("对白两侧缓冲 ms", 150),
                "length": ("补充讲解时长 ms", 1500),
            },
            pauses,
            "1350 至 3250 ms 可用",
            "拒绝越过片尾的对白",
        ),
        Task(
            340,
            "SSML 停连与标记",
            "按句编号插入送读标记与显式停顿，转义原稿，不发送合成",
            {
                "lang": LANG,
                "lines": (
                    "句末停顿毫秒",
                    [
                        {"text": "装置从这里启动。", "pause": 500},
                        {"text": "注意进料方向。", "pause": 180},
                    ],
                ),
            },
            ssml,
            "两个标记，停顿共 680 ms",
            "拒绝负停顿",
        ),
    ]
