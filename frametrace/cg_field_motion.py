"""Dual-zone measurement of apparent repeat rates in short, trusted equipment clips."""

import json
import math
import subprocess
from fractions import Fraction
from itertools import pairwise
from statistics import fmean, median, pstdev

from PIL import Image, ImageStat

from .cg_field import fields, number, require, witness

WIDTH, HEIGHT = 480, 270
MAX_FRAMES = 480


def timings(pts, time_base):
    require(
        type(pts) is list
        and 48 <= len(pts) <= MAX_FRAMES
        and all(type(x) is int for x in pts),
        "需要 48 到 480 个整数时间戳",
    )
    require(
        isinstance(time_base, str) and 0 < len(time_base) <= 32 and "/" in time_base,
        "时基无效",
    )
    n, d = time_base.split("/")
    require(n.isdigit() and d.isdigit() and int(d) > 0 and int(n) > 0, "时基无效")
    scale = Fraction(int(n), int(d))
    dt = [float((j - i) * scale) for i, j in pairwise(pts)]
    period = median(dt)
    require(
        min(dt) > 0
        and 1 / 240 <= period <= 1 / 8
        and max(abs(v / period - 1) for v in dt) < 0.02,
        "时间戳重复、倒退或帧间隔异常",
    )
    return [float((t - pts[0]) * scale) for t in pts]


def probe(src):
    src.as_kind("camera_original", "video_clip")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-select_streams",
        "v:0",
        "-read_intervals",
        f"%+#{MAX_FRAMES + 8}",
        "-show_entries",
        "stream=time_base,width,height:stream_side_data=rotation:frame=pts,width,height",
        "-of",
        "json",
        str(src.path),
    ]
    data = json.loads(subprocess.check_output(cmd, timeout=35, stderr=subprocess.PIPE))
    (stream,) = data["streams"]
    require(
        not any(info.get("rotation") for info in stream.get("side_data_list", [])),
        "请提交已定向片段",
    )
    w, h = stream["width"], stream["height"]
    require(w * 9 == h * 16 and WIDTH <= w <= 4096, "测量基于横向 16:9 片段")
    require(
        all(
            row.get("width") == w and row.get("height") == h and "pts" in row
            for row in data["frames"]
        ),
        "尺寸变化或缺少显示时间戳",
    )
    pts = [row["pts"] for row in data["frames"]]
    times = timings(pts, stream["time_base"])
    return {
        "source": src.id,
        "sha256": src.sha256,
        "kind": src.kind,
        "width": w,
        "height": h,
        "time_base": stream["time_base"],
        "pts": pts,
        "times_s": times,
    }


def _tracking_box(box):
    require(
        type(box) is list and len(box) == 4 and all(type(x) is int for x in box),
        "请选择 480 × 270 参考图上的整数坐标",
    )
    a, b, c, d = box
    require(
        0 <= a < c <= WIDTH and 0 <= b < d <= HEIGHT and min(c - a, d - b) >= 32,
        "跟踪框越界或过小",
    )


def _centroid(image, box, dark_below):
    mask = image.crop(box).convert("L").point(lambda x: 255 if x < dark_below else 0)
    sx = sy = count = 0
    for index, v in enumerate(mask.tobytes()):
        if v:
            sx += index % mask.width
            sy += index // mask.width
            count += 1
    require(0.04 < count / (mask.width * mask.height) < 0.85, "暗色基准丢失或遮挡")
    return round(box[0] + sx / count), round(box[1] + sy / count)


def _red(image, center, delta):
    x, y = (a + b for a, b in zip(center, delta, strict=True))
    require(6 <= x <= WIDTH - 6 and 7 <= y <= HEIGHT - 7, "随动框越界")
    r, g, _ = ImageStat.Stat(image.crop((x - 6, y - 7, x + 6, y + 7))).mean
    return round(r - g, 5)


def track(src, box, offsets, dark_below):
    """Small red patches relative to the centroid of a stable dark opening."""
    _tracking_box(box)
    number(dark_below, 1, 254)
    require(
        isinstance(offsets, list)
        and len(offsets) == 2
        and all(
            isinstance(v, list) and len(v) == 2 and all(type(k) is int for k in v)
            for v in offsets
        )
        and offsets[0][0] < -6
        and offsets[1][0] > 6,
        "需左右两处非重合取样区",
    )
    data = probe(src)
    n = len(data["pts"])
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(src.path),
            "-map",
            "0:v:0",
            "-an",
            "-frames:v",
            str(n + 1),
            "-fps_mode",
            "passthrough",
            "-vf",
            f"scale={WIDTH}:{HEIGHT}",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=80,
        stderr=subprocess.PIPE,
    )
    size = WIDTH * HEIGHT * 3
    require(len(raw) == n * size, "解码数量与时间戳不符")
    centers = []
    signals = [[], []]
    for i in range(n):
        image = Image.frombytes("RGB", (WIDTH, HEIGHT), raw[i * size : (i + 1) * size])
        center = _centroid(image, box, dark_below)
        if centers:
            require(math.dist(centers[-1], center) <= 20, "基准位置跳变")
        centers.append(center)
        for delta, signal in zip(offsets, signals, strict=True):
            signal.append(_red(image, center, delta))
    return {
        **data,
        "centers": centers,
        "signals": signals,
        "offsets": offsets,
        "box": box,
        "dark_below": dark_below,
    }


def _peak(signal, times):
    """Windowed periodic power with an oversampled 3+ cycle search band."""
    n = len(times)
    duration = times[-1] - times[0]
    require(n == len(signal) and n >= 24 and duration > 0, "相关帧不足")
    require(
        all(type(x) in (int, float) and -255 <= x <= 255 for x in signal)
        and pstdev(signal) > 6,
        "色差信号过弱",
    )
    center = fmean(signal)
    y = [
        (v - center) * (0.5 - 0.5 * math.cos(math.tau * i / (n - 1)))
        for i, v in enumerate(signal)
    ]
    energy = n * sum(s * s for s in y)

    def strength(f):
        re = im = 0
        for ts, val in zip(times, y, strict=True):
            a = math.tau * f * ts
            re += val * math.cos(a)
            im += val * math.sin(a)
        return 2 * (re * re + im * im) / energy

    band = [i / (duration * 16) for i in range(3 * 16, 4 * (n - 1) + 1)]
    powers = [strength(f) for f in band]
    best = max(range(len(band)), key=powers.__getitem__)
    require(0 < best < len(band) - 1, "频谱峰位于采样边缘")
    frequency = band[best]
    power = powers[best]
    require(power > 0.21, "重复特征不稳定")
    competitors = [
        val
        for f, val in zip(band, powers, strict=True)
        if abs(f - frequency) > 1.4 / duration
    ]
    require(
        not competitors or power > 1.25 * max(competitors), "存在竞争峰，请核查混叠"
    )
    return frequency, power


def cadence(data):
    t = timings(data["pts"], data["time_base"])
    require(len(data["signals"]) == 2, "必须提供左右两组信号")
    estimates = []
    for y in data["signals"]:
        f, p = _peak(y, t)
        halves = [
            _peak(y[s], t[s])[0]
            for s in (slice(None, len(t) // 2), slice(len(t) // 2, None))
        ]
        require(all(abs(v / f - 1) <= 0.10 for v in halves), "两半片段节拍漂移")
        estimates.append({"feature_hz": f, "relative_power": p, "half_hz": halves})
    f0, f1 = (x["feature_hz"] for x in estimates)
    require(abs(f0 / f1 - 1) <= 0.06, "双侧节拍不符")
    return {
        "tracking": data,
        "views": estimates,
        "apparent_hz": fmean((f0, f1)),
        "fourier_bin_hz": 1 / (t[-1] - t[0]),
        "rpm": None,
        "scope": "feature_passes_in_clip",
        "limitations": [
            "speed_changes_possible",
            "aliasing_possible",
            "features_per_revolution_unverified",
        ],
    }


def rpm_check(result, proof):
    """Conditional conversion only with matching original and witnessed geometry."""
    fields(
        proof,
        "clock",
        "geometry",
        "meter",
        "events_per_revolution",
        "measured_rpm",
        "tolerance_rpm",
        "same_window",
        "native_speed",
    )
    require(
        result["tracking"]["kind"] == "camera_original"
        and proof["same_window"] is True
        and proof["native_speed"] is True,
        "缺少原始时基或同窗复测，不得由片段直接推转速",
    )
    for role, kind in [
        ("clock", "time_record"),
        ("geometry", "feature_count"),
        ("meter", "tachometer"),
    ]:
        proof[role].as_kind(kind)
    count = proof["events_per_revolution"]
    require(type(count) is int and 1 <= count <= 1024, "每圈标记数无效")
    meter = number(proof["measured_rpm"], 0.001)
    tol = number(proof["tolerance_rpm"], 0, meter)
    h = result["tracking"]["sha256"]
    witness(proof["clock"], "time_record", sha256=h, native_speed=True)
    witness(proof["geometry"], "feature_count", sha256=h, events_per_revolution=count)
    witness(
        proof["meter"], "tachometer", sha256=h, same_window=True, measured_rpm=meter
    )
    rpm = result["apparent_hz"] * 60 / count
    return {
        "scope": "operator_witness_comparison",
        "inferred_rpm": rpm,
        "measured_rpm": meter,
        "error_rpm": rpm - meter,
        "within_limit": abs(rpm - meter) <= tol,
        "frequency_bin_rpm": result["fourier_bin_hz"] * 60 / count,
    }
