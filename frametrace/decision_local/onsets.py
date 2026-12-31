"""Blind offline word marking and measured timing errors without rerunning ASR."""

import hashlib
import math
from pathlib import Path

from ..advisor.cli import _parse
from ..advisor.datafilm import code, fps, integer, nearest, rows, text
from ..advisor.datafilm import digest as fingerprint
from ..decision_next import check
from .files import emit, output
from .listen import RATE, pcm, write_wave


def _timeline(root):
    root = Path(root)
    path = root / "timeline.json"
    wav = root / "track.wav"
    check(
        not root.is_symlink()
        and all(f.is_file() and not f.is_symlink() for f in (path, wav)),
        "请选择独立的原版或候选目录",
    )
    with path.open("rb") as f:
        raw = f.read(8_000_001)
    data = _parse(raw, 8_000_000)
    check(
        integer(data["hz"]) == RATE and data["word_source"] == "whisper.cpp",
        "需要本机换句时间线",
    )
    audio = pcm(wav, seconds=300)
    rate = fps(data)
    last_frame = integer(data["frames"], 1) - 1
    check(
        last_frame + 1 == math.ceil(len(audio) // 2 * rate / RATE), "音频与总帧数不符"
    )
    cursor = 0
    lines = []
    indices = {}
    seen_lines = set()
    for n, cue in enumerate(rows(data["cues"], hi=24), 1):
        line = code(cue["line"])
        check(
            line not in seen_lines and integer(cue["start"]) == cursor, "句序或起点不符"
        )
        seen_lines.add(line)
        end = integer(cue["end"], cursor + 1, len(audio) // 2)
        segment = audio[cursor * 2 : end * 2]
        check(
            len(segment) <= 2 * RATE * 120
            and hashlib.sha256(segment).hexdigest() == cue["pcm_sha256"],
            "句内音频与清单不符",
        )
        info = {
            "line": line,
            "file": f"line-{n:03}.wav",
            "samples": end - cursor,
            "caption": text(cue["caption"], 300),
            "pcm_sha256": cue["pcm_sha256"],
        }
        lines.append((info, segment))
        counts = {}
        prior = -1
        for token in rows(cue["words"], hi=20000):
            word = text(token["word"]).casefold()
            counts[word] = counts.get(word, 0) + 1
            prior = integer(token["sample"], prior + 1, end - cursor - 1)
            indices[cursor + prior] = (word, counts[word], line, cursor, end)
        cursor = end
    check(cursor == len(audio) // 2, "音频尾段未登记")
    events = []
    timing = []
    seen = set()
    last = {"native": -1, "forced": -1, "effective": -1}
    for obs, action in zip(rows(data["observed"]), rows(data["actions"]), strict=True):
        event = code(obs["event"])
        word = text(obs["word"])
        native = integer(obs["native"])
        check(
            event not in seen
            and event == obs["id"] == action["id"]
            and action["word"] == word,
            "动作标识或关键词不符",
        )
        seen.add(event)
        check(native in indices, "词首不属于原识别的词序")
        key, occurrence, line, offset, end = indices[native]
        check(word.casefold() == key, "关键词与识别词不符")
        positions = {"native": native, "effective": obs.get("correction", native)}
        if "correction" in obs:
            text(obs["reviewer"])
        if "forced" in obs:
            positions["forced"] = obs["forced"]
        for channel, value in positions.items():
            integer(value, max(last[channel] + 1, offset), end - 1)
            last[channel] = value
        frame = integer(action["nearest"], 0, last_frame)
        check(
            frame == min(last_frame, nearest(positions["effective"] * rate / RATE)),
            "动作帧与词首不符",
        )
        events.append(
            {"line": line, "event": event, "word": word, "occurrence": occurrence}
        )
        timing.append((positions, offset, end, frame))
    check(
        all("forced" in t[0] for t in timing)
        or all("forced" not in t[0] for t in timing),
        "外部对齐须逐词齐全",
    )
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "fps": data["fps"],
        "last_frame": last_frame,
        "lines": lines,
        "events": events,
        "timing": timing,
    }


def _task(source, also):
    tracks = [_timeline(source)]
    base = tracks[0]
    if also is not None:
        other = _timeline(also)
        check(fps(other) != fps(base), "请使用不同帧率的同一音轨")
        check(
            base["lines"] == other["lines"] and base["events"] == other["events"],
            "同一标注不可跨音轨、句序或目标词复用",
        )
        tracks.append(other)
    task = {
        "format": "ft-onsets/1",
        "hz": RATE,
        "sources": [{"fps": t["fps"], "sha256": t["sha256"]} for t in tracks],
        "lines": [line for line, _ in base["lines"]],
        "targets": base["events"],
    }
    return task, tracks


def prepare(source, destination, *, also=None):
    task, tracks = _task(source, also)
    for path in (source, also):
        if path is not None:
            check(
                not Path(destination).resolve().is_relative_to(Path(path).resolve()),
                "标注包需置于时间线目录之外",
            )
    with output(destination) as stage:
        for line, audio in tracks[0]["lines"]:
            write_wave(stage / line["file"], audio)
        emit(stage / "task.json", task)
        emit(
            stage / "marks.json",
            {
                "task": fingerprint(task),
                "reviewer": "",
                "marks": [
                    {"event": t["event"], "sample": None} for t in task["targets"]
                ],
            },
        )
        (stage / "README.txt").write_text(
            "请仅在获准的本地环境逐句听辨。以 task.json 的 line、word 和 occurrence 定位第几次出现的词。\n"
            "在音频编辑器以 16000 Hz 打开对应 WAV，不重采样。将词首在本句中的整数样点从 0 起填入 marks.json 的 sample，填入本人代号 reviewer。\n"
            "保留全部事件及顺序。无法判断时保留 null 并请求复核。不要参考模型时码或用毫秒代填。此步骤不会修改音轨或签收。\n",
            encoding="utf-8",
        )
    return {
        "task": fingerprint(task),
        "lines": len(task["lines"]),
        "events": len(task["targets"]),
        "active": "original",
        "independent_acceptance": False,
        "p95_ms": None,
    }


def _measure(track, marks):
    rate = fps(track)
    errors = {}
    previous = -1
    events = []
    for mark, target, (positions, start, end, frame) in zip(
        marks, track["events"], track["timing"], strict=True
    ):
        check(
            set(mark) == {"event", "sample"} and mark["event"] == target["event"],
            "事件不全或顺序不一致",
        )
        manual = start + integer(mark["sample"], 0, end - start - 1)
        check(manual > previous, "人工词首顺序不符")
        previous = manual
        wanted = min(track["last_frame"], nearest(manual * rate / RATE))
        signed = {k: v - manual for k, v in positions.items()}
        for k, diff in signed.items():
            errors.setdefault(k, []).append(abs(diff))
        gap = frame - wanted
        events.append(
            {
                **target,
                "line_sample": mark["sample"],
                "errors_samples": signed,
                "frame": frame,
                "manual_frame": wanted,
                "frame_error": gap,
                "listen": abs(gap) > 1
                or any(abs(v) * 1000 > 80 * RATE for v in signed.values()),
            }
        )
    # Nearest-rank P95, computed with integer ranks even for small samples.
    rank = (95 * len(events) + 99) // 100
    p95 = {k: sorted(err)[rank - 1] * 1000 / RATE for k, err in errors.items()}
    issues = []
    if p95["effective"] > 80:
        issues.append("采用词首 P95 超过 80 毫秒")
    if any(abs(row["frame_error"]) > 1 for row in events):
        issues.append("关键动作偏差超过一帧")
    return {
        "fps": track["fps"],
        "count": len(events),
        "p95_ms": p95,
        "events": events,
        "listen": [ev["event"] for ev in events if ev["listen"]],
        "issues": issues,
    }


def compare(source, packet, ballot, *, also=None):
    packet = Path(packet)
    task, tracks = _task(source, also)
    manifest = packet / "task.json"
    check(
        not packet.is_symlink() and not manifest.is_symlink() and manifest.is_file(),
        "需要原标注包",
    )
    with manifest.open("rb") as f:
        original = _parse(f.read(2_000_001), 2_000_000)
    check(
        fingerprint(original) == fingerprint(task) == ballot["task"],
        "标注与时间线不匹配",
    )
    for line, raw in tracks[0]["lines"]:
        wav = packet / line["file"]
        check(
            wav.is_file() and not wav.is_symlink() and pcm(wav) == raw,
            "标注音轨与原件不一致",
        )
    check(set(ballot) == {"task", "reviewer", "marks"}, "标注字段不符")
    reviewer = text(ballot["reviewer"])
    marks = rows(ballot["marks"])
    check(len(marks) == len(task["targets"]), "请逐词标注")
    results = [_measure(t, marks) for t in tracks]
    return {
        "task": fingerprint(task),
        "reviewer": reviewer,
        "marks_sha256": fingerprint(ballot),
        "results": results,
        "issues": [
            r["fps"] + " fps · " + issue for r in results for issue in r["issues"]
        ],
        "active": "original",
        "independent_acceptance": False,
    }
