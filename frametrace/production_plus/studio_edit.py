"""Half-open edits using the same clip contract as the earlier single-track tools."""

import itertools
import re
from fractions import Fraction

from ..production_lab.post_base import (
    binary_json,
    csv_bytes,
    require,
    schema,
    seq,
    whole,
    word,
)
from ..production_lab.post_cut import CL, CLIPS, FPS, end, track
from .base import Result, Task


def checked(*lanes):
    lengths = {}
    for clips in lanes:
        for c in track(clips):
            reel = c["reel"]
            require(
                lengths.setdefault(reel, c["length"]) == c["length"],
                "同一卷号的源总帧数不一致",
            )


def concat(d):
    fps = whole(d["fps"], 1, 120)
    clips = track(d["clips"])
    checked(clips)
    cursor = 0
    lines = ["ffconcat version 1.0"]
    for c in clips:
        require(c["start"] == cursor, "串剪清单不支持时间线空白")
        reel = c["reel"]
        require(
            re.fullmatch("[A-Za-z0-9_-]+", reel),
            "MOV 卷号只能使用字母、数字、横杠和下划线",
        )
        lines += [
            f"file '{reel}.mov'",
            f"inpoint {c['source'] / fps:.9f}",
            f"outpoint {(c['source'] + c['duration']) / fps:.9f}",
            f"duration {c['duration'] / fps:.9f}",
        ]
        cursor = end(c)
    return Result(
        f"生成 {len(clips)} 段本地串剪清单",
        {"frames": cursor, "fps": fps, "clips": clips},
        ["请在同目录放入从零起算的同规格 MOV，长 GOP 可能带入切点前后帧，需解码复核。"],
        {"cuts.ffconcat": ("\n".join(lines) + "\n").encode()},
    )


def chapters(d):
    rows = schema(d["chapters"], "start title")
    fps = whole(d["fps"], 1, 120)
    stop = whole(d["end"], 1)
    starts = [whole(c["start"]) for c in rows] + [stop]
    lines = [";FFMETADATA1"]
    out = []
    for c, a, b in zip(rows, starts, starts[1:]):
        require(b > a, "章节起帧须递增且小于片尾")
        title = word(c["title"])
        escaped = re.sub(r"([\\=;#])", r"\\\1", title)
        lines += [
            "[CHAPTER]",
            f"TIMEBASE=1/{fps}",
            f"START={a}",
            f"END={b}",
            f"title={escaped}",
        ]
        out.append({"start": a, "end": b, "title": title})
    return Result(
        f"写入 {len(out)} 个章节及各自终点",
        {"chapters": out, "fps": fps},
        files={"chapters.ffmetadata": ("\n".join(lines) + "\n").encode()},
    )


def dropframe(d):
    rate = whole(d["nominal"], 30, 60)
    require(rate in (30, 60), "仅支持标称 30 或 60 的丢帧码")
    skip = rate // 15
    rows = []
    for tc in seq(d["marks"]):
        require(
            isinstance(tc, str)
            and re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2};[0-9]{2}", tc),
            "时间码示例 00:01:00;02",
        )
        h, m, s, f = map(int, re.split("[:;]", tc))
        require(h < 24 and m < 60 and s < 60 and f < rate, "时间码字段越界")
        minute = 60 * h + m
        require(minute % 10 == 0 or s or f >= skip, "输入了整分钟被跳过的帧号")
        omitted = skip * (minute - minute // 10)
        frame = ((minute * 60 + s) * rate + f) - omitted
        rows.append(
            {
                "tc": tc,
                "omitted": omitted,
                "frame": frame,
                "seconds": frame * 1001 / (rate * 1000),
            }
        )
    return Result(
        f"按 {rate * 1000}/1001 fps 展开 {len(rows)} 个标记",
        {"marks": rows},
        files={"drop.csv": csv_bytes(rows[0].keys(), [r.values() for r in rows])},
    )


def edited(name, clips, **info):
    clips.sort(key=lambda c: c["start"])
    checked(clips)
    data = dict(clips=clips, frames=end(clips[-1]), **info)
    return Result(
        f"更新后 {len(clips)} 段，时间线长 {data['frames']} 帧",
        data,
        files={name + ".json": binary_json(data)},
    )


def slide(d):
    clips = track(d["clips"])
    i = next((i for i, c in enumerate(clips) if c["id"] == d["id"]), -1)
    require(0 < i < len(clips) - 1, "需要指定有左右邻镜的片段")
    left, c, right = clips[i - 1 : i + 2]
    require(end(left) == c["start"] and end(c) == right["start"], "三镜必须相邻")
    delta = whole(d["delta"], -1000000, 1000000, "滑移帧")
    require(delta != 0, "滑移帧不能为零")
    left["duration"] += delta
    c["start"] += delta
    right["duration"] -= delta
    right["source"] += delta
    right["start"] += delta
    return edited("slide", clips, delta=delta)


def splice(d, *, overwrite):
    clips = track(d["clips"])
    patch = track([d["patch"]])[0]
    checked(clips, [patch])
    start = patch["start"]
    length = patch["duration"]
    stop = end(patch) if overwrite else start
    require(stop <= end(clips[-1]), "剪接点超出原时间线")
    require(all(c["id"] != patch["id"] for c in clips), "新增片段编号重复")
    out = [patch]
    for c in clips:
        if end(c) <= start:
            out.append(c)
        elif c["start"] >= stop:
            out.append(dict(c, start=c["start"] + (0 if overwrite else length)))
        else:
            keep_head = c["start"] < start
            if keep_head:
                out.append(dict(c, duration=start - c["start"]))
            if end(c) > stop:
                out.append(
                    dict(
                        c,
                        id=c["id"] + "-tail" if keep_head else c["id"],
                        start=end(patch),
                        duration=end(c) - stop,
                        source=c["source"] + stop - c["start"],
                    )
                )
    return edited(
        "replace" if overwrite else "insert", out, changed=[start, end(patch)]
    )


def insert(d):
    return splice(d, overwrite=False)


def replace(d):
    return splice(d, overwrite=True)


def locate(clips, t):
    return next((c for c in clips if c["start"] <= t < end(c)), None)


def markers(d):
    old, new = (track(d[k]) for k in ("old", "new"))
    checked(old, new)
    rows = []
    missing = ambiguous = 0
    for m in schema(d["marks"], "frame note", hi=100):
        t = whole(m["frame"])
        note = word(m["note"])
        c = locate(old, t)
        require(c is not None, "旧版标记位于画面空白")
        source = c["source"] + t - c["start"]
        hits = [
            b["start"] + source - b["source"]
            for b in new
            if b["reel"] == c["reel"]
            and b["source"] <= source < b["source"] + b["duration"]
        ]
        missing += not hits
        ambiguous += len(hits) > 1
        rows.append(
            {"old": t, "note": note, "reel": c["reel"], "source": source, "new": hits}
        )
    data = {"marks": rows, "missing": missing, "ambiguous": ambiguous}
    return Result(
        f"迁移 {len(rows)} 条批注，{missing} 条原帧已剪掉，{ambiguous} 条出现多次",
        data,
        ["空列表和多位置标记需手工取舍"] if missing or ambiguous else [],
        {"markers.json": binary_json(data)},
    )


def pulls(d):
    clips = track(d["clips"])
    checked(clips)
    handle = whole(d["handle"], 0, 10000, "预留帧")
    out = []
    raw = 0
    for c in sorted(clips, key=lambda x: (x["reel"], x["source"])):
        a = max(0, c["source"] - handle)
        b = min(c["length"], c["source"] + c["duration"] + handle)
        raw += b - a
        if out and out[-1]["reel"] == c["reel"] and a <= out[-1]["end"]:
            out[-1]["end"] = max(b, out[-1]["end"])
            out[-1]["ids"].append(c["id"])
        else:
            out.append({"reel": c["reel"], "start": a, "end": b, "ids": [c["id"]]})
    total = sum(c["end"] - c["start"] for c in out)
    return Result(
        f"回批 {len(out)} 个源区间，去重节省 {raw - total} 帧",
        {"ranges": out, "total": total, "saved": raw - total},
        files={
            "pull.csv": csv_bytes(
                ["reel", "start", "end", "clips"],
                [[c["reel"], c["start"], c["end"], " ".join(c["ids"])] for c in out],
            )
        },
    )


def diff(d):
    old, new = (track(d[k]) for k in ("old", "new"))
    checked(old, new)
    times = sorted({t for c in old + new for t in [c["start"], end(c)]})

    def source(clips, t):
        c = locate(clips, t)
        return f"{c['reel']}:{c['source'] + t - c['start']}" if c else None

    rows = []
    for a, b in itertools.pairwise(times):
        before, after = source(old, a), source(new, a)
        if before != after:
            rows.append({"start": a, "end": b, "before": before, "after": after})
    changed = sum(r["end"] - r["start"] for r in rows)
    return Result(
        f"共 {changed} 帧的引用有变化",
        {"changed": changed, "ranges": rows},
        files={
            "recheck.csv": csv_bytes(
                ["start", "end", "before", "after"], [r.values() for r in rows]
            )
        },
    )


def audio_grid(d):
    n = whole(d["numerator"], 1, 120000, "帧率分子")
    den = whole(d["denominator"], 1, 10000, "帧率分母")
    require(1 <= n / den <= 240, "帧率须为 1 至 240")
    rate = whole(d["rate"], 8000, 192000, "采样率")
    start = whole(d["start"])
    count = whole(d["count"], 1, 20000)
    ratio = Fraction(rate * den, n)
    cuts = [round(ratio * i) for i in range(start, start + count + 1)]
    table = [
        [i + start, a, b, b - a] for i, (a, b) in enumerate(itertools.pairwise(cuts))
    ]
    return Result(
        f"覆盖 {count} 帧，累计 {cuts[-1] - cuts[0]} 个样点帧",
        {
            "start": cuts[0],
            "end": cuts[-1],
            "sizes": sorted({r[3] for r in table}),
            "samples": cuts[-1] - cuts[0],
        },
        files={
            "sample-grid.csv": csv_bytes(["frame", "first", "end", "samples"], table)
        },
    )


PATCH = (
    "待接入片段，start 为接入帧",
    {
        "id": "Macro",
        "reel": "M1",
        "start": 36,
        "source": 8,
        "duration": 20,
        "length": 64,
    },
)
THREE = [
    *CLIPS,
    {
        "id": "Fan",
        "reel": "P1",
        "start": 120,
        "source": 60,
        "duration": 24,
        "length": 120,
    },
]
VERSIONS = {
    "old": CL,
    "new": ("新版同帧率剪辑表", [dict(CLIPS[1], start=0), dict(CLIPS[0], start=72)]),
}


def features():
    return [
        Task(
            301,
            "MOV 串剪清单",
            "将连续片段写成 FFmpeg 可读的 ffconcat 入出点和时长",
            {"clips": CL, "fps": FPS},
            concat,
            "第二段从源 1 秒起取 3 秒",
            "拒绝时间线空白及路径字符",
        ),
        Task(
            302,
            "章节嵌入表",
            "按各章首帧推导章尾，导出 FFmetadata 章节",
            {
                "fps": FPS,
                "chapters": (
                    "按起帧递增的章节",
                    [
                        {"start": 0, "title": "装置概览"},
                        {"start": 48, "title": "检修演示"},
                    ],
                ),
                "end": ("全片结束帧，不含", 120),
            },
            chapters,
            "首章在 48 帧结束且不重叠",
            "拒绝起帧倒序或空章",
        ),
        Task(
            303,
            "丢帧码解算",
            "把 29.97 或 59.94 制式的时间码批量还原为绝对帧",
            {
                "nominal": ("标称帧率 30 或 60", 30),
                "marks": (
                    "分号分隔帧位",
                    ["00:00:59;29", "00:01:00;02", "00:10:00;00"],
                ),
            },
            dropframe,
            "跨分钟首两条标记相邻，第十分钟为 17982 帧",
            "拒绝被跳过的帧号",
        ),
        Task(
            304,
            "三镜联动滑移",
            "保留中镜源区间和时长，联动修剪两侧邻镜",
            {
                "clips": ("至少三段相邻片段", THREE),
                "id": ("中镜编号", "Valve"),
                "delta": ("正值向片尾移动", 6),
            },
            slide,
            "中镜后移 6 帧，片尾保持 144 帧",
            "拒绝跨空白及越界修剪",
        ),
        Task(
            305,
            "插剪并顺延",
            "从一个片段内部或镜间插入新镜，后续内容整体顺延",
            {"clips": CL, "patch": PATCH},
            insert,
            "全长增加 20 帧，原镜尾段保持源帧连续",
            "拒绝越过片尾、编号冲突",
        ),
        Task(
            306,
            "跨镜覆盖剪接",
            "以新片段替换相同时间窗，保留窗外的源帧和位置",
            {"clips": CL, "patch": PATCH},
            replace,
            "覆盖两侧各一部分，片尾仍为 120 帧",
            "拒绝覆盖超出片尾",
        ),
        Task(
            307,
            "按源帧迁移审片批注",
            "追踪改剪后每个源帧的全部去向，列出删帧和复用",
            {
                **VERSIONS,
                "marks": (
                    "旧版帧号及批注",
                    [
                        {"frame": 20, "note": "核对箭头"},
                        {"frame": 100, "note": "重看关阀动作"},
                    ],
                ),
            },
            markers,
            "旧版 20 帧迁到 92 帧",
            "拒绝旧版无画面的位置",
        ),
        Task(
            308,
            "原片回批去重",
            "逐卷扩出双侧余量并归并相接源区间，保留来源镜号",
            {"clips": ("剪辑表，可重复取用同一卷", THREE), "handle": ("两端预留帧", 6)},
            pulls,
            "同一卷相接的两镜合成一个提取范围",
            "拒绝同卷总长矛盾",
        ),
        Task(
            309,
            "改剪复看片段",
            "比较两个同帧率版本的卷号和源帧，定位需要重看的区间",
            VERSIONS,
            diff,
            "仅改镜号或无损拆镜不触发重看",
            "拒绝新版片段重叠",
        ),
        Task(
            310,
            "画帧对齐采样表",
            "按绝对帧边界独立取整，导出非整数帧率的逐帧音频裁切表",
            {
                "numerator": ("帧率分子", 30000),
                "denominator": ("帧率分母", 1001),
                "rate": ("音频采样率 Hz", 48000),
                "start": ("首帧", 0),
                "count": ("画帧数", 30),
            },
            audio_grid,
            "30 帧准确覆盖 48048 个样点帧",
            "拒绝零分母和不支持的采样率",
        ),
    ]
