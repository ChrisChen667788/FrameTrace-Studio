"""Local PCM and RGBA frame edits. All inputs are inline and size checked."""

import base64
import math

from PIL import Image, ImageDraw

from ..production_lab.post_audio import audio, dual, finish, wav_bytes
from ..production_lab.post_base import csv_bytes, real, require, seq, whole
from ..production_plus.studio_media import png, png_bytes, swatch, test_signal
from .base import Result, Task


def compress(d):
    sr, ch, x = audio(d["wav"])
    require(ch == 1, "请提供单声道 PCM")
    limit = whole(d["threshold"], 1, 32767)
    ratio = real(d["ratio"], 1, 100)
    y = []
    for value in x:
        mag = abs(value)
        out = mag if mag <= limit else limit * (mag / limit) ** (1 / ratio)
        y.append(round(math.copysign(out, value)))
    return finish(
        "按瞬时样点的分贝比例压缩超限部分",
        "compressed",
        sr,
        ch,
        y,
        peak_in=max(map(abs, x)),
        threshold=limit,
        ratio=ratio,
    )


def gate(d):
    sr, ch, x = audio(d["wav"])
    window = whole(d["block"], 1, len(x) // ch)
    limit = real(d["rms"], 1, 32767)
    gain = real(d["remain"], 0, 1)
    muted = 0
    for i in range(0, len(x), window * ch):
        block = x[i : i + window * ch]
        rms = math.sqrt(math.sumprod(block, block) / len(block))
        if rms < limit:
            muted += 1
            for j, v in enumerate(block):
                x[i + j] = round(v * gain)
    return finish(
        f"衰减 {muted} 个低均方根块", "quiet", sr, ch, x, reduced_blocks=muted
    )


def patch(d):
    sr, ch, x, insert = dual(d)
    start = whole(d["start"], 0, len(x) // ch - 1)
    stop = whole(d["stop"], start + 1, len(x) // ch)
    source = whole(d["source"], 0, len(insert) // ch - (stop - start))
    x[start * ch : stop * ch] = insert[source * ch : (source + stop - start) * ch]
    return finish(
        f"等长替换 {stop - start} 个样点帧", "patch", sr, ch, x, replaced=stop - start
    )


def channels(d):
    sr, ch, x = audio(d["wav"])
    require(ch == 2, "需要双声道原件")
    return Result(
        "原样分离左右声道",
        {"frames": len(x) // 2, "rate": sr},
        files={
            "left.wav": wav_bytes(sr, 1, x[::2]),
            "right.wav": wav_bytes(sr, 1, x[1::2]),
        },
    )


def edge(d):
    sr, ch, x = audio(d["wav"])
    n = len(x) // ch
    lead = whole(d["lead"], 2, n)
    tail = whole(d["tail"], 2, n)
    require(lead + tail <= n, "淡入淡出重叠")
    for start, width, sign in [(0, lead, -1), (n - tail, tail, 1)]:
        for i in range(width):
            gain = (1 + sign * math.cos(math.pi * i / (width - 1))) / 2
            for c in range(ch):
                p = (start + i) * ch + c
                x[p] = round(x[p] * gain)
    return finish(
        f"余弦淡入 {lead} 帧，淡出 {tail} 帧",
        "fade",
        sr,
        ch,
        x,
        untouched=n - lead - tail,
    )


def rendered(label, name, image, **info):
    return Result(
        label,
        {"width": image.width, "height": image.height, **info},
        files={name + ".png": png_bytes(image)},
    )


def redact(d):
    im = png(d["png"])
    draw = ImageDraw.Draw(im)
    for box in seq(d["rects"], 1, 100):
        x, y, w, h = [whole(v, 0, 4096) for v in seq(box, 4, 4)]
        require(
            w > 0 and h > 0 and x + w <= im.width and y + h <= im.height,
            "请核对遮盖范围",
        )
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=(15, 24, 38, 255))
    return rendered(
        "已用不透明色覆盖指定矩形，需人工逐区核对",
        "masked",
        im,
        regions=len(d["rects"]),
    )


def compose(d):
    base = png(d["png_a"])
    overlay = png(d["png_b"])
    x, y = [whole(v, -4096, 4096) for v in seq(d["offset"], 2, 2)]
    require(
        -overlay.width < x < base.width and -overlay.height < y < base.height,
        "前景完全在画面外",
    )
    base.alpha_composite(overlay, (x, y))
    return rendered("按直通透明度在编码色值上合成", "overlay", base, offset=[x, y])


def fit(d):
    im = png(d["png"])
    w, h = [whole(x, 1, 4096) for x in seq(d["size"], 2, 2)]
    require(w * h <= 2304000, "输出总像素过多")
    k = min(w / im.width, h / im.height)
    image = im.resize(
        (max(1, round(im.width * k)), max(1, round(im.height * k))),
        resample=Image.Resampling.LANCZOS,
    )
    out = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    x, y = (w - image.width) // 2, (h - image.height) // 2
    out.alpha_composite(image, (x, y))
    return rendered(
        "保留全图并居中补黑", "padded", out, rect=[x, y, image.width, image.height]
    )


def histogram(d):
    im = png(d["png"])
    lo = whole(d["low"], 0, 254)
    hi = whole(d["high"], lo + 1, 255)
    mask = im.getchannel("A").point([0] * 255 + [255])
    counts = im.convert("RGB").histogram(mask)
    sums = [counts[i : i + 256] for i in (0, 256, 512)]
    total = sum(sums[0])
    require(total, "没有全不透明像素")
    levels = [
        {"dark": sum(channel[:lo]), "bright": sum(channel[hi + 1 :])}
        for channel in sums
    ]
    return Result(
        f"统计 {total} 个全不透明像素的通道分布",
        {"pixels": total, "rgb": levels},
        ["仅按输入的 RGB 码值检查，不能代替广播色域验收。"],
        {
            "levels.csv": csv_bytes(
                ["value", "R", "G", "B"],
                [[i, r, g, b] for i, (r, g, b) in enumerate(zip(*sums, strict=True))],
            )
        },
    )


def wipe(d):
    a, b = png(d["png_a"]), png(d["png_b"])
    require(a.size == b.size and a.width >= 2, "要求同尺寸且宽度至少两像素")
    x = whole(d["split"], 1, a.width - 1)
    a.paste(b.crop((x, 0, a.width, a.height)), (x, 0))
    return rendered(f"第 {x} 列起采用 B 版", "wipe", a, split=x)


def features():
    rate, _, stereo = audio(test_signal())
    mono = base64.b64encode(wav_bytes(rate, 1, stereo[::2])).decode()
    pcm = ("单声道 PCM16 WAV", mono)
    pair = ("立体声 PCM16 WAV", test_signal())
    plate = ("底图 PNG", swatch())
    return [
        Task(
            491,
            "单声道峰值压缩",
            "按样点门槛与分贝压缩比处理短录音，瞬时起落",
            {"wav": pcm, "threshold": ("样点门槛", 4000), "ratio": ("压缩比", 3)},
            compress,
            "峰值降低且保留低于门槛的样点",
            "压缩比小于 1 拒绝",
        ),
        Task(
            492,
            "分块底噪衰减",
            "在低于 RMS 阈值的块上等比压低所有声道",
            {
                "wav": pair,
                "block": ("每块样点帧", 40),
                "rms": ("均方根门槛", 100),
                "remain": ("保留系数", 0.1),
            },
            gate,
            "两块全静音区触发衰减",
            "保留系数超一拒绝",
        ),
        Task(
            493,
            "补录样点回贴",
            "将第二段录音的指定区间逐样点写入第一段，保持原轨时长",
            {
                "wav_a": pcm,
                "wav_b": ("补录 PCM16 WAV", mono),
                "start": ("母轨起帧", 320),
                "stop": ("母轨止帧，不含", 400),
                "source": ("补录起帧", 0),
            },
            patch,
            "替换 80 帧并保留 800 帧总长",
            "补录长度不足拒绝",
        ),
        Task(
            494,
            "分轨抽取左右原音",
            "把双话筒立体声录音无增益拆成两份单声道 WAV",
            {"wav": pair},
            channels,
            "各 800 帧可交织还原输入",
            "单声道拒绝",
        ),
        Task(
            495,
            "对白两端防爆音",
            "对首尾应用半余弦增益曲线，首尾样点归零",
            {"wav": pcm, "lead": ("淡入样点帧", 64), "tail": ("淡出样点帧", 80)},
            edge,
            "中段 656 帧不改",
            "窗口交叠拒绝",
        ),
        Task(
            496,
            "画面敏感区实色覆盖",
            "将标注区域连同透明度一起覆盖，不写入源图元数据",
            {"png": plate, "rects": ("左上坐标、宽、高像素", [[10, 30, 90, 55]])},
            redact,
            "指定区间全不透明，右边界不含",
            "局部越界拒绝",
        ),
        Task(
            497,
            "单帧偏移叠层",
            "按偏移和透明度叠放前景，裁掉越界部分",
            {
                "png_a": plate,
                "png_b": ("前景 PNG", swatch(12, True)),
                "offset": ("左上偏移 px", [24, 18]),
            },
            compose,
            "前景之外的背景不变",
            "完全越界拒绝",
        ),
        Task(
            498,
            "等比补黑适配",
            "居中保留整张画面并输出指定分辨率的黑底 PNG",
            {"png": plate, "size": ("输出宽高 px", [320, 180])},
            fit,
            "有效图像 320 × 160，上下各留 10 px",
            "超像素预算拒绝",
        ),
        Task(
            499,
            "逐通道码值分布",
            "导出 256 档 RGB 直方图和超界数，不计半透明像素",
            {"png": plate, "low": ("低位边界", 16), "high": ("高位边界", 235)},
            histogram,
            "三个通道各计 28800 个像素",
            "上下界倒置拒绝",
        ),
        Task(
            500,
            "审片中缝对照",
            "在全分辨率图中保留左侧旧版和右侧新版",
            {
                "png_a": plate,
                "png_b": ("新版 PNG", swatch(24)),
                "split": ("新版起始列", 100),
            },
            wipe,
            "前 100 列原样保留，后 140 列改用新版",
            "切点在边界拒绝",
        ),
    ]
