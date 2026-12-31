"""Measured audio on provided samples, separate from semantic listening review."""

import io
import math
import sys
import wave
from array import array

from ..advisor.cases_core import (
    digest,
    integer,
    items,
    need,
    ratio,
    rows,
    sha,
    text,
    token,
)
from ..cinema_audio import analyze, db
from ..power_review.common import artifact, binary, fields, sha256
from .rights import RATE, samples


def _ints(raw):
    values = array("h", raw)
    if sys.byteorder != "little":
        values.byteswap()
    return values


def _stereo(w):
    with wave.open(io.BytesIO(binary(w)), "rb") as f:
        need(
            f.getnchannels() == 2
            and f.getframerate() == RATE
            and f.getsampwidth() == 2
            and f.getcomptype() == "NONE",
            "要求 48 kHz 立体声 PCM16",
        )
        size = integer(f.getnframes(), 960, 480000)
        raw = f.readframes(size)
        need(len(raw) == 4 * size, "样点截断")
        return _ints(raw)


def splice(d):
    fields(d, "original patches")
    need(sys.byteorder == "little", "分析器需小端机器")
    origin = _stereo(d["original"])
    edited = origin[:]
    last = 0
    issues = []
    reports = []
    for i, row in enumerate(items(d["patches"], 24), 1):
        fields(row, "start end wave")
        a = integer(row["start"], last, len(origin) // 2 - 1)
        b = integer(row["end"], a + 960, len(origin) // 2)
        raw = _stereo(row["wave"])
        need(any(raw) and len(raw) == 4 * (b - a) // 2, "补录静音或长度与选区不符")
        left, right = raw[::2].tobytes(), raw[1::2].tobytes()
        comparison = analyze(left, right)
        for warning in comparison["warnings"]:
            if "负相关" in warning:
                issues.append(f"第 {i} 段左右声道负相关")
        channels = []
        for channel, pcm in enumerate((left, right)):
            info = analyze(origin[2 * a + channel : 2 * b : 2].tobytes(), pcm)
            channels.append(info)
            issues.extend(f"第 {i} 段声道 {channel + 1} {w}" for w in info["warnings"])
        edited[2 * a : 2 * b] = raw
        reports.append(
            {
                "window": [a, b],
                "lr_correlation": comparison["correlation"],
                "channels": channels,
            }
        )
        last = b
    for r in reports:
        jumps = [
            max(abs(edited[2 * t + c] - edited[2 * t + c - 2]) for c in range(2))
            for t in r["window"]
            if 0 < t < len(edited) // 2
        ]
        r["peak_jump"] = max(jumps, default=0)
        if r["peak_jump"] > 8192:
            issues.append(f"样点窗 {r['window']} 边缘突跳")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(edited.tobytes())
    return {
        "rate": RATE,
        "windows": reports,
        "issues": issues,
        "state": "blocked" if issues else "review",
        "artifacts": [artifact("listen-stereo.wav", "audio/wav", buf.getvalue())],
        "warning": "只供复听，呼吸提示为信号特征推断。",
    }


def quality(d):
    fields(d, "wave fps segments tolerance")
    raw = samples(d["wave"])
    frame_rate = ratio(d["fps"])
    need(1 <= frame_rate <= 240, "帧率不支持")
    tol = integer(d["tolerance"], 0, 20)
    signal = _ints(raw)
    reports = []
    last = 0
    issues = []
    for k, s in rows(d["segments"]).items():
        fields(s, "id start end subtitle_frame mouth_frame")
        a = integer(s["start"], last, len(signal) - 1)
        b = integer(s["end"], a + 480, len(signal))
        last = b
        cut = signal[a:b]
        peak = max(map(abs, cut))
        rms = math.sqrt(sum(x * x for x in cut) / len(cut))
        # First 10-ms block above -45dBFS, not speech or phoneme recognition.
        onset = next(
            (
                i + a
                for i in range(0, len(cut) - 479, 480)
                if sum(v * v for v in cut[i : i + 480]) >= 480 * 185**2
            ),
            None,
        )
        if peak >= 32767:
            issues.append(k + " 样点触顶")
        if onset is None:
            issues.append(k + " 低电平或整句静音")
        f = None if onset is None else round(onset * frame_rate / RATE)
        offsets = {}
        for field in ("subtitle_frame", "mouth_frame"):
            at = integer(s[field], 0, math.ceil(len(signal) * frame_rate / RATE) - 1)
            offsets[field] = None if f is None else at - f
            if f is not None and abs(at - f) > tol:
                issues.append(k + " " + field + " 与能量起点偏差超限")
        reports.append(
            {
                "id": k,
                "onset_sample": onset,
                "offset_frames": offsets,
                "peak_sample": peak,
                "rms_dbfs": db(rms) if rms else None,
                "pcm": sha256(raw[a * 2 : b * 2]),
            }
        )
    return {
        "segments": reports,
        "state": "blocked" if issues else "review",
        "issues": issues,
        "warning": "仅比较段内样点、能量起点和所给口型/字幕锚点。语义口型、真峰值和 LUFS 需单独复核。",
    }


def decoders(d):
    fields(d, "fps rate expected decoders")
    fps = ratio(d["fps"])
    rate = integer(d["rate"], 8000, 192000)
    need(1 <= fps <= 240, "帧率不支持")
    expected = rows(d["expected"])
    versions = rows(items(d["decoders"], 6))
    need(len(versions) >= 2, "至少两种独立回读")
    issues = []
    results = []
    last = 0
    for c in expected.values():
        fields(c, "id end_frame cue")
        last = integer(c["end_frame"], last + 1)
        token(c["cue"])
    identities = set()
    for k, r in versions.items():
        fields(r, "id engine version chapters")
        ident = text(r["engine"]).casefold()
        need(ident not in identities, "请使用不同的解码器")
        identities.add(ident)
        version = text(r["version"])
        observed = rows(r["chapters"])
        need(expected.keys() == observed.keys(), "解码章节缺项或多项")
        measurements = []
        for key, c in expected.items():
            x = fields(
                observed[key],
                "id video_end_frame subtitle_end_ms cue",
                "audio_end_sample",
            )
            end = c["end_frame"]
            vid = integer(x["video_end_frame"]) - end
            sub = integer(x["subtitle_end_ms"]) * fps / 1000 - end
            audio = None
            if "audio_end_sample" in x:
                audio = integer(x["audio_end_sample"]) * fps / rate - end
            if (
                token(x["cue"]) != c["cue"]
                or abs(vid) > 1
                or abs(sub) > 1
                or (audio is not None and abs(audio) > 1)
            ):
                issues.append(k + "/" + key + " 音画字幕差异超出一帧或字幕不符")
            measurements.append(
                {
                    "id": key,
                    "video_delta": vid,
                    "subtitle_delta": str(sub),
                    "audio_delta": str(audio) if audio is not None else None,
                }
            )
        missing = sum(t["audio_delta"] is None for t in measurements)
        if missing:
            issues.append(f"{k} 缺 {missing} 章音频尾点")
        results.append(
            {"id": k, "engine": ident, "version": version, "measurements": measurements}
        )
    return {
        "results": results,
        "issues": issues,
        "state": "blocked" if issues else "review",
        "warning": "按提交的播放器记录对照，不能证明底层解码器独立。",
    }


def score(d):
    fields(d, "blind_ids script_hash lexicon_hash candidates reviews")
    ids = rows(d["candidates"])
    ids_public = rows(d["blind_ids"])
    need(2 <= len(ids_public) <= 8 and len(ids_public) == len(ids), "候选需二至八路")
    data = {}
    routes = {}
    seen = set()
    for k, v in ids_public.items():
        fields(v, "id candidate")
        target = token(v["candidate"])
        need(target not in routes and k not in ids, "盲号不能重复映射或泄露候选名")
        obj = fields(
            ids[target], "id script_hash lexicon_hash minute_cents license wave"
        )
        need(
            sha(obj["script_hash"]) == sha(d["script_hash"])
            and sha(obj["lexicon_hash"]) == sha(d["lexicon_hash"]),
            "各路需同稿同词表",
        )
        token(obj["license"])
        raw = samples(obj["wave"])
        sig = sha256(raw)
        need(sig not in seen and len(raw) >= 960, "重复音频或长度不足")
        seen.add(sig)
        routes[target] = k
        data[k] = {
            "id": k,
            "digest": sig,
            "samples": len(raw) // 2,
            "minute_cents": integer(obj["minute_cents"]),
            "errors": 0,
            "clarity": 0,
            "natural": 0,
        }
    revision = digest(
        [
            d["script_hash"],
            d["lexicon_hash"],
            data,
            routes,
            {k: row["license"] for k, row in ids.items()},
        ]
    )
    reviewers = set()
    for r in items(d["reviews"], 100, True):
        fields(r, "reviewer revision scores")
        need(sha(r["revision"]) == revision, "声源或试卷改变，旧票失效")
        reviewer = token(r["reviewer"]).casefold()
        need(reviewer not in reviewers, "听评人不可重复")
        reviewers.add(reviewer)
        scores = rows(r["scores"])
        need(scores.keys() == ids_public.keys(), "需逐路打分")
        for k, t in scores.items():
            fields(t, "id clarity natural errors")
            data[k]["clarity"] += integer(t["clarity"], 1, 5)
            data[k]["natural"] += integer(t["natural"], 1, 5)
            data[k]["errors"] += integer(t["errors"])
    key = lambda v: (v["errors"], -v["clarity"], -v["natural"])
    ordered = sorted(data.values(), key=key)
    winner = None
    if (
        len(reviewers) >= 2
        and key(ordered[0]) != key(ordered[1])
        and ordered[0]["errors"] == 0
    ):
        winner = ordered[0]["id"]
    # Files intended for reviewers carry only the assigned anonymous code and
    # fresh PCM headers; strip source metadata. Keep mapping and fee totals private.
    from ..power_review.common import wave_data

    files = [
        artifact(
            f"{k}.wav",
            "audio/wav",
            wave_data(samples(ids[v["candidate"]]["wave"]), RATE),
        )
        for k, v in ids_public.items()
    ]
    return {
        "revision": revision,
        "count": len(reviewers),
        "scores": ordered,
        "winner": winner,
        "artifacts": files,
        "issues": [] if winner else ["不足两人、同分或有错读，保留待复听"],
        "state": "review" if winner else "blocked",
        "warning": "只向听评者分发匿名 WAV，身份、许可与费用待外部核实。",
    }
