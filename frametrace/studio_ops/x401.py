"""Curve-aware compositor. Cache immutable decoded looks separately from transition handles and sound."""

from .n063 import *
from .v402 import cues as read_cues
from .n046 import CHANNELS, curve, timing
from .n049 import identity, THEME
from .n047 import current
from ..media import _font
from ..cinema_ink import draw_ink
from PIL import Image, ImageDraw, ImageEnhance, __version__ as PIL_VERSION
from array import array
import subprocess
from contextlib import contextmanager

SPEC = spec(
    "曲线合成与跨镜预览",
    "读取已写入的四轨时间线。支持变焦、构图、亮度、旁白、跨镜手柄。原片若有烧录字幕也会参与构图。新讲义仅生成静音示意卡。",
    text("timeline", "指定时间线指纹，留空使用最新", ""),
    option("size", "画幅", "640", "1280", "1920"),
    option("audio", "音轨", "原声", "已定剪补录", "逐句选录"),
    text("mix", "预期选录母带摘要（留空读取最新）"),
    toggle("cold", "强制重建所有中间片段"),
    toggle("strict", "阻止截断、叠音、削波"),
    kind="film",
)


def plan(ctx, token):
    base = latest(ctx, "n045")
    alternate = (ctx.latest("n046") or {}).get("data", {})
    mode = (
        "最新编辑"
        if alternate.get("document", {}).get("base") == base["sha256"]
        else "原草剪"
    )
    doc = copy.deepcopy(current(ctx, mode))
    sig = fingerprint(doc)
    need(not token or token == sig, "剪辑已变化，请重新载入后重试")
    for c in doc["cuts"]:
        c.setdefault("keys", {})
        c.setdefault("transition", {"kind": "硬切", "frames": 0})
    timing(doc)
    need(doc["frames"] <= 24 * 1800, "一次合成最多 30 分钟")
    return doc, sig


@contextmanager
def encoder(path, w, lossless):
    fmt = (
        ["-c:v", "libx264rgb", "-crf", "0"]
        if lossless
        else [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "15",
            "-colorspace",
            "bt709",
            "-vf",
            "scale=out_color_matrix=bt709",
        ]
    )
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{w * 9 // 16}",
        "-r",
        "24",
        "-i",
        "pipe:0",
        "-an",
        *fmt,
        "-preset",
        "veryfast",
        "-threads",
        "2",
        str(path),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as p:
        try:
            yield lambda im: p.stdin.write(im.tobytes())
            p.stdin.close()
            need(p.wait(timeout=120) == 0, "画面编码失败")
        finally:
            if p.poll() is None:
                p.kill()


def decode(src, a, n, w):
    h = w * 9 // 16
    size = w * h * 3
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-ss",
        str(a / 24),
        "-i",
        str(src),
        "-frames:v",
        str(n),
        "-vf",
        f"scale={w}:{h}:flags=lanczos",
        "-an",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        try:
            for _ in range(n):
                buf = p.stdout.read(size)
                need(len(buf) == size, "片段提前结束")
                yield Image.frombytes("RGB", (w, h), buf)
            need(p.wait(timeout=30) == 0, "画面解码失败")
        finally:
            if p.poll() is None:
                p.kill()


def card(c, w):
    im = Image.new("RGB", (w, w * 9 // 16), THEME["bg"])
    text = c["shot"]["text"]
    draw = ImageDraw.Draw(im)
    draw.text(
        (w * 0.07, w * 0.07),
        "STORYBOARD   /   " + c["id"] + "   ·   待核讲义",
        THEME["accent"],
        _font(round(w * 0.024), True),
    )
    for row, k in enumerate(range(0, min(80, len(text)), 20)):
        draw.text(
            (w * 0.07, w * (0.17 + row * 0.07)),
            text[k : k + 20],
            THEME["fg"],
            _font(round(w * 0.037)),
        )
    return im


def transform(im, keys, t):
    def at(k):
        return curve(keys.get(k), t, CHANNELS[k][-1])

    z = at("zoom")
    if z > 1:
        w, h = im.size
        x = (w - w / z) * at("panX")
        y = (h - h / z) * at("panY")
        im = im.resize(
            (w, h),
            Image.Resampling.BICUBIC,
            (x, y, min(w, x + w / z), min(h, y + h / z)),
        )
    light = at("light")
    return im if light == 1 else ImageEnhance.Brightness(im).enhance(light)


def composite(a, b, kind, u):
    w, h = a.size
    if kind == "叠化":
        return Image.blend(a, b, u)
    if kind == "推移":
        r = Image.new("RGB", a.size)
        k = round(w * u)
        r.paste(a, (-k, 0))
        r.paste(b, (w - k, 0))
        return r
    if kind == "淡黑":
        return ImageEnhance.Brightness(a if u < 0.5 else b).enhance(abs(1 - 2 * u))
    if kind == "圆形揭示":
        mask = Image.new("L", a.size)
        radius = math.hypot(w, h) * u / 2
        ImageDraw.Draw(mask).ellipse(
            (w / 2 - radius, h / 2 - radius, w / 2 + radius, h / 2 + radius), fill=255
        )
    else:
        need(kind == "柔边擦除", "未知转场")
        mask = Image.frombytes(
            "L",
            (w, 1),
            bytes(
                max(0, min(255, round(255 * (u * 1.14 - j / w) / 0.14)))
                for j in range(w)
            ),
        ).resize((w, h))
    return Image.composite(b, a, mask)


def render_segments(ctx, doc, w, src, regions, cold, estimate=False):
    engine = [
        checked(["ffmpeg", "-version"]).splitlines()[0].decode(),
        PIL_VERSION,
        "rgb-2",
        w,
    ]
    src_hash = identity(THEME) if not src else ctx.report["sha256"]
    old = {} if cold else (ctx.latest("x401") or {}).get("data", {}).get("cache", {})
    jobs = []
    cache = {}
    for c in doc["cuts"]:
        key = c["source"]
        a = regions[key]["start_frame"] + c["offset"] if src else 0
        n = c["frames"]
        need(not src or a + n <= regions[key]["end_frame"], "越过素材边界")
        picture = {k: v for k, v in c["keys"].items() if k != "gain"}
        sig = fingerprint(
            [
                src_hash,
                engine,
                a,
                n,
                picture,
                c.get("ink", []),
                None if src else [c["id"], c["shot"]["text"]],
            ]
        )
        name = "layer-" + sig + ".mp4"
        path = ctx.out / name
        state = "同批复用"
        if sig not in cache:
            if sig in old:
                try:
                    previous = ctx.file("x401", name)
                    if digest(previous) == old[sig]:
                        if not estimate:
                            shutil.copyfile(previous, path)
                        cache[sig] = old[sig]
                        state = "缓存命中"
                except (OSError, ValueError):
                    pass
            if sig not in cache and estimate:
                state = "重建"
                cache[sig] = None
            elif sig not in cache:
                state = "重建"
                frames = decode(src, a, n, w) if src else [card(c, w)] * n
                with encoder(path, w, True) as write:
                    for t, im in enumerate(frames):
                        write(draw_ink(transform(im, picture, t), c.get("ink", []), t))
                verify(path, n, w)
                cache[sig] = digest(path)
        jobs.append(
            dict(
                id=c["id"],
                start=c["program"],
                frames=n,
                source=a,
                signature=sig,
                state=state,
                transition=c["transition"],
            )
        )
    return jobs, cache


def video(ctx, path, jobs, w):
    pending = []
    previous = None
    with encoder(path, w, False) as write:
        for j in jobs:
            start = len(pending)
            nxt = []
            src = ctx.out / ("layer-" + j["signature"] + ".mp4")
            for i, im in enumerate(decode(src, 0, j["frames"], w)):
                if i < start:
                    write(composite(pending[i], im, previous, (i + 1) / (start + 1)))
                elif i >= j["frames"] - j["transition"]["frames"]:
                    nxt.append(im)
                else:
                    write(im)
            previous = j["transition"]["kind"]
            pending = nxt
    need(not pending, "尾镜仍有手柄")


def sound(doc, jobs, pcm, lines):
    target = array("h")
    clips = 0
    warnings = []
    cues = []
    for c, j in zip(doc["cuts"], jobs):
        n = j["frames"]
        a = j["source"]
        start = j["start"]
        incoming, outgoing = c["handles"]
        gain = c["keys"].get("gain")
        data = (
            array("h", pcm[a * 4000 : (a + n) * 4000])
            if pcm
            else array("h", [0]) * n * 2000
        )
        need(len(data) == n * 2000, "母带样点不足")
        if gain or incoming:
            for i in range(n):
                u = curve(gain, i, 1)
                v = curve(gain, i + 1, 1)
                if i >= incoming and u == v == 1:
                    continue
                for k in range(2000):
                    idx = i * 2000 + k
                    x = data[idx] * (u + (v - u) * k / 2000)
                    if i < incoming:
                        f = (idx + 0.5) / (incoming * 2000)
                        x = x * f + target[start * 2000 + idx] * (1 - f)
                    y = round(x)
                    if y < -32768 or y > 32767:
                        clips += 1
                    data[idx] = max(-32768, min(32767, y))
        del target[start * 2000 :]
        target.extend(data)
        relevant = [r for r in lines if r["start"] < a + n and r["end"] > a]
        if not pcm:
            relevant = [dict(start=0, end=n, label=c["shot"]["text"])]
        for r in relevant:
            begin, end = r["start"] - a, r["end"] - a
            if pcm and (begin < incoming or end > n - outgoing):
                warnings.append(c["id"] + " · 切点或转场覆盖旁白 " + r["id"])
            x = max(begin, incoming // 2)
            y = min(end, n - outgoing + outgoing // 2)
            if x < y:
                cues.append((start + x, start + y, r["label"]))
    if clips:
        warnings.append(f"增益导致 {clips} 个样点削波")
    srt = "".join(
        f"{i}\n{clock(x)} --> {clock(y)}\n{line}\n\n"
        for i, (x, y, line) in enumerate(cues, 1)
    )
    need(len(target) == doc["programFrames"] * 2000, "音画时长不符")
    return target.tobytes(), srt, warnings


def run(ctx, d):
    doc, sig = plan(ctx, d["timeline"])
    need(d["size"] in ("640", "1280", "1920"), "选择有效画幅")
    w = int(d["size"])
    src = pcm = until = None
    mix = None
    regions = {}
    lines = []
    if not doc["independent"]:
        src = source(ctx)
        regions = {s["id"]: s for s in report(ctx)["shots"]}
        lines = manifest(ctx)
        p, until = audio_path(ctx, d["audio"])
        mix = digest(p)
        need(not d.get("mix") or mix == d["mix"], "选录已更新，请重新读取并核对试听")
        with wave.open(str(p)) as f:
            need(
                (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 48000)
                and f.getnframes() <= 1800 * 48000,
                "需半小时内 48k 单声道母带",
            )
            pcm = f.readframes(f.getnframes())
    else:
        need(d["audio"] == "原声", "静音示意卡不使用补录")
    jobs, cache = render_segments(ctx, doc, w, src, regions, d["cold"])
    samples, subtitle, warnings = sound(doc, jobs, pcm, lines)
    if d["strict"] and warnings:
        raise ValueError("暂停合成 · " + " / ".join(warnings[:4]))
    if not src:
        warnings.append("静音示意卡，原文尚未复核")
    track = ctx.out / "program.wav"
    save(track, samples)
    (ctx.out / "program.srt").write_text(subtitle)
    path = ctx.out / "program.mp4"
    with tempfile.TemporaryDirectory(dir=ctx.out) as tmp:
        temp = Path(tmp) / "frames.mp4"
        video(ctx, temp, jobs, w)
        ff(
            "-i",
            temp,
            "-i",
            track,
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            path,
        )
    n = doc["programFrames"]
    probe = verify(path, n, w)
    review = (
        [dict(start=a, end=b, text=label) for a, b, label in read_cues(subtitle, n)]
        if subtitle
        else []
    )
    dump(
        ctx,
        "program.json",
        dict(
            timeline=sig,
            document=doc,
            nodes=jobs,
            probe=probe,
            warnings=warnings,
            mix=mix,
            audio=d["audio"],
        ),
    )
    return result(
        f"{n} 帧 · 复用 {sum(j['state'] != '重建' for j in jobs)}/{len(jobs)} 镜 · 48 kHz",
        [
            {
                "镜头": j["id"],
                "成片帧": j["start"],
                "转场": j["transition"]["kind"],
                "中间片": j["state"],
            }
            for j in jobs
        ],
        warnings,
        timeline=sig,
        frames=n,
        cache=cache,
        sha256=digest(path),
        until=until,
        nodes=jobs,
        probe=probe,
        independent=doc["independent"],
        audio=d["audio"],
        mix=mix,
        review=review,
    )
