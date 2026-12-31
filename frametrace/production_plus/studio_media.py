"""Bounded PCM16 excerpts and RGB(A) PNG stills, supplied inline only."""

import base64
import io
import math
import struct
import zlib

from PIL import Image, ImageChops, ImageDraw

from ..production_lab.post_audio import audio, finish, wav_bytes
from ..production_lab.post_base import csv_bytes, real, require, seq, whole
from .base import Result, Task


def test_signal():
    # A short measurement signal with a known interruption in both channels.
    samples = []
    for i in range(800):
        value = (
            0
            if 310 <= i < 430
            else round(
                7000 * math.sin(math.tau * 500 * i / 8000)
                + 1500 * math.sin(math.tau * 100 * i / 8000)
            )
        )
        samples.extend([value, value // 2])
    return base64.b64encode(wav_bytes(8000, 2, samples)).decode()


def biquad(d, notch):
    sr, ch, x = audio(d["wav"])
    hz = real(d["hz"], 1, sr * 0.49, "频率")
    q = real(d["q"], 0.1, 100, "品质因数") if notch else 1 / math.sqrt(2)
    omega = math.tau * hz / sr
    c = math.cos(omega)
    alpha = math.sin(omega) / (2 * q)
    a0 = 1 + alpha
    a1 = -2 * c
    a2 = 1 - alpha
    b0, b1 = (1, -2 * c) if notch else ((1 + c) / 2, -1 - c)
    y = [0] * len(x)
    for m in range(ch):
        x1 = x2 = y1 = y2 = 0
        for i in range(m, len(x), ch):
            sample = x[i]
            out = (b0 * (sample + x2) + b1 * x1 - a1 * y1 - a2 * y2) / a0
            x2, x1 = x1, sample
            y2, y1 = y1, out
            y[i] = round(out)
    return finish(
        "按声道应用二阶陷波" if notch else "按声道应用二阶高通",
        "notch" if notch else "highpass",
        sr,
        ch,
        y,
        hz=hz,
        q=q,
        peak_before=max(map(abs, x)),
    )


def highpass(d):
    return biquad(d, False)


def notch(d):
    return biquad(d, True)


def repair(d):
    sr, ch, x = audio(d["wav"])
    a = whole(d["start"], 1, len(x) // ch - 2)
    b = whole(d["end"], a + 1, len(x) // ch - 1)
    require(b - a <= sr // 100, "仅允许修补不超过 10 ms 的局部破损")
    for m in range(ch):
        l = x[(a - 1) * ch + m]
        r = x[b * ch + m]
        for i in range(a, b):
            x[i * ch + m] = round(l + (r - l) * (i - a + 1) / (b - a + 1))
    return finish(f"已插值修补 {b - a} 个样点帧", "repair", sr, ch, x, start=a, end=b)


def stereo(d):
    sr, ch, x = audio(d["wav"])
    require(ch == 2, "请提供立体声音频")
    k = real(d["width"], 0, 2, "侧声道倍率")
    y = []
    for l, r in zip(x[::2], x[1::2]):
        mid = (l + r) / 2
        side = k * (l - r) / 2
        y.extend([round(mid + side), round(mid - side)])
    return finish("保留中置分量并调整侧声道", "width", sr, ch, y, width=k)


def dropout(d):
    sr, ch, x = audio(d["wav"])
    limit = whole(d["threshold"], 0, 32766, "低幅阈值")
    minimum = math.ceil(real(d["ms"], 0.1, 60000) * sr / 1000)
    rows = []
    last = -1
    for i in range(len(x) // ch):
        if any(abs(x[i * ch + k]) > limit for k in range(ch)):
            if last >= 0 and i - last - 1 >= minimum:
                rows.append(
                    {
                        "start": last + 1,
                        "end": i,
                        "length_ms": 1000 * (i - last - 1) / sr,
                    }
                )
                require(len(rows) <= 10000, "候选超过一万段，请缩短输入")
            last = i
    require(last >= 0, "整段没有超过阈值的声音")
    return Result(
        f"检出 {len(rows)} 段内部低幅区间",
        {"rate": sr, "ranges": rows},
        ["自然停顿也会被检出。仅对片段内部做候选定位。"],
        {
            "holes.csv": csv_bytes(
                ["start", "end", "length_ms"], [r.values() for r in rows]
            )
        },
    )


def probe(d):
    sr, ch, x = audio(d["wav"])
    n = len(x) // ch
    frequencies = [
        real(hz, 1, sr * 0.499, "探测频率") for hz in seq(d["frequencies"], 1, 16)
    ]
    require(
        len(x) * len(frequencies) <= 5000000 and n >= 16,
        "需至少 16 帧且探测点乘样点数不超过五百万",
    )
    require(len(set(frequencies)) == len(frequencies), "探测频率不能重复")
    rows = []
    window = [0.5 - 0.5 * math.cos(math.tau * i / n) for i in range(n)]
    for hz in frequencies:
        w = math.tau * hz / sr
        coeff = 2 * math.cos(w)
        for m in range(ch):
            a = b = 0
            for i in range(n):
                a, b = x[i * ch + m] * window[i] + coeff * a - b, a
            amp = 4 * math.hypot(a - b * math.cos(w), b * math.sin(w)) / n
            rows.append(
                {
                    "hz": hz,
                    "channel": m + 1,
                    "peak": amp,
                    "dbfs": 20 * math.log10(amp / 32768) if amp else None,
                }
            )
    return Result(
        f"检查 {len(frequencies)} 个频点，频率间隔参考 {sr / n:g} Hz",
        {"rows": rows, "bin_hz": sr / n},
        ["Hann 加窗单频幅值估计，临近频率可能泄漏。"],
        {"spectrum.csv": csv_bytes(rows[0].keys(), [r.values() for r in rows])},
    )


def png_bytes(im):
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def swatch(shift=0, alpha=False):
    im = Image.new("RGBA", (240, 120), (0, 255, 0, 0 if alpha else 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((15 + shift, 30, 130 + shift, 89), fill=(10, 58, 135, 255))
    draw.ellipse((130, 20, 209, 99), fill=(255, 169, 27, 165 if alpha else 255))
    return base64.b64encode(png_bytes(im)).decode()


def png(s):
    require(isinstance(s, str) and 60 < len(s) <= 2097152, "请上传小幅 PNG")
    try:
        raw = base64.b64decode(s, validate=True)
    except ValueError as exc:
        raise ValueError("PNG 编码异常") from exc
    require(raw[:8] == b"\x89PNG\r\n\x1a\n", "仅支持 PNG")
    # Verify bounds and discard ancillary chunks before Pillow sees compressed metadata.
    i = 8
    seen = 0
    buf = bytearray(raw[:8])
    count = 0
    while i < len(raw):
        count += 1
        require(i + 12 <= len(raw) and count <= 2048, "无效的 PNG 块")
        length, tag = struct.unpack_from(">I4s", raw, i)
        end = i + 12 + length
        require(
            end <= len(raw)
            and zlib.crc32(raw[i + 4 : end - 4])
            == int.from_bytes(raw[end - 4 : end], "big"),
            "PNG 数据损坏",
        )
        if i == 8:
            require(tag == b"IHDR" and length == 13, "PNG 缺少文件头")
            w, h, bits, mode = struct.unpack_from(">IIBB", raw, i + 8)
            require(
                bits == 8
                and mode in (2, 6)
                and 1 <= w <= 4096
                and 1 <= h <= 4096
                and w * h <= 2304000,
                "需 8 位 RGB 或 RGBA，最长边 4096，总计不超过 230.4 万像素",
            )
        elif tag == b"IDAT":
            seen += 1
        elif tag == b"IEND":
            require(seen and length == 0 and end == len(raw), "PNG 结束位置异常")
        elif tag != b"PLTE":
            require(
                tag[:1].islower() and tag not in (b"acTL", b"tRNS"),
                "不支持动画、调色透明或未知关键块",
            )
        if tag in (b"IHDR", b"IDAT", b"IEND"):
            buf.extend(raw[i:end])
        i = end
    require(tag == b"IEND", "PNG 未结束")
    try:
        with Image.open(io.BytesIO(buf), formats=["PNG"]) as im:
            return im.convert("RGBA")
    except (OSError, ValueError, SyntaxError, struct.error) as exc:
        raise ValueError("PNG 像素解码失败") from exc


def key(d):
    im = png(d["png"])
    target = [whole(x, 0, 255) for x in seq(d["rgb"], 3, 3)]
    low = whole(d["inside"], 0, 254)
    high = whole(d["outside"], low + 1, 255)
    r, g, b, a = im.split()
    distances = [
        c.point([abs(i - color) for i in range(256)])
        for c, color in zip((r, g, b), target)
    ]
    dist = ImageChops.lighter(ImageChops.lighter(*distances[:2]), distances[2])
    scale = dist.point(
        [min(255, max(0, round((i - low) * 255 / (high - low)))) for i in range(256)]
    )
    matte = ImageChops.multiply(scale, a)
    count = ImageChops.subtract(a, matte).histogram()[0]
    removed = im.width * im.height - count
    im.putalpha(matte)
    return Result(
        f"{removed} 个像素降低不透明度",
        {"affected": removed, "transparent": matte.histogram()[0]},
        ["使用 RGB 最大通道差，不处理边缘溢色。"],
        {"key.png": png_bytes(im)},
    )


def compare(d):
    a, b = png(d["png_a"]), png(d["png_b"])
    require(a.size == b.size, "两张图的像素尺寸必须一致")
    level = whole(d["threshold"], 0, 254)
    r, g, b, alpha = ImageChops.difference(a, b).split()
    delta = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, alpha))
    mask = delta.point([255 if i > level else 0 for i in range(256)])
    n = mask.histogram()[255]
    region = mask.getbbox()
    return Result(
        f"{n} 个像素的通道差大于 {level}",
        {
            "count": n,
            "fraction": n / (a.width * a.height),
            "bounds": list(region) if region else None,
            "peak": delta.getextrema()[1],
        },
        ["包括透明像素下的 RGB 通道。"],
        {"changes.png": png_bytes(mask)},
    )


def alpha(d):
    im = png(d["png"])
    a = im.getchannel("A")
    levels = a.histogram()
    require(levels[-1] != im.width * im.height, "未发现透明或半透明像素")
    tile = whole(d["tile"], 4, 256)
    grid = Image.new("RGB", im.size, "#24354C")
    draw = ImageDraw.Draw(grid)
    for y in range(0, im.height, tile):
        for x in range((y // tile % 2) * tile, im.width, 2 * tile):
            draw.rectangle((x, y, x + tile - 1, y + tile - 1), fill="#EBEFF7")
    grid.paste(im, mask=a)
    return Result(
        "已导出透明度蒙版和棋盘格合成",
        {"transparent": levels[0], "partial": sum(levels[1:-1]), "opaque": levels[-1]},
        files={"proof.png": png_bytes(grid), "alpha.png": png_bytes(a)},
    )


def safe_area(d):
    im = png(d["png"])
    margin = real(d["percent"], 0, 45)
    threshold = whole(d["threshold"], 1, 255)
    x, y = [math.ceil(v * margin / 100) for v in im.size]
    w, h = im.size
    require(2 * x < w and 2 * y < h, "边距大于可用范围")
    mask = im.getchannel("A").point([255 if i >= threshold else 0 for i in range(256)])
    bounds = mask.getbbox()
    require(bounds, "没有达到不透明度门槛的像素")
    mask.paste(0, (x, y, w - x, h - y))
    n = mask.histogram()[255]
    im.paste((255, 70, 84, 255), mask=mask)
    ImageDraw.Draw(im).rectangle((x, y, w - x - 1, h - y - 1), outline="#33FFDD")
    return Result(
        f"保护框外检出 {n} 个可见像素",
        {"outside": n, "box": [x, y, w - x, h - y], "bounds": list(bounds)},
        ["红色区域越界，绿色框标示内边界。"] if n else [],
        {"safe.png": png_bytes(im)},
    )


WAV = ("PCM16 WAV 短片段", test_signal())
PNG = ("8 位 RGB 或 RGBA PNG", swatch())
ALPHA = ("带透明背景的 RGBA PNG", swatch(alpha=True))


def features():
    return [
        Task(
            341,
            "对白低频清理",
            "按声道应用二阶巴特沃斯高通，保留原采样率",
            {"wav": WAV, "hz": ("截止频率 Hz", 250)},
            highpass,
            "压低 100 Hz 测试分量，保留 500 Hz 分量",
            "拒绝接近或超过奈奎斯特频率的设置",
        ),
        Task(
            342,
            "窄带干扰陷波",
            "指定中心频率与品质因数，去除窄带持续干扰",
            {"wav": WAV, "hz": ("中心频率 Hz", 500), "q": ("品质因数", 5)},
            notch,
            "500 Hz 稳态幅度显著下降",
            "拒绝非正品质因数",
        ),
        Task(
            343,
            "样点破损修补",
            "逐声道按破损区两侧完好样点线性插值，保持片长",
            {
                "wav": WAV,
                "start": ("损坏首样点帧", 44),
                "end": ("损坏结束样点帧，不含", 47),
            },
            repair,
            "仅重建 44 至 46 三个样点帧",
            "拒绝缺少完好边界或超过 10 ms",
        ),
        Task(
            344,
            "立体声宽度调整",
            "分解中侧声道后调整侧声道倍率，重建左右声道",
            {"wav": WAV, "width": ("0 为合并，1 为原宽度", 0.5)},
            stereo,
            "左右差值约减半，中置不变",
            "拒绝单声道和溢出",
        ),
        Task(
            345,
            "录音内部断音定位",
            "按所有声道共同低幅的时长列出内部疑似断音，忽略首尾",
            {
                "wav": WAV,
                "threshold": ("阈值，PCM 绝对样值", 0),
                "ms": ("最短时长 ms", 10),
            },
            dropout,
            "检测到 310 至 430 的内部静音",
            "拒绝整段静音",
        ),
        Task(
            346,
            "指定频点电平",
            "用 Hann 窗和 Goertzel 递推逐声道估算单频幅度",
            {"wav": WAV, "frequencies": ("目标频率 Hz", [100, 500, 1000])},
            probe,
            "第一声道 500 Hz 分量强于第二声道",
            "拒绝重复或超带宽频点",
        ),
        Task(
            347,
            "单帧软色键",
            "按 RGB 最大通道差平滑生成透明度，保留已有半透明度约束",
            {
                "png": PNG,
                "rgb": ("背景色 RGB", [0, 255, 0]),
                "inside": ("完全抠除差值", 10),
                "outside": ("完全保留差值", 60),
            },
            key,
            "绿底成为透明，前景颜色不变",
            "拒绝内阈值不小于外阈值",
        ),
        Task(
            348,
            "帧间差异蒙版",
            "比较等尺寸 PNG 的 RGBA 通道，输出变化掩膜及最小包围框",
            {
                "png_a": PNG,
                "png_b": ("第二张 PNG", swatch(8)),
                "threshold": ("通道容差", 5),
            },
            compare,
            "仅移动色块边缘被标记",
            "拒绝尺寸不等",
        ),
        Task(
            349,
            "透明边缘验片",
            "提取 Alpha 灰度图，并在双色棋盘格上检视半透明边缘",
            {"png": ALPHA, "tile": ("棋盘格边长 px", 12)},
            alpha,
            "返回独立灰度蒙版和 RGB 检查图",
            "拒绝完全不透明图像",
        ),
        Task(
            350,
            "图层安全框检查",
            "按可见像素逐点检查四边留白，标红越界区域",
            {
                "png": ALPHA,
                "percent": ("各边保护宽度百分比", 10),
                "threshold": ("最小可见 Alpha", 32),
            },
            safe_area,
            "保护区外检出左侧 540 个像素",
            "拒绝空图层和无效保护区",
        ),
    ]
