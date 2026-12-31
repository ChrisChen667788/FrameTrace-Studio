"""Rebuild two separate PCM, subtitle and action timelines from local word offsets."""

import hashlib
import itertools
import json
import math
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ..advisor.datafilm import (
    code,
    film_anchor,
    fps,
    index,
    integer,
    nearest,
    rows,
    text,
)
from ..decision_next import check
from ..media_next.audio import align
from .files import digest, emit, output
from .listen import RATE, pcm, write_wave


def recognize(audio, model, language):
    """Whisper.cpp word segmentation. Never use subtitle boundaries as word marks."""
    check(language in ("zh", "en") and model.is_file(), "请指定本地 Whisper 模型和语言")
    with TemporaryDirectory() as tmp:
        stem = Path(tmp) / "clip"
        write_wave(stem.with_suffix(".wav"), audio)
        subprocess.run(
            [
                "whisper-cli",
                "-m",
                str(model.resolve()),
                "-f",
                str(stem.with_suffix(".wav")),
                "-l",
                language,
                "-ml",
                "1",
                "-sow",
                "-oj",
                "-of",
                str(stem),
                "-np",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=150,
            check=True,
        )
        result = json.loads(stem.with_suffix(".json").read_text("utf-8"))
        words = []
        for seg in result["transcription"]:
            word = re.sub(r"^[^\w]+|[^\w]+$", "", seg["text"])
            if not word:
                continue
            start = integer(seg["offsets"]["from"], 0) * RATE // 1000
            check(
                (not words or start > words[-1]["sample"]) and start < len(audio) // 2,
                "识别样点无效",
            )
            words.append({"word": word, "sample": start})
        check(words, "无可定位词")
        return words


def _stamp(sample):
    t = (sample * 1000 + RATE // 2) // RATE
    return f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02},{t % 1000:03}"


def _compose(lines, cache, data, base, model, folder):
    f = fps(data)
    track = bytearray()
    subtitles = []
    cues = []
    actions = []
    for n, line in enumerate(lines, 1):
        path = base / line["wav"]
        check(
            path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(base),
            "仅接受指定目录下的 WAV",
        )
        audio = pcm(path)
        sha = hashlib.sha256(audio).hexdigest()
        start = len(track) // 2
        samples = len(audio) // 2
        end = start + samples
        check(
            samples >= RATE // 100 and end <= RATE * 300, "单句过短或总时长超过五分钟"
        )
        if sha not in cache:
            cache[sha] = recognize(audio, model, data["language"])
        words = cache[sha]
        caption = text(line["caption"], 300)
        track.extend(audio)
        subtitles.append(f"{n}\n{_stamp(start)} --> {_stamp(end)}\n{caption}\n\n")
        cues.append(
            {
                "line": line["id"],
                "start": start,
                "end": end,
                "caption": caption,
                "pcm_sha256": sha,
                "words": words,
            }
        )
        for item in rows(line["anchors"]):
            keyword = text(item["word"])
            hits = [w for w in words if keyword.casefold() == w["word"].casefold()]
            check(
                hits and (len(hits) == 1 or "occurrence" in item),
                "未识别关键词或同词有歧义",
            )
            hit = hits[integer(item.get("occurrence", 1), 1, len(hits)) - 1]
            event = code(item["event"])
            sample = start + hit["sample"]
            row = {"id": event, "event": event, "word": keyword, "native": sample}
            for name in ("forced", "manual", "correction"):
                if name in item:
                    row[name] = start + integer(item[name], 0, samples - 1)
            if "correction" in item:
                row["reviewer"] = text(item["reviewer"])
            if "action" in item:
                row["action"] = integer(item["action"])
            actions.append(row)
    frames = math.ceil(len(track) // 2 * f / RATE)
    config = {"fps": data["fps"], "hz": RATE, "frames": frames}

    def projected(row):
        value = row.get("correction", row["native"])
        return dict(
            row, sample=value, action=min(frames - 1, nearest(value * f / RATE))
        )

    check(
        all(a["native"] < b["native"] for a, b in itertools.pairwise(actions)),
        "识别词序无效",
    )
    proposed = [projected(row) for row in actions]
    anchors = film_anchor(dict(config, words=proposed, tolerance=1))["anchors"]
    compared = None
    if any("manual" in row or "forced" in row or "action" in row for row in actions):
        check(
            all({"manual", "forced", "action"} <= row.keys() for row in actions),
            "对照测量需逐词提供独立标注、外部对齐与原动作帧",
        )
        compared = align(dict(config, source="native", words=actions))
    folder.mkdir()
    write_wave(folder / "track.wav", track)
    (folder / "captions.srt").write_text("".join(subtitles), encoding="utf-8")
    result = dict(
        **config,
        cues=cues,
        observed=actions,
        actions=anchors,
        word_source="whisper.cpp",
        comparison=compared,
        independent_acceptance=False,
    )
    emit(folder / "timeline.json", result)
    return result


def retime(data, base, model, destination):
    lines = index(data["lines"], hi=24)
    change = data["replace"]
    target = code(change["id"])
    check(target in lines, "待替换句不存在")
    model = Path(model)
    base = Path(base).resolve(strict=True)
    cache = {}
    with output(destination) as stage:
        old = _compose(lines.values(), cache, data, base, model, stage / "original")
        lines[target] = change
        new = _compose(lines.values(), cache, data, base, model, stage / "proposal")
        check(
            [a["id"] for a in old["actions"]] == [a["id"] for a in new["actions"]],
            "替换前后动作不一致",
        )
        changed = [
            a["line"]
            for a, b in zip(old["cues"], new["cues"], strict=True)
            if a["pcm_sha256"] != b["pcm_sha256"]
        ]
        check(changed == [target], "请替换且只替换一条音轨")
        summary = {
            "replaced": target,
            "model_sha256": digest(model),
            "fps": data["fps"],
            "recognitions": len(cache),
            "shifts": [
                {"event": a["id"], "before": a["nearest"], "after": b["nearest"]}
                for a, b in zip(old["actions"], new["actions"], strict=True)
            ],
            "comparison": new["comparison"],
            "issues": new["comparison"]["issues"] if new["comparison"] else [],
            "active": "original",
            "independent_acceptance": False,
        }
        emit(stage / "change.json", summary)
        return summary
