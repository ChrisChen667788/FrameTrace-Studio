"""Sample-accurate edits of locally supplied PCM; no generation or external services."""

import base64
import binascii
import math
import struct
import sys
from array import array

from .core import Result
from .post_base import card, csv_bytes, packet, real, require, schema, whole


def wav_bytes(rate, channels, samples):
    body = array("h", samples)
    if sys.byteorder != "little":
        body.byteswap()
    raw = body.tobytes()
    return (
        struct.pack(
            "<4sI4s4sIHHIIHH4sI",
            b"RIFF",
            len(raw) + 36,
            b"WAVE",
            b"fmt ",
            16,
            1,
            channels,
            rate,
            rate * channels * 2,
            channels * 2,
            16,
            b"data",
            len(raw),
        )
        + raw
    )


def audio(text):
    require(
        isinstance(text, str) and 56 <= len(text) <= 2_097_152, "请上传小段 PCM16 WAV"
    )
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as e:
        raise ValueError("WAV Base64 编码不合法") from e
    require(
        len(raw) >= 44
        and raw[:4] == b"RIFF"
        and raw[8:12] == b"WAVE"
        and int.from_bytes(raw[4:8], "little") == len(raw) - 8,
        "WAV 文件头或长度无效",
    )
    fields = {}
    p = 12
    blocks = 0
    while p < len(raw):
        blocks += 1
        require(p + 8 <= len(raw) and blocks <= 128, "WAV 数据块异常")
        k, n = struct.unpack_from("<4sI", raw, p)
        p += 8
        require(p + n <= len(raw), "WAV 数据截断")
        if k in (b"fmt ", b"data"):
            require(k not in fields, "WAV 数据块重复")
            fields[k] = raw[p : p + n]
        p += n + n % 2
    require(
        p == len(raw) and len(fields.get(b"fmt ", b"")) >= 16 and fields.get(b"data"),
        "缺少有效音频或格式块",
    )
    codec, ch, rate, bps, width, bits = struct.unpack_from("<HHIIHH", fields[b"fmt "])
    require(
        codec == 1 and ch in (1, 2) and bits == 16 and 8000 <= rate <= 96000,
        "需 8 至 96 kHz 的单声道或立体声 PCM16",
    )
    require(
        width == ch * 2 and bps == rate * width and len(fields[b"data"]) % width == 0,
        "WAV 样点对齐异常",
    )
    samples = array("h")
    samples.frombytes(fields[b"data"])
    if sys.byteorder != "little":
        samples.byteswap()
    return rate, ch, samples


def dual(d):
    sr, ch, a = audio(d["wav_a"])
    hz, n, b = audio(d["wav_b"])
    require((sr, ch) == (hz, n), "两段音频的采样率和声道数必须一致")
    return sr, ch, a, b


def finish(summary, name, rate, ch, samples, **detail):
    require(0 < len(samples) and not len(samples) % ch, "无可用输出")
    require(
        min(samples) >= -32768 and max(samples) <= 32767,
        "输出超出 PCM16 范围，请降低音量",
    )
    payload = dict(
        rate=rate,
        channels=ch,
        frames=len(samples) // ch,
        peak=max(map(abs, samples)),
        **detail,
    )
    return Result(summary, payload, [], {name + ".wav": wav_bytes(rate, ch, samples)})


def trim(d):
    rate, ch, signal = audio(d["wav"])
    level = whole(d["threshold"], 1, 32767, "样点门槛")
    pad = whole(d["margin"], 0, rate, "样点余量")
    start = next((i // ch for i, v in enumerate(signal) if abs(v) >= level), None)
    require(start is not None, "未找到超过门限的样点")
    end = (
        next(i // ch for i in range(len(signal) - 1, -1, -1) if abs(signal[i]) >= level)
        + 1
    )
    left = max(0, start - pad)
    right = min(len(signal) // ch, end + pad)
    return finish(
        "只去掉首尾的低电平区间",
        "trim",
        rate,
        ch,
        signal[left * ch : right * ch],
        window=[left, right],
    )


def duck(d):
    rate, ch, signal = audio(d["wav"])
    size = len(signal) // ch
    gain = 10 ** (real(d["db"], -72, -0.01) / 20)
    ramp = whole(d["ramp"], 1, rate, "包络帧")
    # Linear-time minimum envelope. Overlaps never compound attenuation.
    amount = bytearray(size)
    diff = [0] * (size + 1)
    for r in schema(d["ranges"], "start end"):
        a = whole(r["start"], 0, size - 1)
        b = whole(r["end"], a + 1, size)
        diff[a] += 1
        diff[b] -= 1
    count = 0
    nearest = -ramp
    factors = []
    for i in range(size):
        count += diff[i]
        amount[i] = count > 0
        if amount[i]:
            nearest = i
        factors.append(max(0, 1 - (i - nearest) / ramp))
    nearest = size + ramp
    for i in range(size - 1, -1, -1):
        if amount[i]:
            nearest = i
        k = max(factors[i], 1 - (nearest - i) / ramp)
        for c in range(ch):
            idx = i * ch + c
            signal[idx] = round(signal[idx] * (1 - k * (1 - gain)))
    return finish(
        "已降低对白期间的背景幅度",
        "ducked",
        rate,
        ch,
        signal,
        covered_frames=sum(amount),
        gain=gain,
    )


def crossfade(d):
    rate, ch, a, b = dual(d)
    width = whole(d["width"], 2, min(len(a), len(b)) // ch, "交叠样点帧")
    out = a[: -width * ch]
    for i in range(width):
        k = i / (width - 1)
        for c in range(ch):
            out.append(round((1 - k) * a[(i - width) * ch + c] + k * b[i * ch + c]))
    out.extend(b[width * ch :])
    return finish(
        "线性互补淡化拼接，保留左右原始声道",
        "crossfade",
        rate,
        ch,
        out,
        overlap_frames=width,
    )


def peak(d):
    rate, ch, s = audio(d["wav"])
    old = max(map(abs, s))
    require(old > 0, "静音无法归一化")
    factor = 32767 * 10 ** (real(d["peak_db"], -60, 0) / 20) / old
    return finish(
        "样本峰值已调整，未测真峰值或 LUFS",
        "peak",
        rate,
        ch,
        [round(v * factor) for v in s],
        gain=factor,
    )


def phase(d):
    rate, ch, s = audio(d["wav"])
    require(ch == 2, "相位检查需要立体声")
    a, b = s[0::2], s[1::2]
    n = len(a)

    def central(x, y):
        return n * sum(j * k for j, k in zip(x, y, strict=True)) - sum(x) * sum(y)

    norm = central(a, a) * central(b, b)
    require(norm > 0, "单侧恒定或静音，无法计算相关性")
    corr = central(a, b) / math.sqrt(norm)
    return packet(
        "左右声道相关性检查",
        "phase",
        {"correlation": corr, "rate": rate, "frames": n},
        ["负相关，合并单声道时可能抵消"] if corr < 0 else [],
    )


def dc(d):
    rate, ch, s = audio(d["wav"])
    means = [sum(s[i::ch]) / (len(s) // ch) for i in range(ch)]
    result = [round(x - means[i % ch]) for i, x in enumerate(s)]
    return finish(
        "逐声道减去整段平均值", "dc_removed", rate, ch, result, removed_dc=means
    )


def clipped(d):
    rate, ch, s = audio(d["wav"])
    n = whole(d["minimum"], 1, rate, "连续样点数")
    body = []
    for c in range(ch):
        start = None
        for i in range(len(s) // ch + 1):
            hot = i < len(s) // ch and s[i * ch + c] in (-32768, 32767)
            if hot and start is None:
                start = i
            elif not hot and start is not None:
                if i - start >= n:
                    body.append((c + 1, start, i, i - start))
                    require(len(body) <= 20000, "区间过多，请分段检查")
                start = None
    return Result(
        "复核连续满幅样点",
        {"rate": rate, "regions": len(body), "first": [list(row) for row in body[:20]]},
        ["满幅区间需听审"] if body else [],
        {"clips.csv": csv_bytes(["channel", "start", "end", "samples"], body)},
    )


def cue_sheet(d):
    rate = whole(d["fps"], 1, 120)
    score = whole(d["length"], 1)
    total = whole(d["timeline"], 1)
    rows = []
    prior = 0
    for c in schema(d["uses"], "at source frames"):
        a = whole(c["at"], prior, total - 1)
        start = whole(c["source"], 0, score - 1)
        n = whole(c["frames"], 1, min(total - a, score - start))
        rows.append([a, a + n, start, start + n, n / rate])
        prior = a + n
    frames = sum(r[1] - r[0] for r in rows)
    require(frames <= whole(d["allowed"], 1), "合计使用时长超过填写上限")
    return Result(
        "已核对配乐区间与累计时长",
        {"frames": frames, "seconds": frames / rate, "rights_verified": False},
        ["基于自填限制，未验证授权原件。"],
        {
            "music_uses.csv": csv_bytes(
                ["record_in", "record_out", "source_in", "source_out", "seconds"], rows
            )
        },
    )


def sync(d):
    rate, ch, a, b = dual(d)
    radius = whole(d["max_lag"], 1, 2048, "最大偏移帧")
    start = whole(d["start"], radius, len(a) // ch - 1)
    n = whole(d["window"], 8, 4096, "相关区间帧数")
    require(
        (start + n) * ch <= len(a) and (start + n + radius) * ch <= len(b),
        "对齐区间越界",
    )
    require((2 * radius + 1) * n <= 2_000_000, "相关运算范围过大，请缩小窗口或搜索半径")
    x = a[start * ch : (start + n) * ch : ch]
    avg = sum(x)
    base = n * sum(v * v for v in x) - avg * avg
    require(base > 0, "参考窗口没有变化")
    scores = []
    for delta in range(-radius, radius + 1):
        y = b[(start + delta) * ch : (start + delta + n) * ch : ch]
        total = sum(y)
        var = n * sum(t * t for t in y) - total * total
        if not var:
            continue
        xy = n * sum(s * t for s, t in zip(x, y, strict=True)) - avg * total
        scores.append((xy / math.sqrt(base * var), delta))
    scores.sort(reverse=True)
    require(
        scores
        and scores[0][0] > 0.65
        and (len(scores) == 1 or scores[0][0] - scores[1][0] > 1e-6),
        "无法唯一对齐，检查周期信号或更换窗口",
    )
    strength, lag = scores[0]
    return packet(
        "完成首声道局部对齐，正值表示第二段较晚",
        "offset",
        {"lag_samples": lag, "lag_ms": 1000 * lag / rate, "correlation": strength},
    )


def bus(d):
    rate, ch, a, b = dual(d)
    gain_a, gain_b = [10 ** (real(d[k], -72, 12) / 20) for k in ("db_a", "db_b")]
    offset = whole(d["offset"], 0, len(a) // ch, "第二轨起点") * ch
    length = max(len(a), len(b) + offset)
    mixed = [0] * length
    for i, v in enumerate(a):
        mixed[i] = v * gain_a
    for i, v in enumerate(b):
        mixed[offset + i] += v * gain_b
    return finish(
        "按指定起点合并两轨，较短轨道尾部补零",
        "mix",
        rate,
        ch,
        [round(x) for x in mixed],
        offset=offset // ch,
    )


def demo(delay=0, stereo=False):
    # A short diagnostic impulse train only, never a melody.
    raw = (
        [0] * (16 + delay)
        + [140, 630, -470, 1705, 10, -197, 5, -931, 32767, 32767, 32767, 18]
        + [0] * (36 - delay)
    )
    if stereo:
        raw = [x for v in raw for x in (v, -v)]
    return base64.b64encode(wav_bytes(8000, 2 if stereo else 1, raw)).decode("ascii")


def features():
    wav = ("PCM16 WAV 原件", demo())
    pair = {
        "wav_a": ("PCM16 WAV 第一轨", demo()),
        "wav_b": ("PCM16 WAV 第二轨", demo(3)),
    }
    return [
        card(
            191,
            "首尾静音裁剪",
            "按任一声道过阈值的首尾点裁剪",
            {
                "wav": wav,
                "threshold": ("样点绝对值门槛", 120),
                "margin": ("两侧保护样点帧数", 4),
            },
            trim,
            "保留内部静音和声道顺序",
            "全段低于门限时拒绝",
        ),
        card(
            192,
            "对白避让包络",
            "按对白区间压低背景轨，重叠区域只衰减一次",
            {
                "wav": wav,
                "ranges": (
                    "对白覆盖的样点帧区间",
                    [{"start": 20, "end": 25}, {"start": 23, "end": 32}],
                ),
                "db": ("背景衰减 dB", -9),
                "ramp": ("前后过渡样点帧数", 4),
            },
            duck,
            "重叠区间合为 12 帧，叠加不重复衰减",
            "拒绝超过轨道长度的对白窗口",
        ),
        card(
            193,
            "双段无缝淡化",
            "首尾交叠并按声道生成线性互补权重",
            dict(**pair, width=("交叠样点帧数", 16)),
            crossfade,
            "总长度等于两段之和减交叠长度",
            "交叠过长或采样率不符拒绝",
        ),
        card(
            194,
            "样本峰值归一",
            "按原始峰值同比例调整左右声道",
            {"wav": wav, "peak_db": ("目标样本峰值 dBFS", -3)},
            peak,
            "输出峰值与目标偏差不超过 1 个量化单位",
            "静音与正增益上限输入拒绝",
        ),
        card(
            195,
            "单声道兼容检查",
            "测量双声道去均值相关系数，标记抵消风险",
            {"wav": ("双声道 PCM16 WAV", demo(stereo=True))},
            phase,
            "反相信号相关系数接近 −1",
            "单声道或恒定信号拒绝",
        ),
        card(
            196,
            "直流偏移消除",
            "分声道减去整段均值，溢出时拒绝导出",
            {"wav": wav},
            dc,
            "处理后平均样点误差小于 1",
            "去偏后出现满幅溢出时拒绝",
        ),
        card(
            197,
            "满幅连续区间定位",
            "按声道导出连续满幅样点的起止区间",
            {"wav": wav, "minimum": ("最少连续样点数", 3)},
            clipped,
            "定位样例连续 3 帧满幅区间",
            "拒绝非法比特深度",
        ),
        card(
            198,
            "配乐用量清单",
            "逐次统计原曲占用，重复引用计入总用量",
            {
                "fps": ("整数帧率", 24),
                "length": ("原曲帧数", 240),
                "timeline": ("成片帧数", 480),
                "allowed": ("累计上限帧数", 144),
                "uses": (
                    "时间线起点、源帧和时长",
                    [
                        {"at": 0, "source": 0, "frames": 48},
                        {"at": 240, "source": 0, "frames": 96},
                    ],
                ),
            },
            cue_sheet,
            "累计 144 帧，仍待核实许可",
            "超限或越过原曲尾界拒绝",
        ),
        card(
            199,
            "对白波形偏差核对",
            "在限定窗口用首声道归一化相关测量偏移",
            dict(
                **pair,
                start=("参考起点帧", 8),
                window=("参考窗样点数", 32),
                max_lag=("搜索半径样点数", 6),
            ),
            sync,
            "样例第二轨迟 3 个样点",
            "静音或并列候选拒绝对齐",
        ),
        card(
            200,
            "双轨母带预混",
            "按独立增益和样点偏移合并等格式音轨",
            dict(
                **pair,
                db_a=("第一轨增益 dB", -6),
                db_b=("第二轨增益 dB", -12),
                offset=("第二轨起点样点帧数", 7),
            ),
            bus,
            "保持原采样率和声道，尾部对齐较长轨",
            "混合溢出时拒绝，不静默削峰",
        ),
    ]
