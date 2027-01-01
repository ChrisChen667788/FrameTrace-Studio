"""Build an offline audition derivative from paid takes or the locked source. No network."""

import argparse
import array
import hashlib
import json
import math
import re
import subprocess
import sys
import wave
from pathlib import Path

from frametrace.cg_sound import FPS, RATE, SPF, cues_of, digest, place, subtitles


def check_work_paths(*paths):
    from frametrace.cg_render import checked_volume

    base = checked_volume()
    if not base or any(
        p.resolve() != p or base / "projects" not in p.parents for p in paths
    ):
        raise ValueError("需指定已核实工作盘的本地项目路径")


def ff(args, data):
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            *args,
        ],
        input=data,
        capture_output=True,
        timeout=45,
        check=True,
    )


def pcm(data):
    return array.array("h", data)


RAW = ["-f", "s16le", "-ar", str(RATE), "-ac", "1"]


def decode(path, seconds):
    if (
        sys.byteorder != "little"
        or path.is_symlink()
        or path.stat().st_size > 64 * 1024**2
    ):
        raise ValueError("需要本地普通音频文件及小端环境")
    if path.suffix not in (".wav", ".mp3"):
        raise ValueError("音轨格式错误")
    data = ff(
        [
            "-v",
            "error",
            "-protocol_whitelist",
            "pipe",
            "-f",
            path.suffix[1:],
            "-i",
            "pipe:0",
            "-t",
            str(seconds + 1),
            *RAW,
            "pipe:1",
        ],
        path.read_bytes(),
    )
    signal = pcm(data.stdout)
    if not RATE // 3 < len(signal) <= RATE * seconds or data.stderr.strip():
        raise ValueError("音频过短、超长或解码失败")
    return signal


def trim(x):
    # Keep consonants and room tone around the first / last non-silent 10 ms.
    n = RATE // 100
    active = [
        i for i in range(0, len(x), n) if sum(v * v for v in x[i : i + n]) > n * 58**2
    ]
    if not active or active[-1] - active[0] < RATE // 5:
        raise ValueError("没有足够的有效音频")
    first = max(0, active[0] - 9 * n)
    stop = min(len(x), active[-1] + 16 * n)
    y = x[first:stop]
    for i in range(240):
        y[i] = round(y[i] * i / 240)
        y[-i - 1] = round(y[-i - 1] * i / 240)
    return y, (first, len(x) - stop)


def meter(x):
    info = ff(
        [
            *RAW,
            "-i",
            "pipe:0",
            "-af",
            "ebur128=peak=true:framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        x.tobytes(),
    ).stderr.decode()
    i = re.search(r"I:\s*(-?[\d.]+) LUFS", info)
    p = re.search(r"Peak:\s*(-?[\d.]+) dBFS", info)
    if not i or not p or float(i[1]) < -50:
        raise ValueError("响度测量失败")
    return float(i[1]), float(p[1])


def normalize(x):
    loudness, peak = meter(x)
    gain = min(-20 - loudness, -2 - peak)
    if gain > 18:
        raise ValueError("请检查过低的录音电平")
    factor = 10 ** (gain / 20)
    y = array.array("h", (round(v * factor) for v in x))
    return y, {"in_lufs": loudness, "in_dbtp": peak, "gain_db": round(gain, 2)}


def pair(a, b):
    # Two voices inside one 10 s shot. Never cut words to fit.
    frames = 10 * FPS - 2 * 4 - 6
    if math.ceil(len(a) / SPF) + math.ceil(len(b) / SPF) <= frames:
        return (a, b), 1
    speed = math.ceil((len(a) + len(b)) / (SPF * (frames - 2)) * 1000) / 1000
    if speed > 1.16:
        raise ValueError("需要重录，不允许过度加速")
    adjusted = tuple(
        pcm(
            ff(
                [*RAW, "-i", "pipe:0", "-af", f"atempo={speed}", *RAW, "pipe:1"],
                x.tobytes(),
            ).stdout
        )
        for x in (a, b)
    )
    place(list(map(len, adjusted)), margin=4, gap=6)
    return adjusted, speed


def load_take(folder, provider, i, text):
    if provider == "jimeng":
        candidates = [folder / "takes" / f"{i:02d}.{ext}" for ext in ("wav", "mp3")]
        found = [p for p in candidates if p.is_file()]
        if len(found) != 1:
            raise ValueError("格式不确定，需核对即梦原件")
        path = found[0]
        record = folder / f"take-{i:02d}.json"
        keys = ("cue", "text_sha256", "audio_sha256")
    elif provider == "minimax":
        path = folder / f"{i:02d}.wav"
        record = path.with_suffix(".json")
        keys = ("n", "text_sha", "sha256")
    else:
        raise ValueError("未知配音来源")
    row = json.loads(record.read_text("utf-8"))
    if (provider == "jimeng" and row.get("state") != "succeeded") or [
        row.get(k) for k in keys
    ] != [i, hashlib.sha256(text.encode()).hexdigest(), digest(path)]:
        raise ValueError(f"第 {i} 句录音或稿件与回执不符")
    if not row.get("voice") or not row.get("model"):
        raise ValueError("音色缺失")
    return decode(path, 20), {
        "raw": digest(path),
        "receipt": digest(record),
        "voice": row["voice"],
        "model": row["model"],
    }


def locked(reel, original):
    stem = original / "narration.wav"
    ref = digest(stem)
    cues = cues_of((original / "narration.srt").read_text("utf-8"))
    if len(cues) != 12:
        raise ValueError("只接受本片十二句")
    for i, (a, b, text) in enumerate(cues):
        plan = json.loads((reel / f"{i + 1:02d}" / "plan.json").read_text("utf-8"))
        br, sub = plan["brief"], plan["subject"]
        if (
            br["stem_sha256"],
            br["fps"],
            br["first"],
            br["stop"],
            sub["window"],
            sub["spoken"],
            sub["script"],
        ) != (ref, FPS, a, b, [a * SPF, b * SPF], text, text) or not 240 * (
            i // 2
        ) <= a < b <= 240 * (1 + i // 2):
            raise ValueError("原声、时码或稿件已变更")
    return cues, ref


def save(path, x):
    with path.open("xb") as f, wave.open(f, "wb") as w:
        w.setparams((1, 2, RATE, len(x), "NONE", "not compressed"))
        w.writeframes(x.tobytes())


def edit(reel, original, provider, folder, out):
    if out.exists():
        raise FileExistsError(out)
    cues, ref = locked(reel, original)
    stem = decode(original / "narration.wav", 60) if provider == "original" else None
    if stem is not None and len(stem) != 60 * RATE:
        raise ValueError("原声时长异常")
    takes = []
    rows = []
    for i, (a, b, text) in enumerate(cues, 1):
        if stem is None:
            x, receipt = load_take(folder, provider, i, text)
        else:
            x = stem[a * SPF : b * SPF]
            receipt = {"raw": ref, "voice": "original", "model": "original"}
        trimmed, removed = (x, (0, 0)) if provider == "jimeng" else trim(x)
        takes.append(trimmed)
        rows.append(
            {
                "id": i,
                "source_frames": [a, b],
                "text": text,
                "samples": len(x),
                "trim": removed,
                **receipt,
            }
        )
    if len({(r["voice"], r["model"]) for r in rows}) != 1 or (
        stem is None and len({r["raw"] for r in rows}) != 12
    ):
        raise ValueError("重复录音或音色不一致")
    cuts = []
    for i in range(0, 12, 2):
        clips, speed = (
            (takes[i : i + 2], 1) if provider == "jimeng" else pair(*takes[i : i + 2])
        )
        for j, clip in enumerate(clips, i):
            y, adjustment = normalize(clip)
            rows[j].update(tempo=speed, **adjustment)
            cuts.append(y)
    if provider == "jimeng":
        # Preserve each disclosure and all source samples on a separate review reel.
        cursor = 6
        positions = []
        for x in cuts:
            end = cursor + math.ceil(len(x) / SPF)
            positions.append((cursor, end))
            cursor = end + 12
        n = cursor * SPF
    else:
        positions = place(list(map(len, cuts)), margin=4, gap=6)
        n = 60 * RATE
    bed = array.array("h", [0]) * n
    out.mkdir(parents=True, exist_ok=False)
    for x, row, (a, b) in zip(cuts, rows, positions, strict=True):
        bed[a * SPF : a * SPF + len(x)] = x
        path = out / f"{row['id']:02d}.wav"
        save(path, x)
        row.update(frames=[a, b], audio=digest(path))
    texts = [r["text"] for r in rows]
    for kind in ("srt", "vtt"):
        (out / f"voice.{kind}").write_text(
            subtitles(positions, texts, vtt=kind == "vtt"), "utf-8"
        )
    save(out / "voice.wav", bed)
    loudness, peak = meter(bed)
    report = {
        "source": ref,
        "provider": provider,
        "lufs": loudness,
        "dbtp": peak,
        "fps": FPS,
        "rate": RATE,
        "length": len(bed),
        "rows": rows,
        "audio": digest(out / "voice.wav"),
        "srt": digest(out / "voice.srt"),
        "signed_off": False,
        "commercial_license_verified": False,
        "timed_to_picture": provider != "jimeng",
    }
    (out / "edit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), "utf-8"
    )
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("reel", "original", "folder", "out"):
        cli.add_argument(key, type=Path)
    cli.add_argument(
        "--provider", required=True, choices=["original", "minimax", "jimeng"]
    )
    args = cli.parse_args()
    check_work_paths(args.reel, args.original, args.folder, args.out)
    d = edit(**vars(args))
    print(d["provider"], d["lufs"], d["dbtp"], [r["tempo"] for r in d["rows"]])
