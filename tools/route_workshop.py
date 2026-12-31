"""Pick reviewed local cuts by teaching intent. No generation or network access."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

from tools.assemble_routed_film import (
    FPS,
    MAX_FRAMES,
    READ,
    manifest,
    regular,
    require,
    unique,
)

# First choice is the most direct way to demonstrate the specified claim.
# A site claim may never fall back to a plausible-looking simulation.
ROUTES = {
    "site": ("field",),
    "geometry": ("cad",),
    "process": ("process_animation", "engineering_diagram"),
    "mechanism": ("section", "engineering_diagram"),
    "metric": ("measurement_plot", "data_motion"),
    "lesson": ("worked_example", "data_motion"),
    "story": ("pen_strokes", "storyboard"),
}


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def schedule(shot, offset):
    key = shot["id"]
    timing = shot.get("timing")
    require(isinstance(timing, dict), f"{key} 缺少时间配置")
    mode = timing.get("mode")
    if mode == "locked":
        require(
            type(timing.get("in")) is int and timing["in"] == offset,
            f"{key} 锁定起点与前镜不连续",
        )
        end = timing.get("out")
        require(type(end) is int and end > offset, f"{key} 锁定结束帧无效")
        frames = end - offset
    elif mode == "voice":
        ms = timing.get("ms")
        require(type(ms) is int and ms > 0, f"{key} 需要确认后的音频时长")
        frames = (ms * FPS + 999) // 1000
    else:
        frames = timing.get("frames")
        require(
            mode == "event" and type(frames) is int and frames > 0,
            f"{key} 事件时长无效",
        )

    cues = shot.get("cues", [])
    require(
        isinstance(cues, list)
        and (cues or (mode != "event" and shot.get("intent") != "story")),
        f"{key} 需要关键词或动作锚点",
    )
    last = -1
    for cue in cues:
        require(
            isinstance(cue, dict)
            and nonblank(cue.get("label"))
            and type(cue.get("frame")) is int
            and last < cue["frame"] < frames,
            f"{key} 锚点必须在本镜内递增",
        )
        last = cue["frame"]
    return frames


def local_rights(rights):
    return (
        isinstance(rights, dict)
        and rights.get("status") == "granted"
        and rights.get("use") == "local_review"
        and nonblank(rights.get("reference"))
    )


def choose(shot, frames):
    key = shot["id"]
    intent = shot.get("intent")
    require(isinstance(intent, str) and intent in ROUTES, f"{key} 未知讲解目的")
    options = shot.get("candidates")
    require(
        isinstance(options, list) and 0 < len(options) <= 64, f"{key} 需要 1–64 个候选"
    )
    order = ROUTES[intent]
    audio = shot.get("audio")
    require(
        audio in ("source", "silent")
        and not (shot["timing"]["mode"] == "voice" and audio != "source"),
        f"{key} 音轨选择与时长策略不符",
    )
    eligible = []
    for item in options:
        require(isinstance(item, dict), f"{key} 候选格式无效")
        if (
            item.get("kind") in order
            and item.get("reviewed") is True
            and local_rights(item.get("rights"))
            and item.get("evidence") == shot["evidence"]
            and item.get("audio") == audio
            and type(item.get("frames")) is int
            and item["frames"] == frames
        ):
            eligible.append(item)
    require(eligible, f"{key} 没有符合依据、许可、审阅、类型与时长的片段")
    best = min(order.index(c["kind"]) for c in eligible)
    selected = [c for c in eligible if c["kind"] == order[best]]
    require(len(selected) == 1, f"{key} 同级片段待裁决，请只保留一份已选结果")
    return selected[0]


def route(data):
    require(
        isinstance(data, dict)
        and data.get("schema") == "frametrace.route.v1"
        and data.get("fps") == FPS,
        "需要 frametrace.route.v1 与 24 fps",
    )
    rows = data.get("shots")
    require(isinstance(rows, list) and 1 <= len(rows) <= 128, "逐镜计划需含 1–128 镜")
    ids = set()
    offset = 0
    cuts = []
    for row in rows:
        require(isinstance(row, dict) and nonblank(row.get("id")), "缺少镜头编号")
        key = row["id"]
        require(
            re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key) and key not in ids,
            "镜头编号无效或重复",
        )
        ids.add(key)
        for field in ("claim", "evidence", "scope"):
            require(nonblank(row.get(field)), f"{key} 缺少 {field}")
        frames = schedule(row, offset)
        require(offset + frames <= MAX_FRAMES, "总时长不能超过 30 分钟")
        clip = choose(row, frames)
        cuts.append(
            {
                **{
                    k: row[k]
                    for k in (
                        "id",
                        "intent",
                        "claim",
                        "evidence",
                        "scope",
                        "timing",
                        "audio",
                    )
                },
                **{k: clip.get(k) for k in ("media", "sha256", "kind", "rights")},
                "frames": frames,
                "start": offset,
                "cues": row.get("cues", []),
            }
        )
        offset += frames
    return {"schema": "frametrace.cuts.v1", "fps": FPS, "shots": cuts}


def compile_plan(source: Path, output: Path):
    require(
        source.suffix == output.suffix == ".json"
        and source.parent.resolve() == output.parent.resolve(),
        "请在计划同目录新建 JSON 清单",
    )
    with os.fdopen(os.open(source, READ), "rb") as f:
        require(regular(f.fileno()) <= 1048576, "计划超过 1 MiB")
        result = route(json.loads(f.read(1048577), object_pairs_hook=unique))
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        temp = Path(work) / "cuts.json"
        temp.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        manifest(temp)
        os.link(temp, output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        result = compile_plan(args.plan, args.output)
    except (ValueError, OSError, RecursionError) as exc:
        parser.exit(2, f"编排失败 · {exc}\n")
    for cut in result["shots"]:
        print(f"{cut['id']}  {cut['start']} + {cut['frames']}f  {cut['kind']}")


if __name__ == "__main__":
    main()
