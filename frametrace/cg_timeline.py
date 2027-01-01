"""Source-locked review of edited clips. All frame numbers are one-based."""

from __future__ import annotations

import itertools
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from . import receipts
from .cg_gate import check
from .fusion import sha


def fingerprint(obj):
    return receipts.sha(receipts.encode(obj))


def cuts(rows, count):
    """A per-shot signed rational rate maps presentation frames to editorial source IDs."""
    check(type(rows) is list and 0 < len(rows) <= count, "镜头表为空或超过片长")
    shots = []
    for row in rows:
        check(
            type(row) is dict
            and set(row)
            <= {
                "start",
                "title",
                "note",
                "source",
                "rate",
                "clip",
                "layer",
                "camera",
                "source_limit",
            },
            "缺少镜头信息或未知字段",
        )
        number = row["start"]
        check(
            type(number) is int
            and 1 <= number <= count
            and (number > shots[-1]["start"] if shots else number == 1),
            "首镜须从第 1 帧开始，切点须严格递增",
        )
        for key in ("title", "note", "clip", "camera", "layer"):
            text = row.get(key, "")
            check(
                type(text) is str
                and len(text) <= 240
                and (key != "title" or text.strip()),
                "镜头说明缺失或超长",
            )
        rate = row.get("rate", "1")
        check(
            type(rate) is str
            and re.fullmatch(r"-?[0-9]{1,7}(?:/[1-9][0-9]{0,6})?", rate),
            "速率应为有理数",
        )
        step = Fraction(rate)
        check(abs(step) <= 1000, "速率过大")
        origin = row.get("source", number)
        maximum = row.get("source_limit", 2**31 - 1)
        check(
            type(origin) is int
            and type(maximum) is int
            and 1 <= origin <= maximum < 2**31,
            "源帧范围无效",
        )
        shots.append(
            {**row, "rate": str(step), "source": origin, "source_limit": maximum}
        )
    mapped = []
    for idx, row in enumerate(shots):
        end = shots[idx + 1]["start"] - 1 if idx + 1 < len(shots) else count
        row["end"] = end
        step = Fraction(row["rate"])
        for offset in range(end + 1 - row["start"]):
            source = row["source"] + int(offset * step)
            check(1 <= source <= row["source_limit"], "变速或倒放越界")
            mapped.append(source)
    return shots, mapped


def inspect_timing(probe):
    (stream,) = probe["streams"]
    frames = probe["frames"]
    check(
        frames and len(frames) <= 5000000 and stream.get("start_pts", 0) == 0,
        "空片、过长或起点不为零，先还原剪辑时间基",
    )
    scale = Fraction(stream["time_base"])
    check(scale > 0 and max(scale.numerator, scale.denominator) < 2**31, "无效帧时基")
    pts = [row.get("pts") for row in frames]
    check(
        pts[0] == 0
        and all(type(p) is int and 0 <= p < 2**53 for p in pts)
        and all(a < b for a, b in itertools.pairwise(pts)),
        "缺失时间戳、重复帧时刻或时序异常",
    )
    check(int(stream.get("nb_frames", len(pts))) == len(pts), "解码帧数与片流不符")
    last = stream.get("duration_ts")
    if last is None:
        check(type(frames[-1].get("duration")) is int, "尾帧无确定时长")
        last = pts[-1] + frames[-1]["duration"]
    check(type(last) is int and pts[-1] < last < 2**53, "尾帧时间异常")
    edges = [*pts, last]
    intervals = [b - a for a, b in itertools.pairwise(edges)]
    uncertain = []
    for i, (frame, ticks) in enumerate(zip(frames, intervals, strict=True), 1):
        duration = frame.get("duration")
        if (
            duration is not None
            and (
                type(duration) is not int or duration <= 0 or abs(ticks - duration) > 1
            )
        ) or scale * ticks < Fraction(1, 1000):
            uncertain.append(i)
    return {
        "unit": [scale.numerator, scale.denominator],
        "edges": edges,
        "variable": max(intervals) - min(intervals) > 1,
        "uncertain": uncertain,
    }


def build(movie, rows, project, revision):
    check(movie.is_file() and not movie.is_symlink(), "需要原视频文件")
    check(
        all(
            type(s) is str and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", s)
            for s in (project, revision)
        ),
        "工程与修订代号无效",
    )
    movie_digest = sha(movie)
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-threads",
            "1",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=time_base,start_pts,duration_ts,nb_frames:frame=pts,duration",
            "-of",
            "json",
            str(movie.resolve()),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=3600,
    )
    check(
        not result.stderr.strip() and sha(movie) == movie_digest, "解码异常或视频已改变"
    )
    timing = inspect_timing(json.loads(result.stdout))
    shots, mapping = cuts(rows, len(timing["edges"]) - 1)
    payload = {
        "schema": "ft-timeline/1",
        "project": project,
        "revision": revision,
        "media": movie_digest,
        "bytes": movie.stat().st_size,
        "shots": shots,
        "sources": mapping,
        **timing,
    }
    return {**payload, "timeline": fingerprint(payload)}


def render_ranges(timeline, step):
    check(type(step) is int and 1 <= step <= 24, "分段步长须为 1 至 24")
    for s in timeline["shots"]:
        for first in range(s["start"], s["end"] + 1, step):
            yield [first, min(s["end"], first + step - 1)]


def validate_pixels(timeline, frames, *, require_view=True):
    """Never weaken the original queue's strict no-repeat policy."""
    n = len(timeline["sources"])
    check(len(frames) == n, "缺失原帧")
    seen = {}
    holds = []
    for s in timeline["shots"]:
        if require_view:
            check(s.get("camera") and s.get("layer"), "需要摄影机与视图层")
        for num in range(s["start"], s["end"] + 1):
            row = frames[num - 1]
            source = timeline["sources"][num - 1]
            pixel = row["pixel"]
            check(
                type(row["frame"]) is int
                and row["frame"] == num
                and type(row["source"]) is int
                and row["source"] == source
                and re.fullmatch("[0-9a-f]{64}", pixel),
                "原帧位置或摘要错误",
            )
            if require_view:
                check(
                    (row.get("camera"), row.get("layer")) == (s["camera"], s["layer"])
                    and row.get("timeline") == timeline["timeline"],
                    "相机、视图层或任务不一致",
                )
            if pixel in seen:
                prev = seen[pixel]
                check(
                    prev == num - 1
                    and num > s["start"]
                    and timeline["sources"][prev - 1] == source,
                    "非计划内重复画面",
                )
                holds.append(num)
            elif num > s["start"] and timeline["sources"][num - 2] == source:
                raise ValueError("定格或变速复用的原帧已改变")
            seen[pixel] = num
    return holds


def consolidate(timeline, packets):
    """An opinion only becomes attributable after verification with the trusted roster."""
    check(type(packets) is list and packets, "没有意见")
    notes = {}
    at = {}
    for packet in packets:
        check(
            packet.get("schema") == "ft-opinions/1"
            and packet.get("timeline") == timeline["timeline"]
            and packet.get("media") == timeline["media"]
            and packet.get("signed_off") is False,
            "旧版、跨片或声称签收的意见",
        )
        who = packet["reviewer"]
        check(
            type(who) is str
            and re.fullmatch(r"[\w.-]{1,48}", who)
            and type(packet["notes"]) is list
            and packet["notes"],
            "复核人或意见为空",
        )
        for note in packet["notes"]:
            i = note["frame"]
            check(
                type(i) is int
                and 1 <= i <= len(timeline["sources"])
                and i not in timeline["uncertain"]
                and type(note["pts"]) is int
                and note["pts"] == timeline["edges"][i - 1]
                and type(note["source"]) is int
                and note["source"] == timeline["sources"][i - 1],
                "帧号、时间或源帧未绑定",
            )
            check(
                type(note["text"]) is str
                and 1 <= len(note["text"].strip()) <= 240
                and note["opinion"] in ("keep", "repair", "inspect"),
                "无效意见",
            )
            item = {
                k: note[k] for k in ("frame", "pts", "source", "text", "opinion")
            } | {"reviewer": who}
            notes[fingerprint(item)] = item
            at.setdefault(i, set()).add(item["opinion"])
    return {
        "timeline": timeline["timeline"],
        "media": timeline["media"],
        "notes": sorted(
            notes.values(),
            key=lambda x: (x["frame"], x["reviewer"], x["opinion"], x["text"]),
        ),
        "conflicts": sorted(k for k, v in at.items() if len(v) > 1),
        "signed_off": False,
    }


def request(timeline, packet):
    consolidate(timeline, [packet])
    return {
        "format": "ft-approval/1",
        "project": timeline["project"],
        "revision": timeline["revision"],
        "kind": "timeline-opinions",
        "detail": packet,
    }


def verify_packet(timeline, packet, signature, root):
    ctx = SimpleNamespace(
        pid=timeline["project"], store=SimpleNamespace(root=Path(root))
    )
    identity = receipts.validate(
        receipts.registry(ctx), request(timeline, packet), signature, "reviewer"
    )
    check(identity == packet["reviewer"], "签发人与复核人不一致")
    return identity
