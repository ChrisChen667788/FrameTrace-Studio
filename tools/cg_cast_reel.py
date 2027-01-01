"""Offline, zero-order four-route requests bound to the original 60 s edit."""

import argparse
import io
import json
import math
import os
import sys
import wave
from array import array
from datetime import date
from pathlib import Path

from frametrace.advisor.cases_core import digest, need
from frametrace.cg_cast import ROUTES, codes, jury, plan
from frametrace.cg_cast_archive import _audio_source
from frametrace.cg_cast_audio import unpack
from frametrace.cg_cast_reel import page, review_notes
from frametrace.cg_sound import asr_review, cues_of
from frametrace.power_review.common import sha256
from frametrace.storage_profile import storage_root
from tools.cg_cast import assess, dump, load, read, request


def take_for(audio, take, script):
    for pool in ("take-A", "take-B"):
        folder = audio / pool
        need(not folder.is_symlink(), "不接受外链音源")
        path = folder / f"{take['id']:03}.json"
        if not path.exists():
            continue
        info = load(path)
        if info["sha256"] == take["sha256"]:
            need(
                take["sha256"] == sha256(read(path.with_suffix(".wav"), 8000000))
                and info["id"] == take["id"]
                and info["text"] == script
                and info["voice"] == take["voice"],
                "配音原件与剪辑表不符",
            )
            return {
                "take": pool,
                "hash": take["sha256"],
                "pinyin": info["pinyin"],
                "distribution": info["distribution"],
            }
    raise ValueError("未找到剪辑表对应的原件")


def slice_wav(decoded, first, stop):
    rate, channels, raw = decoded
    need(
        len(raw) == rate * channels * 2 * 60 and 0 <= first < stop <= rate * 60,
        "60 秒分轨或句窗不符",
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", ""))
        wav.writeframes(raw[2 * channels * first : 2 * channels * stop])
    return buf.getvalue()


def build(audio, template, out):
    raw, srt, asr = _audio_source(audio)
    sources = {k: unpack(v, stem=True) for k, v in raw.items()}
    stem = sha256(raw["narration"])
    need(
        template["stem_sha256"] == stem
        and template["use"] == "internal"
        and template["budget_fen"] == 0
        and template["fps"] == 24,
        "仅支持同版干声、24 fps、零预算内部任务",
    )
    cues = cues_of(srt.decode())
    edit = load(audio / "final" / "edit.json")
    need(
        len(cues) == len(edit["takes"]) == 12
        and edit["rate"] == 48000
        and edit["fps"] == 24,
        "需要原片 12 句剪辑表",
    )
    checked = asr_review(
        [{"text": c[2], "id": i} for i, c in enumerate(cues, 1)],
        [{"id": c["id"], "observed": c["transcript"]} for c in asr["cues"]],
        ["球磨机", "齿轮", "钢球", "矿团"],
    )
    rows = []
    tasks = []
    for n, ((first, stop, script), take, trace) in enumerate(
        zip(cues, edit["takes"], checked["cues"], strict=True), 1
    ):
        need(
            (take["id"], take["start_frame"], take["end_frame"]) == (n, first, stop),
            "原件与字幕句窗不符",
        )
        task = plan(
            dict(template, cue=f"review-{n}", first=first, stop=stop, script=script)
        )
        tasks.append(task)
        rows.append(
            {
                "id": n,
                "text": script,
                "asr": trace["transcript"],
                "matched": trace["matched"],
                "window": task["subject"]["window"],
                "plan": digest(task),
                "files": {},
                **take_for(audio, take, script),
            }
        )
    out.mkdir(mode=0o700)
    for row, task in zip(rows, tasks, strict=True):
        key = f"{row['id']:02}"
        request(task, out / key)
        for channel, decoded in sources.items():
            clip = slice_wav(decoded, *row["window"])
            filename = f"{key}-{channel}.wav"
            dump(out / filename, clip)
            row["files"][filename] = sha256(clip)
    reel = {
        "rows": rows,
        "narration": stem,
        "mix": sha256(raw["mix"]),
        "subtitle": sha256(srt),
    }
    dump(out / "reel.json", reel)
    dump(out / "index.html", page(reel))
    return digest(reel)


def compare_levels(voice, mix, start):
    """100 ms voiced windows. A level contrast for triage, never an audibility verdict."""
    hz, channels, dry = voice
    rate, n, wet = mix
    need(
        hz == rate == 48000 and channels == n and len(dry) == len(wet), "两轨格式不一致"
    )
    direct, total = array("h", dry), array("h", wet)
    if sys.byteorder != "little":
        direct.byteswap()
        total.byteswap()
    stride = channels * hz // 10
    blocks = []
    for offset in range(0, len(direct) - stride + 1, stride):
        d = direct[offset : offset + stride]
        w = total[offset : offset + stride]
        signal = sum(v * v for v in d)
        rest = sum((s - v) ** 2 for s, v in zip(w, d, strict=True))
        blocks.append((signal, rest, start + offset // channels))
    peak = max((v for v, _, _ in blocks), default=0)
    need(peak > 0, "未检测到旁白")
    active = [row for row in blocks if row[0] * 100 >= peak]
    weakest = (
        min((10 * math.log10(v / r), pos) for v, r, pos in active if r)
        if any(r for _, r, _ in active)
        else None
    )
    return {
        "active_100ms": len(active),
        "lowest_db": round(weakest[0], 2) if weakest else None,
        "at_sample": weakest[1] if weakest else None,
    }


def audit(folder, day, reference):
    reel = load(folder / "reel.json")
    need(
        digest(reel) == reference and len(reel["rows"]) == 12,
        "批次清单与保留的摘要不符",
    )
    need(read(folder / "index.html", 2_000_000) == page(reel), "复听页已变更")
    ready = []
    counts = dict.fromkeys(ROUTES, 0)
    report = []
    for n, row in enumerate(reel["rows"], 1):
        key = f"{n:02}"
        clips = {}
        for filename, sha in row["files"].items():
            need(
                Path(filename).name == filename
                and sha256(clip := read(folder / filename, 5_000_000)) == sha,
                "复听片段变更",
            )
            clips[filename] = unpack(clip)
        contrast = compare_levels(
            clips[key + "-narration.wav"], clips[key + "-mix.wav"], row["window"][0]
        )
        task, takes, pending = assess(folder / key, day)
        need(row["id"] == n and digest(task) == row["plan"], "候选请求不属于本句")
        for route in takes:
            counts[route] += 1
        if not pending:
            try:
                jury(task, takes, codes())
                ready.append(n)
            except ValueError as exc:
                pending["jury"] = str(exc)
        report.append(
            {
                "id": n,
                "pending": pending,
                "voice_to_residual": contrast,
                "voice_required": [
                    r
                    for r in ROUTES
                    if task["brief"]["options"][r]["voice"] == "unassigned"
                ],
            }
        )
    held = [r["id"] for r in reel["rows"] if not r["matched"]]
    return {
        "title": "原声复核与四路配音征集",
        "reference": reference,
        "as_of": str(day),
        "metrics": {
            "原片双轨复听": "12 句",
            "原片转写待核": held,
            "候选预检": f"{sum(counts.values())} / 48",
            "可组织盲评": f"{len(ready)} / 12 句",
            "本工具发单": 0,
        },
        "eligible": counts,
        "ready": ready,
        "details": report,
        "contrast_method": "100 ms 非重叠窗，仅统计干声均方值距本句最高值 20 dB 内的完整窗。对照混音减干声的剩余信号，数值仅供定位。",
        "winner": None,
        "pending": [
            "原声需人工复听",
            "四路均需同稿、原件与授权核验",
            "真人盲评及商用权利核验待完成",
        ],
        "signed_off": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    for action, option in [
        ("build", "--template"),
        ("audit", "--reference"),
        ("notes", "--reference"),
    ]:
        p = cmd.add_parser(action)
        p.add_argument("source", type=Path)
        p.add_argument("out", type=Path)
        p.add_argument(option, required=True, type=Path if action == "build" else str)
        if action == "notes":
            p.add_argument("--ballot", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    base = storage_root()
    need(
        not base or base / "projects" in args.out.resolve().parents,
        "请使用工作盘项目目录",
    )
    need(not args.out.exists() and not args.out.is_symlink(), "请用新输出路径")
    if args.action == "build":
        print(build(args.source, load(args.template), args.out))
    elif args.action == "notes":
        reel = load(args.source / "reel.json")
        need(digest(reel) == args.reference, "批次摘要不符")
        dump(args.out, review_notes(reel, load(args.ballot)))
    else:
        result = audit(args.source, date.today(), args.reference)
        dump(args.out, result)
        print(json.dumps(result["metrics"], ensure_ascii=False))


if __name__ == "__main__":
    main()
