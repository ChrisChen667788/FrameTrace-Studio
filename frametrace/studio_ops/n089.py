"""Measure actual interruption tails on a two-channel sync recording."""

import math, io, wave, sys, array, hashlib
from ..production import spec, upload, text, num, need, toggle, dump, result, real
from .v500 import code

SPEC = spec(
    "双声道打断时延",
    "上传同步 PCM16 WAV，左声道为独立话筒，右声道为扬声器回录。每次说话前保持播报，每次间隔至少 1.5 秒。按 10 ms 窗检测。",
    upload("audio", "双声道回录", ".wav"),
    text("device", "设备与环境代号", "A"),
    num("threshold", "触发阈值 dBFS", -32, -60, -6),
    toggle("consent", "录音与分析已获许可"),
)


def run(ctx, d):
    need(
        d["consent"] is True and d.get("audio") and len(d["audio"]) <= 40000000,
        "需已授权的回录文件",
    )
    db = real(d["threshold"], -60, -6)
    try:
        with wave.open(io.BytesIO(d["audio"]), "rb") as f:
            rate = f.getframerate()
            need(
                f.getnchannels() == 2
                and f.getsampwidth() == 2
                and rate in (16000, 24000, 44100, 48000)
                and rate <= f.getnframes() <= 180 * rate,
                "请用 1 至 180 秒双声道 PCM16 回录",
            )
            pcm = array.array("h", f.readframes(f.getnframes()))
            need(len(pcm) == 2 * f.getnframes(), "回录截断")
    except (wave.Error, EOFError) as e:
        raise ValueError("WAV 格式错误") from e
    if sys.byteorder == "big":
        pcm.byteswap()
    step = rate // 100
    cut = step * (32768 * 10 ** (db / 20)) ** 2
    left = []
    right = []
    for x in range(0, len(pcm) - 2 * step + 1, 2 * step):
        for k, out in enumerate((left, right)):
            out.append(sum(v * v for v in pcm[x + k : x + 2 * step : 2]) >= cut)
    rows = []
    samples = []
    last = -150
    for i in range(len(left)):
        if i - last < 150 or not left[i] or i and left[i - 1]:
            continue
        if sum(left[i : i + 5]) < 3:
            continue
        last = i
        lat = None
        if i >= 10 and sum(right[i - 10 : i]) >= 8:
            for j in range(i, min(len(right) - 15, i + 120) + 1):
                if not any(right[j : j + 15]):
                    lat = 10 * (j - i)
                    samples.append(lat)
                    break
        rows.append(
            dict(
                打断位置毫秒=i * 10,
                停声延迟毫秒=lat if lat is not None else "缺少基线或超时",
            )
        )
    need(rows, "左声道未检测到打断信号")
    p95 = sorted(samples)[math.ceil(0.95 * len(samples)) - 1] if samples else None
    ok = len(samples) == len(rows) and len(samples) >= 30 and p95 <= 350
    a = dict(
        device=code(d["device"]),
        p95=p95,
        total=len(rows),
        valid=len(samples),
        threshold_met=ok,
        sha=hashlib.sha256(d["audio"]).hexdigest(),
    )
    dump(ctx, "barge.json", dict(a, events=rows))
    return result(
        f"有效 {len(samples)}/{len(rows)} · P95 {p95 if samples else '—'} ms",
        rows,
        ["只分析已录波形，静音间隙和回声可能干扰结果。须独立核验设备与次数。"],
        **a,
    )
