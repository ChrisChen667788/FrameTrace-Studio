"""Integer, half-open video edits. No alteration of the source clips."""

from .core import Result
from .post_base import (
    binary_json,
    card,
    code,
    csv_bytes,
    packet,
    real,
    require,
    schema,
    whole,
    word,
)

CLIP_FIELDS = "id reel start source duration length"
CLIPS = [
    {
        "id": "Pump",
        "reel": "P1",
        "start": 0,
        "source": 12,
        "duration": 48,
        "length": 120,
    },
    {
        "id": "Valve",
        "reel": "V1",
        "start": 48,
        "source": 24,
        "duration": 72,
        "length": 144,
    },
]
CL = ("单轨片段，start 为时间线入帧，source 为源入帧，length 为源总帧", CLIPS)
FPS = ("整数帧率", 24)


def track(items):
    result = []
    ids = set()
    end = 0
    for c in schema(items, CLIP_FIELDS):
        name = code(c["id"])
        require(name not in ids, "片段编号重复")
        ids.add(name)
        code(c["reel"], 8)
        start = whole(c["start"])
        require(start >= end, "输入须按时间排序且片段不可重叠")
        duration = whole(c["duration"], 1)
        require(
            whole(c["source"]) + duration <= whole(c["length"], 1), "源素材余量不足"
        )
        end = start + duration
        # Saving the project sorts input keys. Always reconstruct the original
        # clip field order so reopening it reproduces the same attachment bytes.
        result.append({key: c[key] for key in CLIP_FIELDS.split()})
    return result


def end(c):
    return c["start"] + c["duration"]


def edl(d):
    clips = track(d["clips"])
    fps = whole(d["fps"], 1, 60)
    require(fps in (24, 25, 30, 50, 60), "仅支持 24、25、30、50、60 整数帧率")

    def time(frame):
        require(frame < 86400 * fps, "EDL 时间码达到或超过 24 小时")
        sec, ff = divmod(frame, fps)
        return f"{sec // 3600:02d}:{sec // 60 % 60:02d}:{sec % 60:02d}:{ff:02d}"

    lines = ["TITLE: " + word(d["title"], 64), "FCM: NON-DROP FRAME", ""]
    names = {}
    for i, c in enumerate(clips, 1):
        reel = c["reel"].upper()
        require(names.setdefault(reel, c["reel"]) == c["reel"], "大小写会导致卷号冲突")
        require(reel not in {"BL", "BLACK"}, "卷号与黑场冲突")
        times = [
            time(f)
            for f in [c["source"], c["source"] + c["duration"], c["start"], end(c)]
        ]
        lines.extend(
            [
                f"{i:03d}  {reel:<8} V     C        " + " ".join(times),
                "* FROM CLIP NAME: " + c["id"],
                "",
            ]
        )
    return Result(
        f"输出 {len(clips)} 条剪辑决定",
        {"fps": fps, "timeline_frames": end(clips[-1]), "events": len(clips)},
        [],
        {"cuts.edl": "\r\n".join(lines).encode()},
    )


def ripple(d):
    a = whole(d["start"])
    b = whole(d["end"], a + 1)
    out = []
    labels = set()
    for lane in schema(d["lanes"], "id locked clips", hi=16):
        name = code(lane["id"])
        require(
            name not in labels and type(lane["locked"]) is bool,
            "轨道号重复或锁定值不正确",
        )
        labels.add(name)
        clips = track(lane["clips"])
        for c in clips:
            require(end(c) <= a or c["start"] >= b, "所选区间存在片段，不能移除")
            if c["start"] >= b:
                require(not lane["locked"], "锁定轨道会失去同步")
                c["start"] -= b - a
        out.append({"id": lane["id"], "locked": lane["locked"], "clips": clips})
    require(
        any(any(c["start"] >= a for c in r["clips"]) for r in out),
        "区间后没有可移动片段",
    )
    return packet(
        f"移除所有轨道的 {b - a} 帧公共空白", "ripple", {"lanes": out, "removed": b - a}
    )


def pair(d):
    a, b = track(schema(d["clips"], CLIP_FIELDS, 2, 2))
    require(end(a) == b["start"], "两镜须相邻")
    return a, b


def roll(d):
    a, b = pair(d)
    delta = whole(d["delta"], 1 - a["duration"], b["duration"] - 1)
    require(delta, "切点未变化")
    a["duration"] += delta
    b["duration"] -= delta
    b["start"] += delta
    b["source"] += delta
    return packet(
        f"切点移至第 {end(a)} 帧，片尾保持不变", "rolling", {"clips": track([a, b])}
    )


def slip(d):
    clips = track(d["clips"])
    name = code(d["id"])
    c = next((item for item in clips if item["id"] == name), None)
    require(c is not None, "所选片段不存在")
    offset = whole(d["delta"], -c["source"], c["length"] - c["source"] - c["duration"])
    require(offset, "未移动素材内容")
    c["source"] += offset
    return packet(
        "仅滑移片段的源素材窗口",
        "slip",
        {"clips": clips, "source_end": c["source"] + c["duration"]},
    )


def blade(d):
    result = []
    at = whole(d["at"], 1)
    right = code(d["right_id"])
    for c in track(d["clips"]):
        if c["start"] < at < end(c):
            kept = at - c["start"]
            result.extend(
                [
                    dict(c, duration=kept),
                    dict(
                        c,
                        id=right,
                        start=at,
                        source=c["source"] + kept,
                        duration=c["duration"] - kept,
                    ),
                ]
            )
        else:
            result.append(c)
    require(len(result) > len(d["clips"]), "切割点须在片段内部")
    return packet("拆分后的源帧首尾相接", "blade", {"clips": track(result)})


def remap(d):
    # Each speed interval consumes an exact rational number of source frames.
    from fractions import Fraction

    start = whole(d["source"])
    length = whole(d["length"], 1)
    require(start < length, "源入点越界")
    pos = Fraction(start)
    pairs = []
    for r in schema(d["segments"], "duration numerator denominator", hi=128):
        n = whole(r["duration"], 1, 20000)
        rate = Fraction(whole(r["numerator"], -60, 60), whole(r["denominator"], 1, 60))
        require(len(pairs) + n <= 20000, "变速段合计不能超过 20000 帧")
        for _ in range(n):
            require(0 <= pos < length, "变速映射越过源素材")
            pairs.append((len(pairs), int(pos)))
            pos += rate
    return Result(
        "已生成逐帧映射",
        {
            "frames": len(pairs),
            "first": pairs[0][1],
            "last": pairs[-1][1],
            "sample": [list(row) for row in pairs[:12]],
        },
        [],
        {"retime.csv": csv_bytes(["timeline", "source"], pairs)},
    )


def multicam(d):
    cameras = {}
    for r in schema(d["cameras"], "reel sync length", 1, 16):
        cam = code(r["reel"], 8)
        require(cam not in cameras, "机位卷号重复")
        cameras[cam] = (whole(r["sync"]), whole(r["length"], 1))
    cues = schema(d["switches"], "at reel")
    out = []
    require(cues[0]["at"] == 0, "首个机位从零帧开始")
    for i, c in enumerate(cues):
        at = whole(c["at"])
        stop = whole(cues[i + 1]["at"] if i + 1 < len(cues) else d["end"], at + 1)
        name = code(c["reel"], 8)
        require(name in cameras, "未登记的机位")
        sync, n = cameras[name]
        out.append(
            {
                "id": f"C{i + 1:03d}",
                "reel": name,
                "start": at,
                "source": sync + at,
                "duration": stop - at,
                "length": n,
            }
        )
    return packet(f"按同步点切换 {len(cues)} 段", "multicam", {"clips": track(out)})


def split_sound(d):
    a, b = pair(d)
    off = whole(d["offset"], 1 - a["duration"], b["duration"] - 1)
    require(off, "声音切点未偏移")
    x = dict(a, duration=a["duration"] + off)
    y = dict(
        b,
        duration=b["duration"] - off,
        start=b["start"] + off,
        source=b["source"] + off,
    )
    return packet(
        "下一镜声音先入" if off < 0 else "上一镜声音延续",
        "sound_cut",
        {"video": [a, b], "audio": track([x, y]), "cut": end(x)},
    )


def dissolve(d):
    a, b = pair(d)
    n = whole(d["duration"], 2, 600)
    lead = n // 2
    tail = n - lead
    require(lead <= a["duration"] and tail <= b["duration"], "过渡超过片段")
    require(
        a["source"] + a["duration"] + tail <= a["length"] and b["source"] >= lead,
        "两侧源素材余量不足",
    )
    start = end(a) - lead
    positions = [
        (
            start + j,
            a["source"] + a["duration"] - lead + j,
            b["source"] - lead + j,
            round(j / (n - 1), 8),
        )
        for j in range(n)
    ]
    return Result(
        "已核对叠化两侧的源帧",
        {
            "start": start,
            "end": start + n,
            "positions": [list(row) for row in positions[:4]],
        },
        [],
        {
            "dissolve.csv": csv_bytes(
                ["record", "left", "right", "right_alpha"], positions
            )
        },
    )


def otio(d):
    clips = track(d["clips"])
    fps = real(d["fps"], 1, 120, "帧率")

    def time(i):
        return {"OTIO_SCHEMA": "RationalTime.1", "value": float(i), "rate": float(fps)}

    def span(a, n):
        return {
            "OTIO_SCHEMA": "TimeRange.1",
            "start_time": time(a),
            "duration": time(n),
        }

    def node(schema_name, name, **kwargs):
        return dict(OTIO_SCHEMA=schema_name, name=name, metadata={}, **kwargs)

    children = []
    cursor = 0
    for c in clips:
        gap = c["start"] - cursor
        if gap:
            children.append(
                node("Gap.1", "", source_range=span(0, gap), effects=[], markers=[])
            )
        ref = node(
            "MissingReference.1", c["reel"], available_range=span(0, c["length"])
        )
        children.append(
            node(
                "Clip.2",
                c["id"],
                source_range=span(c["source"], c["duration"]),
                media_references={"DEFAULT_MEDIA": ref},
                active_media_reference_key="DEFAULT_MEDIA",
                effects=[],
                markers=[],
            )
        )
        cursor = end(c)
    lane = node(
        "Track.1",
        "V1",
        children=children,
        source_range=None,
        effects=[],
        markers=[],
        kind="Video",
    )
    stack = node(
        "Stack.1", "tracks", children=[lane], source_range=None, effects=[], markers=[]
    )
    payload = node(
        "Timeline.1", word(d["title"]), global_start_time=time(0), tracks=stack
    )
    return Result(
        "输出脱机时间线，源媒体需单独重连",
        {"frames": cursor, "clips": len(clips), "gaps": len(children) - len(clips)},
        ["未包含媒体文件，不复制来源路径"],
        {"edit.otio": binary_json(payload)},
    )


def features():
    return [
        card(
            151,
            "输出 CMX 3600 决策表",
            "按源入出点和时间线生成直切 EDL",
            {"title": ("片名", "Process"), "fps": FPS, "clips": CL},
            edl,
            "24 fps 的 48 帧片段在记录端持续 2 秒",
            "跨天时间码、黑场卷号或重叠被拒绝",
        ),
        card(
            152,
            "联动收紧多轨空白",
            "删除各轨共同空白，保护锁定轨",
            {
                "start": ("空白首帧", 48),
                "end": ("空白尾界", 60),
                "lanes": (
                    "轨道，locked 为布尔值",
                    [
                        {
                            "id": "V1",
                            "locked": False,
                            "clips": [CLIPS[0], dict(CLIPS[1], start=60)],
                        },
                        {"id": "A1", "locked": True, "clips": [CLIPS[0]]},
                    ],
                ),
            },
            ripple,
            "后段前移 12 帧，前段不变",
            "锁定轨受影响时整单拒绝",
        ),
        card(
            153,
            "滚动修剪",
            "推移相邻镜头切点，保留片头片尾",
            {"clips": CL, "delta": ("切点偏移帧", 6)},
            roll,
            "两镜总时长不变，右镜源入点同步偏移",
            "余量不足或片段不相邻时拒绝",
        ),
        card(
            154,
            "内滑素材",
            "仅移动选中片段所用的源帧区间",
            {
                "clips": CL,
                "id": ("片段编号", "Valve"),
                "delta": ("源入点改变量（帧）", -12),
            },
            slip,
            "仅 Valve 源入点从 24 变为 12",
            "找不到片段或源越界时拒绝",
        ),
        card(
            155,
            "无损拆镜",
            "按播放头拆分源区间，保留源帧连续性",
            {"clips": CL, "at": ("切点帧", 12), "right_id": ("新片段编号", "Detail")},
            blade,
            "拆分后 3 段，源帧不丢不重",
            "重名或边界切割被拒绝",
        ),
        card(
            156,
            "分段变速映射",
            "有理数步进，支持变速、定格和倒放",
            {
                "source": ("起始源帧", 4),
                "length": ("源总帧", 100),
                "segments": (
                    "每段输出帧数和源帧步进分子分母",
                    [
                        {"duration": 12, "numerator": 1, "denominator": 2},
                        {"duration": 6, "numerator": 0, "denominator": 1},
                        {"duration": 10, "numerator": -1, "denominator": 1},
                    ],
                ),
            },
            remap,
            "逐帧 CSV 可重建重复帧与倒放段",
            "分母为零或越出源区间时拒绝",
        ),
        card(
            157,
            "多机位切换表",
            "根据各机位公共零点换算源入点",
            {
                "cameras": (
                    "sync 为时间线零帧对应的源帧",
                    [
                        {"reel": "A", "sync": 5, "length": 200},
                        {"reel": "B", "sync": 20, "length": 170},
                    ],
                ),
                "switches": (
                    "切换帧和目标机位",
                    [{"at": 0, "reel": "A"}, {"at": 36, "reel": "B"}],
                ),
                "end": ("结束帧（不含）", 96),
            },
            multicam,
            "B 机 36 帧处从其源第 56 帧开始",
            "机位不存在或余量不足时拒绝",
        ),
        card(
            158,
            "分离声画切点",
            "声音先入或延后切换，保留画面切点",
            {"clips": CL, "offset": ("声音偏移帧，负数先入", -6)},
            split_sound,
            "声音切在 42，画面切在 48",
            "无可用音频余量时拒绝",
        ),
        card(
            159,
            "叠化余量与逐帧权重",
            "居中生成双侧源帧和线性混合权重",
            {"clips": CL, "duration": ("叠化帧数", 12)},
            dissolve,
            "交接两端权重恰好为 0 和 1",
            "不允许以末帧冻结补足素材",
        ),
        card(
            160,
            "OTIO 离线剪辑交接",
            "保留空隙与源区间，不引用原媒体路径",
            {"title": ("片名", "工艺流程"), "fps": FPS, "clips": CL},
            otio,
            "OTIO 包含缺失媒体引用及完整时长",
            "时间线重叠时拒绝",
        ),
    ]
