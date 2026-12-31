"""Offline interchange using half-open source and sequence frame numbers."""

import xml.etree.ElementTree as ET
from fractions import Fraction

from ..production_lab.post_base import (
    binary_json,
    code,
    csv_bytes,
    packet,
    require,
    schema,
    seq,
    whole,
    word,
)
from ..production_lab.post_cut import CL, CLIPS, FPS, end, track
from ..production_plus.studio_edit import checked
from .base import Result, Task


def sequence(d):
    clips = track(d["clips"])
    checked(clips)
    fps = whole(d["fps"], 1, 120)
    require(fps in (24, 25, 30, 50, 60), "交换仅支持 24、25、30、50、60 fps")
    return clips, fps


def interchange(clips, fps, root, name):
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return Result(
        f"时间线 {end(clips[-1])} 帧 · {len(clips)} 镜",
        {"duration_frames": end(clips[-1]), "clip_count": len(clips), "fps": fps},
        ["按 1920 × 1080 无声画面导出，卷号对应 MOV 文件名，需在目标软件重连原片。"],
        {name: raw},
    )


def fcpx(d):
    clips, fps = sequence(d)
    root = ET.Element("fcpxml", version="1.10")
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        id="r1",
        frameDuration=f"1/{fps}s",
        width="1920",
        height="1080",
    )
    project = ET.SubElement(
        ET.SubElement(ET.SubElement(root, "library"), "event", name="Assembly"),
        "project",
        name=word(d["title"], 64),
    )
    story = ET.SubElement(
        ET.SubElement(
            project,
            "sequence",
            format="r1",
            duration=f"{end(clips[-1])}/{fps}s",
            tcStart="0s",
            tcFormat="NDF",
        ),
        "spine",
    )
    refs = {}
    cursor = 0
    for c in clips:
        reel = c["reel"]
        if reel not in refs:
            refs[reel] = f"r{len(refs) + 2}"
            asset = ET.SubElement(
                resources,
                "asset",
                id=refs[reel],
                name=reel,
                start="0s",
                duration=f"{c['length']}/{fps}s",
                hasVideo="1",
                format="r1",
            )
            ET.SubElement(
                asset,
                "media-rep",
                kind="original-media",
                src=f"file:///Media/{reel}.mov",
            )
        if cursor < c["start"]:
            ET.SubElement(
                story,
                "gap",
                offset=f"{cursor}/{fps}s",
                duration=f"{c['start'] - cursor}/{fps}s",
            )
        ET.SubElement(
            story,
            "asset-clip",
            ref=refs[reel],
            name=c["id"],
            offset=f"{c['start']}/{fps}s",
            start=f"{c['source']}/{fps}s",
            duration=f"{c['duration']}/{fps}s",
        )
        cursor = end(c)
    return interchange(clips, fps, root, "assembly.fcpxml")


def mlt(d):
    clips, fps = sequence(d)
    root = ET.Element("mlt", producer="sequence")
    ET.SubElement(
        root,
        "profile",
        width="1920",
        height="1080",
        progressive="1",
        frame_rate_num=str(fps),
        frame_rate_den="1",
        sample_aspect_num="1",
        sample_aspect_den="1",
        display_aspect_num="16",
        display_aspect_den="9",
        colorspace="709",
    )
    for i, c in enumerate(clips):
        producer = ET.SubElement(root, "producer", id=f"cam{i}")
        for k, v in (
            ("mlt_service", "avformat"),
            ("resource", c["reel"] + ".mov"),
            ("audio_index", "-1"),
        ):
            ET.SubElement(producer, "property", name=k).text = v
    playlist = ET.SubElement(root, "playlist", id="sequence")
    cursor = 0
    for i, c in enumerate(clips):
        if c["start"] > cursor:
            ET.SubElement(playlist, "blank", length=str(c["start"] - cursor))
        ET.SubElement(
            playlist,
            "entry",
            {
                "producer": f"cam{i}",
                "in": str(c["source"]),
                "out": str(c["source"] + c["duration"] - 1),
            },
        )
        cursor = end(c)
    return interchange(clips, fps, root, "assembly.mlt")


def lanes(d):
    groups = schema(d["lanes"], "lane locked clips", 1, 16)
    ids = set()
    count = 0
    for g in groups:
        lane = code(g["lane"])
        require(
            lane not in ids and type(g["locked"]) is bool, "轨道重复或锁值不是布尔型"
        )
        ids.add(lane)
        count += len(seq(g["clips"]))
        require(count <= 1500, "轨道片段数量超限")
    checked(*(g["clips"] for g in groups))
    return groups


def ripple(d):
    start = whole(d["start"])
    stop = whole(d["stop"], start + 1)
    out = []
    removed = 0
    for g in lanes(d):
        if g["locked"]:
            out.append(g)
            continue
        clips = []
        ids = {c["id"] for c in g["clips"]}
        for c in g["clips"]:
            left, right = c["start"], end(c)
            removed += max(0, min(right, stop) - max(left, start))
            if left < start:
                clips.append(c | {"duration": min(start, right) - left})
            if right > stop:
                name = c["id"] if left >= start else c["id"] + "-R"
                if name != c["id"]:
                    require(name not in ids, "右段编号已占用")
                    ids.add(code(name))
                clips.append(
                    c
                    | {
                        "id": name,
                        "start": max(left, stop) - (stop - start),
                        "duration": right - max(left, stop),
                        "source": c["source"] + max(0, stop - left),
                    }
                )
        if clips:
            track(clips)
        out.append(g | {"clips": clips})
    require(removed, "没有可删除的未锁定画帧")
    return packet(
        f"收紧 {stop - start} 帧，锁定轨道保持原位",
        "ripple",
        {"lanes": out, "removed": removed},
    )


def lift(d):
    moves = schema(d["moves"], "lane id delta")
    offsets = {}
    for m in moves:
        key = code(m["lane"]), code(m["id"])
        require(key not in offsets, "重复移动同一片段")
        offsets[key] = whole(m["delta"], -1000000, 1000000)
    out = []
    for g in lanes(d):
        new = []
        for c in g["clips"]:
            delta = offsets.pop((g["lane"], c["id"]), 0)
            require(not (delta and g["locked"]), "选中片段所在轨道已锁定")
            new.append(c | {"start": c["start"] + delta})
        # Workshop inputs are already canonical JSON. Keep its sorted object
        # layout while validating the updated cuts against the shared schema.
        new.sort(key=lambda c: c["start"])
        track(new)
        out.append(g | {"clips": new})
    require(not offsets, "找不到要移动的片段")
    return packet(
        f"已同步移动 {len(moves)} 段，逐轨检查无覆盖", "relocate", {"lanes": out}
    )


def freeze(d):
    clips = track(d["clips"])
    checked(clips)
    f = whole(d["frame"])
    hold = whole(d["extra"], 1, 20000)
    segments = []
    delta = 0
    for c in clips:
        if not c["start"] <= f < end(c):
            segments.append(
                [c["reel"], c["start"] + delta, c["duration"], c["source"], 1]
            )
            continue
        lead = f - c["start"]
        if lead:
            segments.append([c["reel"], c["start"], lead, c["source"], 1])
        segments.append([c["reel"], f, hold, c["source"] + lead, 0])
        segments.append(
            [c["reel"], f + hold, c["duration"] - lead, c["source"] + lead, 1]
        )
        delta = hold
    require(delta, "定格点未落在镜头内")
    return Result(
        f"插入 {hold} 帧定格，原片从定格帧续播",
        {"segments": segments, "frames": end(clips[-1]) + hold},
        files={
            "hold.csv": csv_bytes(
                ["reel", "start", "duration", "source", "step"], segments
            )
        },
    )


def cut_on_motion(d):
    points = schema(d["keys"], "time frame", 2, 200)
    previous, last = -1, 0
    direction = []
    mapped = []
    for p in points:
        t = whole(p["time"], 0, 12000)
        source = whole(p["frame"])
        if previous == -1:
            require(t == 0, "从零帧开始")
        else:
            require(t > previous, "输出时间必须递增")
            direction.append((source > last) - (source < last))
            for m in range(t - previous):
                x = Fraction(last) + Fraction((source - last) * m, t - previous)
                mapped.append(
                    [m + previous, x.numerator // x.denominator, float(x % 1)]
                )
        previous, last = t, source
    mapped.append([previous, last, 0.0])
    return Result(
        f"输出 {len(mapped)} 帧双向采样表",
        {"directions": direction, "samples": mapped},
        files={"reverse.csv": csv_bytes(["output", "source", "blend_to_next"], mapped)},
    )


def clap(d):
    offsets = {}
    for cam in schema(d["cameras"], "reel length clap", 2, 24):
        reel = code(cam["reel"], 8)
        require(reel not in offsets, "同一机位重复")
        length = whole(cam["length"], 1)
        offsets[reel] = whole(cam["clap"], 0, length - 1), length
    before = min(a for a, _ in offsets.values())
    after = min(n - a for a, n in offsets.values())
    rows = [
        {"reel": reel, "source": a - before, "duration": before + after}
        for reel, (a, _) in offsets.items()
    ]
    return packet(
        f"各机位公共区间 {before + after} 帧，板声位于第 {before} 帧（零起）",
        "sync",
        {"markers": rows, "clap": before},
    )


def transition(d):
    fps = whole(d["fps"], 1, 120)
    lengths = [whole(v, 2, 100000) for v in seq(d["frames"], 2, 32)]
    changes = schema(d["changes"], "kind frames", len(lengths) - 1, len(lengths) - 1)
    total = lengths[0]
    src = "0:v"
    last = 0
    steps = []
    graph = []
    for i, c in enumerate(changes, 1):
        n = whole(c["frames"], 1)
        k = code(c["kind"])
        require(
            k in ("fade", "wipeleft", "slideright", "circleopen", "dissolve"),
            "转场模式不可用",
        )
        require(n + last <= lengths[i - 1] and n < lengths[i], "相邻转场重叠或耗尽素材")
        start = total - n
        steps.append(start)
        last = n
        graph.append(
            f"[{src}][{i}:v]xfade=transition={k}:duration={n / fps:.9f}:offset={start / fps:.9f}[v{i}]"
        )
        src = f"v{i}"
        total += lengths[i] - n
    return Result(
        f"串联 {len(changes)} 个 FFmpeg 视频转场，输出 {total} 帧",
        {"frames": total, "starts": steps, "output": src},
        ["须先将所有输入统一为相同帧率、时间基、起始时间和画面规格。"],
        {"xfade.txt": ";\n".join(graph).encode()},
    )


def markers(d):
    clips = track(d["clips"])
    rows = []
    for note in schema(d["notes"], "frame text"):
        frame = whole(note["frame"])
        hit = next((c for c in clips if c["start"] <= frame < end(c)), None)
        require(hit is not None, "批注落在空白帧")
        rows.append(
            [
                hit["id"],
                frame - hit["start"],
                hit["reel"],
                frame - hit["start"] + hit["source"],
                word(note["text"], 300),
            ]
        )
    return Result(
        f"定位 {len(rows)} 条源片复查批注",
        {"rows": rows},
        files={"pull.csv": csv_bytes(["id", "local", "reel", "source", "note"], rows)},
    )


def handles(d):
    clips = track(d["clips"])
    checked(clips)
    width = whole(d["pad"], 0, 5000)
    packages = []
    for c in clips:
        start = max(0, c["source"] - width)
        stop = min(c["length"], c["source"] + c["duration"] + width)
        packages.append(
            {
                "id": c["id"],
                "reel": c["reel"],
                "source": start,
                "stop": stop,
                "head": c["source"] - start,
                "tail": stop - c["source"] - c["duration"],
            }
        )
    shortages = [p["id"] for p in packages if min(p["head"], p["tail"]) < width]
    return Result(
        f"生成 {len(packages)} 段特效送片单，{len(shortages)} 段余量受限",
        {"cuts": packages, "short": shortages},
        files={
            "pulls.csv": csv_bytes(packages[0].keys(), [r.values() for r in packages]),
            "pulls.json": binary_json(packages),
        },
    )


def features():
    lanes_field = (
        "分轨片段与独立锁",
        [
            {"lane": "V1", "locked": False, "clips": CLIPS},
            {"lane": "V2", "locked": True, "clips": CLIPS},
        ],
    )
    return [
        Task(
            451,
            "主故事线 FCPXML",
            "以整数帧分数保留离线卷号及空白",
            {"clips": CL, "fps": FPS, "title": ("工程名", "矿区交底")},
            fcpx,
            "120 帧主线与两处源入点",
            "拒绝非制式帧率",
        ),
        Task(
            452,
            "MLT 顺剪工程",
            "将不含尾帧的剪辑记录转换为包含尾帧的播放清单",
            {"clips": CL, "fps": FPS},
            mlt,
            "首段从 12 到 59 帧",
            "拒绝同轨叠压",
        ),
        Task(
            453,
            "多轨锁定波纹删除",
            "保留锁定轨，收紧选区两侧并处理跨切段",
            {"lanes": lanes_field, "start": ("起帧", 12), "stop": ("止帧，不含", 24)},
            ripple,
            "V1 后镜提前 12 帧，V2 不动",
            "全部锁定拒绝",
        ),
        Task(
            454,
            "跨轨批量挪镜",
            "整体校验多个移动目标与轨道锁，不允许覆盖",
            {
                "lanes": lanes_field,
                "moves": ("移动列表", [{"lane": "V1", "id": "Valve", "delta": 16}]),
            },
            lift,
            "Valve 在 V1 从第 64 帧开始",
            "移动锁定轨拒绝",
        ),
        Task(
            455,
            "单点定格续播",
            "输出源步长为零的停帧区间与后续播放映射",
            {"clips": CL, "frame": ("选帧", 35), "extra": ("停留帧数", 12)},
            freeze,
            "停留使用 P1 的第 47 帧",
            "空隙帧拒绝",
        ),
        Task(
            456,
            "往返变速混帧表",
            "逐段插值倒放和静止关键帧，标明相邻帧混合比例",
            {
                "keys": (
                    "输出时间和源帧",
                    [
                        {"time": 0, "frame": 100},
                        {"time": 4, "frame": 94},
                        {"time": 6, "frame": 94},
                    ],
                )
            },
            cut_on_motion,
            "第 1 帧取 98 与 99 等权",
            "同一输出时间拒绝",
        ),
        Task(
            457,
            "多机拍板对齐",
            "按共同拍板标记求可同时剪辑的最长重叠区间",
            {
                "cameras": (
                    "卷号与拍板帧",
                    [
                        {"reel": "A", "length": 120, "clap": 20},
                        {"reel": "B", "length": 150, "clap": 45},
                    ],
                )
            },
            clap,
            "B 机从第 25 帧起，公共 120 帧",
            "拍板超出源片拒绝",
        ),
        Task(
            458,
            "多镜转场脚本",
            "按已有交叠计算 FFmpeg xfade 的累计起点",
            {
                "frames": ("各段帧数", [48, 72, 48]),
                "fps": FPS,
                "changes": (
                    "过渡模式和时长",
                    [
                        {"kind": "wipeleft", "frames": 12},
                        {"kind": "circleopen", "frames": 6},
                    ],
                ),
            },
            transition,
            "转场从 36、102 帧开始",
            "重叠转场拒绝",
        ),
        Task(
            459,
            "批注回查原片帧",
            "从成片帧定位片段内位置和摄影机卷号源帧",
            {
                "clips": CL,
                "notes": ("批注及成片帧", [{"frame": 48, "text": "核对阀位"}]),
            },
            markers,
            "切点映射 V1 的第 24 帧",
            "空白批注拒绝",
        ),
        Task(
            460,
            "特效送片余量",
            "按源片裁剪左右余量并单列缺口",
            {"clips": CL, "pad": ("两侧预留帧数", 18)},
            handles,
            "仅 Pump 片头余量不足",
            "负余量拒绝",
        ),
    ]
