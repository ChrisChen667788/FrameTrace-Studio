"""Offline, frame-addressed media compiler. Public API: render(project, out, cache).

Only local, application-approved paths belong in the background field.
The compiler never executes project code. All text is data, not shell syntax.
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import os
import platform
import re
import shutil
import subprocess as sp
import tempfile
import wave
from contextvars import ContextVar
from functools import lru_cache
from io import BytesIO
from itertools import pairwise
from pathlib import Path

import PIL
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT, FPS, RATE = 1280, 720, 24, 48000
FRAME_BYTES = RATE // FPS * 2  # mono, signed 16-bit PCM
# Each template reserves the upper information lane and a separate caption lane.
DIAGRAM = (590, 122, 1220, 546)
TEXT = (60, 122, 554, 546)
CAPTION = (60, 566, 1220, 676)
PALETTES = {
    "graphite": (
        "#0C1821",
        "#EFF5F7",
        "#A6B8C5",
        "#83EBD4",
        "#263C49",
        "#112634",
        "#FFAC6A",
        "#79C0FF",
    ),
    "paper": (
        "#F6F4ED",
        "#132531",
        "#506271",
        "#006C5F",
        "#CBD6D5",
        "#E9EDE9",
        "#B3510D",
        "#1065A4",
    ),
}
FF = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
ENGINE = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _run(args, data=None, timeout=120):
    p = sp.run(args, input=data, capture_output=True, check=False, timeout=timeout)
    if p.returncode:
        raise RuntimeError(
            f"{args[0]} failed: {p.stderr.decode('utf-8', 'replace')[-420:]}"
        )
    return p.stdout


def _hash(p):
    with Path(p).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _key(*items):
    raw = json.dumps(
        items, ensure_ascii=False, sort_keys=True, allow_nan=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _fonts():
    common = os.getenv("FRAMETRACE_FONT", "")
    for face, idx, bold, bi in [
        (common, 0, common, 0),
        (
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            0,
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            2,
        ),
        (
            "/System/Library/Fonts/STHeiti Light.ttc",
            1,
            "/System/Library/Fonts/STHeiti Medium.ttc",
            1,
        ),
        (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            2,
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            2,
        ),
        ("C:/Windows/Fonts/msyh.ttc", 0, "C:/Windows/Fonts/msyhbd.ttc", 0),
    ]:
        if Path(face).is_file():
            if not Path(bold).is_file():
                bold, bi = face, idx
            return ((face, idx), (bold, bi))
    raise ValueError(
        "未找到本机中文字体。请用 FRAMETRACE_FONT 指向可用的中文字体文件。"
    )


_render_font = ContextVar("render_font", default=None)


@lru_cache(maxsize=128)
def _preview_font(path, index, size, revision):
    return ImageFont.truetype(path, size, index=index)


def _font(size, bold=False):
    active = _render_font.get()
    if active is not None:
        return active(size, bool(bold))
    # Workshop previews can run without a movie render context.
    path, index = _fonts()[bool(bold)]
    st = os.stat(path)
    revision = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return _preview_font(path, index, size, revision)


def _snapshot_faces():
    # Hash and rasterize the exact same bytes, even if a font is replaced
    # between two shots. A regular/bold collection only needs one read.
    sources = _fonts()
    buffers = {p: Path(p).read_bytes() for p in dict.fromkeys(p for p, _ in sources)}
    digests = {p: hashlib.sha256(raw).hexdigest() for p, raw in buffers.items()}

    @lru_cache(maxsize=128)
    def face(size, bold):
        path, index = sources[bold]
        return ImageFont.truetype(BytesIO(buffers[path]), size, index=index)

    return face, [(digests[p], idx) for p, idx in sources]


def _fit(text, width, height, start, stop=16, bold=False):
    """Bound every glyph by the safe rectangle. Never ellipsize a technical claim."""
    for size in range(start, stop - 1, -2):
        f = _font(size, bold)
        rows, line = [], ""
        spacing = round(size * 1.42)
        for token in re.findall(
            r"[0-9.]+\s*(?:°C|kW/K|kW|K)|[a-zA-Z0-9.°/%_+-]+|.", text
        ):
            for piece in [token] if f.getlength(token) <= width - 5 else list(token):
                if f.getlength(line + piece) > width - 5:
                    # Prefer clause boundaries, avoid a leading closing mark.
                    points = [m.end() for m in re.finditer(r"[。，；！？;!?、,]", line)]
                    if points and f.getlength(line[: points[-1]]) > width * 0.45:
                        rows.append(line[: points[-1]].rstrip())
                        line = line[points[-1] :].lstrip()
                    elif piece in "。，；！？、,;!?)）】" and len(line) > 1:
                        rows.append(line[:-1].rstrip())
                        line = line[-1]
                if f.getlength(line + piece) > width - 5:
                    rows.append(line.rstrip())
                    line = ""
                line = (line + piece) if line else piece.lstrip()
        if line:
            rows.append(line)
        if rows and (len(rows) - 1) * spacing + size * 1.15 <= height:
            return f, rows, spacing
    raise ValueError("技术文字超出安全区域，请缩短本镜内容或拆分镜头。")


def _text(d, x, y, string, ink, size, bold=False, align="lt"):
    d.text((x, y), string, font=_font(size, bold), fill=ink, anchor=align)


def _paragraph(d, xy, spec, ink, audit, name, center=False):
    f, rows, gap = spec
    x, y = xy
    for i, t in enumerate(rows):
        pos = (x, y + i * gap)
        align = "mt" if center else "lt"
        r = d.textbbox(pos, t, font=f, anchor=align)
        d.text(pos, t, font=f, fill=ink, anchor=align)
        audit.append((name, r))


def _validate(project):
    if (
        not isinstance(project, dict)
        or not isinstance(project.get("shots"), list)
        or not project["shots"]
    ):
        raise ValueError("至少需要一个镜头。")
    if project.get("theme", "graphite") not in PALETTES:
        raise ValueError("未知视觉母版。")
    shots, ids = [], set()
    for shot in project["shots"]:
        if not isinstance(shot, dict) or not shot:
            raise ValueError("镜头数据无效。")
        sid = shot.get("id", "")
        if (
            not isinstance(sid, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sid)
            or sid.lower() in ids
        ):
            raise ValueError("镜号非法或重复。")
        ids.add(sid.lower())
        s = {"id": sid}
        for k in ("title", "text", "narration", "source", "caption"):
            raw = shot.get(k, "")
            if not isinstance(raw, str) or "\x00" in raw or len(raw) > 1500:
                raise ValueError(f"{sid} 的 {k} 不是有效短文本。")
            s[k] = " ".join(raw.split())
        if not s["text"] or not s["title"]:
            raise ValueError(f"{sid} 缺标题或展示稿。")
        s["narration"] = s["narration"] or s["text"]
        s["caption"] = s["caption"] or s["narration"]
        s["source"] = s["source"] or "依据待核"
        for key, low, high, default in (
            ("wpm", 120, 260, 195),
            ("lead", 0, 120, 5),
            ("tail", 0, 120, 5),
            ("window", 0, 1440, 0),
            ("in_frame", 0, 2879, 0),
        ):
            val = shot.get(key, default)
            if (
                type(val) != int
                or not low <= val <= high
                or (key == "window" and 0 < val < 72)
            ):
                raise ValueError(f"{sid} 的 {key} 超出范围")
            s[key] = val
        s["motion"] = shot.get("motion", "auto")
        if s["motion"] not in ("auto", "steps", "indexer"):
            raise ValueError(f"{sid} 未知动效")
        if s["motion"] != "auto" and (shot.get("background") or project.get("heat")):
            raise ValueError(f"{sid} 插片和换热算例不能覆盖指定动效")
        if (
            s["motion"] == "steps"
            and len([p for p in re.split(r"[；。，、！？;!?]", s["text"]) if p.strip()])
            < 2
        ):
            raise ValueError(f"{sid} 逐项呈现需要至少两条短句")
        for field in ("note", "origin"):
            s[field] = str(shot.get(field, ""))[:140]
        lex = shot.get("lexicon", {})
        if (
            not isinstance(lex, dict)
            or len(lex) > 12
            or any(
                not isinstance(k, str)
                or not isinstance(v, str)
                or not k.strip()
                or not v.strip()
                or len(k) > 24
                or len(v) > 32
                or any(c in k + v for c in "\r\n\x00=")
                for k, v in lex.items()
            )
        ):
            raise ValueError(f"{sid} 无效术语表")
        s["lexicon"] = lex
        if s["in_frame"] and not str(shot.get("background", "")).lower().endswith(
            (".mp4", ".mov")
        ):
            raise ValueError(f"{sid} 请先选择视频插片")
        if shot.get("background"):
            path = Path(shot["background"])
            if (
                not path.is_absolute()
                or path.is_symlink()
                or not path.is_file()
                or path.suffix.lower()
                not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"}
            ):
                raise ValueError("背景需为已审核的本机绝对路径图片或 MP4/MOV。")
            s["background"] = str(path)
        shots.append(s)
    return shots


def _cues(text):
    """Prefer semantic pauses. One TTS request per cue for exact segment clocks."""
    cues, group = [], ""
    for part in re.findall(r"[^，。；。！？!?;、,]+[，。；！？!?;、,]?|.", text):
        while len(part) > 44:
            split = part.rfind(" ", 15, 44)
            split = split if split > 0 else 36
            if group:
                cues.append(group)
                group = ""
            cues.append(part[:split])
            part = part[split:].strip()
        if len(group + part) > 34 and group:
            cues.append(group)
            group = ""
        group += part
    if group:
        cues.append(group)
    return [s.strip() for s in cues if s.strip()]


def pronounce(text, lexicon):
    """Literal, longest-match, one pass. No recursive rules or speech commands."""
    if not lexicon:
        return text
    pattern = "|".join(re.escape(x) for x in sorted(lexicon, key=len, reverse=True))
    return re.sub(pattern, lambda m: lexicon[m[0]], text)


class TimingError(ValueError):
    pass


def _speak(text, rate=195):
    # Disallow Apple embedded speech commands, read stdin, and never play sound aloud.
    safe = text.replace("[[", " ").replace("]]", " ")
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "clip.aiff"
        _run(
            ["say", "-v", "Tingting", "-r", str(rate), "-o", str(audio)],
            safe.encode(),
            35,
        )
        raw = _run(
            FF
            + [
                "-i",
                str(audio),
                "-af",
                "highpass=f=60,loudnorm=I=-16:TP=-2:LRA=8",
                "-ar",
                str(RATE),
                "-ac",
                "1",
                "-f",
                "s16le",
                "-",
            ]
        )
    if not raw or not any(raw):
        raise ValueError("本地语音未产生有效样点。")
    return raw


def _audio(s, cache, speak, reasons=None):
    narration = _cues(s["narration"])
    labels = _cues(s["caption"])
    approx = len(labels) != len(narration)
    pcm = bytearray(b"\0" * (FRAME_BYTES * s["lead"]))
    spans = []
    hits = []
    for j, sentence in enumerate(narration):
        sentence = pronounce(sentence, s["lexicon"])
        if len(sentence) > 300:
            raise TimingError(f"{s['id']} 术语展开后单段超过 300 字，请缩短读法")
        if speak:
            akey = _key(ENGINE, "Tingting", s["wpm"], platform.mac_ver()[0], sentence)
            audio = cache / (akey + ".pcm")
            state = _cache_state(audio)
            if reasons is not None:
                reasons.append(state)
            hit = state == "hit"
            data = audio.read_bytes() if hit else _speak(sentence, s["wpm"])
            if not hit:
                _store(data, audio)
            hits.append(hit)
            count = math.ceil(len(data) / FRAME_BYTES)
        else:
            count, data = max(36, math.ceil(len(sentence) / 5.5 * FPS)), b""
        start = len(pcm) // FRAME_BYTES
        spans.append((start, start + count))
        pcm.extend(data)
        pcm.extend(b"\0" * ((count + 2) * FRAME_BYTES - len(data)))
    if approx:
        first, last = spans[0][0], spans[-1][1]
        unit = (last - first) / sum(map(len, labels))
        bounds = [
            first + round(unit * sum(map(len, labels[:i])))
            for i in range(len(labels) + 1)
        ]
        spans = list(pairwise(bounds))
    if any(a >= b for a, b in spans):
        raise TimingError("字幕区间过短，需检查送读与字幕文本。")
    minimum = spans[-1][1] + 2 + s["tail"]
    target = s["window"] or max(72, minimum)
    if minimum > target:
        raise TimingError(
            f"{s['id']} 至少需要 {minimum} 帧，超出固定时窗 {minimum - target} 帧。请放宽时长，或精简送读。"
        )
    pcm.extend(b"\0" * (target * FRAME_BYTES - len(pcm)))
    return (
        [(a, b, t) for (a, b), t in zip(spans, labels)],
        bytes(pcm),
        approx,
        bool(hits and all(hits)),
    )


def _cache_state(file):
    """Record the observed condition, never infer a cause such as system load."""
    checksum = file.with_suffix(file.suffix + ".sha256")
    try:
        if file.is_symlink() or checksum.is_symlink():
            return "symlink"
        if not file.is_file():
            return "missing_payload"
        if not checksum.is_file():
            return "missing_digest"
        if not file.stat().st_size:
            return "empty_payload"
        with checksum.open("rb") as stream:
            expected = stream.read(65)
        if not re.fullmatch(b"[a-f0-9]{64}", expected):
            return "malformed_digest"
        return "hit" if expected == _hash(file).encode("ascii") else "digest_mismatch"
    except FileNotFoundError:
        return "entry_changed"


def _valid(file):
    return _cache_state(file) == "hit"


def _voice_plan(shots, cache):
    """Freeze measured timing even when a later clip forces a silent preview."""
    measured = {}
    retry_used = False
    for shot in shots:
        trace = {"audio": [], "retry": False}
        measured[shot["id"]] = trace
        try:
            try:
                result = _audio(shot, cache, True, trace["audio"])
            except sp.TimeoutExpired:
                if retry_used:
                    raise
                # At most one additional local say/cache pass for the whole film.
                retry_used = trace["retry"] = True
                result = _audio(shot, cache, True, trace["audio"])
        except TimingError:
            raise
        except (ValueError, OSError, RuntimeError, sp.TimeoutExpired) as exc:
            trace["failed"] = True
            return measured, "OSError" if isinstance(exc, OSError) else type(
                exc
            ).__name__
        cue, pcm, approx, _ = result
        trace["timing"] = (cue, len(pcm), approx)
    return measured, None


def _store(data, dest):
    """Commit only complete cache entries, with a digest to reject damaged files."""
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp = Path(tmp)
        target = tmp / dest.name
        if isinstance(data, Path):
            shutil.copyfile(data, target)
        else:
            target.write_bytes(data)
        digest = tmp / "digest"
        digest.write_text(_hash(target))
        os.replace(target, dest)
        os.replace(digest, dest.with_suffix(dest.suffix + ".sha256"))


def _heat_panel(canvas, palette, text):
    """Two closed paths with one impermeable boundary. No liquid crosses the wall."""
    _, ink, muted, accent, line, panel, hot, cold = palette
    d = ImageDraw.Draw(canvas)
    # grid and source/sink boxes
    for x in range(612, 1205, 23):
        for y in range(144, 530, 23):
            d.point((x, y), fill=line)
    _text(d, 620, 153, "逆流换热   /   原理示意", ink, 21, True)
    _text(d, 1187, 155, "热量 ↓", accent, 18, True, "rt")
    for a, b, color in [(218, 314, hot), (366, 462, cold)]:
        d.rounded_rectangle((670, a, 1140, b), radius=23, outline=color, width=4)
    d.rounded_rectangle(
        (804, 196, 1006, 240), radius=6, fill=panel, outline=hot, width=2
    )
    _text(d, 905, 219, "外部加热", hot, 20, True, "mm")
    d.rounded_rectangle(
        (804, 440, 1006, 484), radius=6, fill=panel, outline=cold, width=2
    )
    _text(d, 905, 462, "外部冷却", cold, 20, True, "mm")
    d.rectangle((708, 334, 1102, 345), fill=line)
    for x in range(712, 1090, 14):
        d.line((x, 344, x + 9, 335), fill=muted, width=1)
    _text(d, 702, 259, "热侧入口", hot, 18, True)
    _text(d, 1108, 259, "热侧出口", hot, 18, True, "rt")
    _text(d, 702, 397, "冷侧出口", cold, 18, True)
    _text(d, 1108, 397, "冷侧入口", cold, 18, True, "rt")
    # Pull readings from explicit display text, never infer values from a title.
    for pattern, fmt, x, y, color in [
        (r"换热量\s*(\d{1,3})\s*kW", "{} kW", 905, 267, hot),
        (r"入口温度为\s*(\d{1,3})\s*°C", "入口 {} °C", 905, 406, cold),
        (r"ΔT\s*=\s*20\s*÷\s*\d+\s*=\s*(\d{1,3})\s*K", "ΔT = {} K", 905, 406, cold),
        (
            r"出口温度为\s*30\s*\+\s*\d+\s*=\s*(\d{1,3})\s*°C",
            "出口 {} °C",
            905,
            406,
            cold,
        ),
    ]:
        match = re.search(pattern, text)
        if match and y not in canvas.info.get("readings", []):
            canvas.info.setdefault("readings", []).append(y)
            _text(d, x, y, fmt.format(match[1]), color, 25, True, "mm")
    _text(d, 905, 514, "导热壁隔开两股液体", muted, 18, False, "mm")
    for x, y, sign, color in [
        (904, 312, 1, hot),
        (904, 367, -1, cold),
        (752, 220, -1, hot),
        (1052, 460, 1, cold),
    ]:
        d.polygon(
            [(x - 9 * sign, y - 7), (x + 8 * sign, y), (x - 9 * sign, y + 7)],
            fill=color,
        )


def _pulse(im, colors, phase):
    d = ImageDraw.Draw(im)
    hot, cold = colors[-2:]

    # Rounded-rectangle centerline. Return path beneath the heat source and sink.
    def route(t, y):
        w, h, r = 424, 50, 22
        arc = math.pi * r / 2
        t = t * (2 * w + 2 * h + 4 * arc)
        for length, shape in [
            (w, lambda u: (693 + u, y + 94)),
            (arc, lambda u: (1117 + r * math.sin(u / r), y + 72 + r * math.cos(u / r))),
            (h, lambda u: (1139, y + 72 - u)),
            (arc, lambda u: (1117 + r * math.cos(u / r), y + 22 - r * math.sin(u / r))),
            (w, lambda u: (1117 - u, y)),
            (arc, lambda u: (693 - r * math.sin(u / r), y + 22 - r * math.cos(u / r))),
            (h, lambda u: (671, y + 22 + u)),
            (arc, lambda u: (693 - r * math.cos(u / r), y + 72 + r * math.sin(u / r))),
        ]:
            if t <= length:
                return shape(t)
            t -= length
        return 693, y + 94

    for i in range(11):
        v = (i / 11 + phase / 7.4) % 1
        for y, color in ((220, hot), (366, cold)):
            x, yy = route(v, y)
            if 796 < x < 1014 and (yy < 245 or yy > 435):
                continue
            d.ellipse((x - 5, yy - 5, x + 5, yy + 5), fill=color)
    for i, x in enumerate((824, 865, 946, 987)):
        y = 324 + round(((phase * 0.68 + i * 0.08) % 1) * 24)
        d.line((x, y - 6, x, y + 3), fill=colors[3], width=2)
        d.polygon([(x - 5, y + 2), (x + 5, y + 2), (x, y + 8)], fill=colors[3])
    for y in im.info.get("readings", []):
        radius = round(72 * (1 - (1 - min(phase / 0.72, 1)) ** 3))
        d.line(
            (905 - radius, y + 21, 905 + radius, y + 21),
            fill=hot if y < 300 else cold,
            width=2,
        )


def _base(p, s, palette, kind):
    bg, ink, muted, accent, line, panel, *_ = palette
    im = Image.new("RGB", (WIDTH, HEIGHT), bg)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(DIAGRAM, radius=17, fill=panel, outline=line, width=1)
    audit = []
    _text(d, 60, 53, "FT", accent, 24, True)
    d.line((110, 50, 110, 79), fill=line, width=2)
    _paragraph(d, (134, 54), _fit(p["title"], 760, 32, 22), ink, audit, "project")
    code = _fit(s["id"], 265, 36, 21)
    _paragraph(
        d, (round(1220 - code[0].getlength(s["id"])), 54), code, muted, audit, "id"
    )
    d.line((60, 97, 1220, 97), fill=line, width=1)
    d.line((60, 148, 108, 148), fill=accent, width=4)
    _text(d, 121, 140, "技术讲解", accent, 18, True)
    title = _fit(s["title"], 480, 137, 51, 21, True)
    title_bottom = 190 + (len(title[1]) - 1) * title[2] + title[0].size
    _paragraph(d, (60, 189), title, ink, audit, "title")
    desc = _fit(s["text"], 480, 542 - title_bottom - 31, 30, 16)
    _paragraph(d, (60, title_bottom + 29), desc, muted, audit, "body")
    d.line((60, 559, 1220, 559), fill=line, width=1)
    _paragraph(
        d,
        (60, 680),
        _fit("来源   /   " + s["source"], 1120, 29, 17, 15),
        muted,
        audit,
        "source",
    )
    if kind == "heat":
        _heat_panel(im, palette, s["text"])
    elif kind in ("extract", "steps"):
        _text(
            d, 621, 155, "逐项拆解" if kind == "steps" else "要点摘录", accent, 20, True
        )
        units = [
            a.strip() for a in re.split(r"[；。，、！？;!?]\s*", s["text"]) if a.strip()
        ]
        # Keep one complete clause per row. The unabridged wording remains at left.
        pick = units[:3] if len(units) > 1 else [s["title"], s["text"]]
        if len(pick) == 1:
            pick.append(s["title"])
        for i, text in enumerate(pick):
            y = 207 + i * 106
            d.line((621, y, 1185, y), fill=line, width=1)
            _text(d, 631, y + 29, f"{i + 1:02}", muted, 20, True)
            try:
                spec = _fit(text, 465, 85, 27)
            except ValueError:
                if kind == "steps":
                    raise ValueError(f"{s['id']} 单个要点过长，请拆成更短的句子")
                spec = _fit(s["title"], 465, 85, 26)
            _paragraph(d, (700, y + 12), spec, ink, audit, "extract")
        im.info["count"] = len(pick)
        if kind == "steps":
            im.info["rows"] = [
                im.crop((620, 207 + i * 106, 1190, 311 + i * 106))
                for i in range(len(pick))
            ]
            d.rectangle((620, 207, 1190, 524), fill=panel)
    return im, audit


def _render_cues(cues, palette, audit):
    items = []
    for start, end, txt in cues:
        img = Image.new("RGB", (1160, 105), palette[0])
        d = ImageDraw.Draw(img)
        spec = _fit(txt, 1120, 102, 31, 18)
        height = (len(spec[1]) - 1) * spec[2] + spec[0].size
        bounds = []
        _paragraph(
            d, (580, (105 - height) // 2), spec, palette[1], bounds, "caption", True
        )
        for label, (a, b, c, e) in bounds:
            audit.append((label, (a + 60, b + 566, c + 60, e + 566)))
        items.append((start, end, img))
    return items


def _issues(audit):
    problems = []

    def touch(a, b):
        return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]

    guards = {"title": TEXT, "body": TEXT, "caption": CAPTION, "extract": DIAGRAM}
    for i, (label, r) in enumerate(audit):
        if label in guards:
            x, y, x1, y1 = guards[label]
            if r[0] < x - 3 or r[1] < y - 3 or r[2] > x1 + 3 or r[3] > y1 + 3:
                problems.append(label + ":outside_safe_area")
        if r[0] < 5 or r[1] < 5 or r[2] > WIDTH - 5 or r[3] > HEIGHT - 5:
            problems.append(label + ":clipped")
        for b, rect in audit[:i]:
            if label != b and touch(r, rect):
                problems.append(label + ":" + b + ":overlap")
    return sorted(set(problems))


def _insert_age(path, at, count):
    if not path or Path(path).suffix.lower() not in (".mp4", ".mov"):
        return 0
    # App-created inserts are 24-fps silent CFR proxies.
    raw = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=duration,nb_frames,avg_frame_rate",
            "-of",
            "json",
            str(path),
        ]
    )
    track = json.loads(raw)["streams"][0]
    frames = (
        int(track["nb_frames"])
        if track.get("avg_frame_rate") == "24/1"
        and track.get("nb_frames", "N/A") != "N/A"
        else round(float(track["duration"]) * FPS)
    )
    if at >= frames:
        raise ValueError(f"插片共 {frames} 帧，入点 {at} 超出范围")
    return max(0, count - (frames - at))


def _background(path, count, at=0):
    source = Path(path)
    if source.suffix.lower() in {".mp4", ".mov"}:
        # Isolate the visual layer. Never copy any source audio.
        cmd = FF + [
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "mov",
            "-enable_drefs",
            "0",
            "-i",
            str(source),
            "-vf",
            f"fps=24,trim=start_frame={at},setpts=PTS-STARTPTS,scale=608:342:force_original_aspect_ratio=decrease,pad=608:342:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop_duration=90",
            "-frames:v",
            str(count),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
        with sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.DEVNULL) as proc:
            try:
                for _ in range(count):
                    raw = proc.stdout.read(608 * 342 * 3)
                    if len(raw) != 608 * 342 * 3:
                        raise ValueError("背景视频无法完整解码。")
                    yield Image.frombytes("RGB", (608, 342), raw)
            finally:
                proc.stdout.close()
                if proc.poll() is None:
                    proc.terminate()
    else:
        with Image.open(source, formats=("PNG", "JPEG", "WEBP")) as im:
            if im.width * im.height > 42_000_000:
                raise ValueError("背景超过 4200 万像素，需使用代理图。")
            still = ImageOps.contain(
                ImageOps.exif_transpose(im).convert("RGBA"),
                (608, 342),
                Image.Resampling.LANCZOS,
            )
        for _ in range(count):
            yield still


def _indexer(t):
    """Object-space circular slots, clockwise when facing the disk from +Z."""
    u = min(1, max(0, t))
    angle = math.pi / 4 * u * u * (3 - 2 * u)
    return math.degrees(angle), [
        (math.cos(math.tau * j / 8 - angle), math.sin(math.tau * j / 8 - angle), 0)
        for j in range(8)
    ]


def _draw_disk(im, colors, t):
    # Two orthographic cameras view the same positions. Draw supersampled.
    angle, points = _indexer(t)
    _, ink, muted, accent, line, panel, hot, _cold = colors
    tile = Image.new("RGB", (1200, 806), panel)
    pen = ImageDraw.Draw(tile)
    _text(pen, 38, 43, "八工位转盘  /  示意", ink, 40, True)
    _text(pen, 1160, 43, f"顺时针  {angle:.1f}°", accent, 38, True, "rt")
    for cx, cy, tilt, title in [
        (306, 395, 0, "正视"),
        (893, 373, math.radians(54), "斜视"),
    ]:
        k = math.cos(tilt)
        h = 86 * math.sin(tilt)

        def iso(x, y, z=0, *, cx=cx, cy=cy, k=k, tilt=tilt):
            return cx + 177 * x, cy - 177 * (y * k + z * math.sin(tilt))

        def ring(x, y, r, fill, stroke, w=3, *, k=k):
            pen.ellipse(
                (x - r, y - r * k, x + r, y + r * k), fill=fill, outline=stroke, width=w
            )

        for shift in range(round(h), -1, -3):
            ring(cx, cy + shift, 239, line, muted if shift in (0, round(h)) else line)
        ring(cx, cy, 239, line, muted)
        ring(cx, cy, 177, None, muted, 2)
        ring(cx, cy, 52, panel, muted)
        for j, (x, y, z) in enumerate(points):
            a, b = iso(x, y, z)
            ring(a, b, 34, hot if j == 0 else panel, hot if j == 0 else muted)
            if j == 0:
                pen.line((a, b, a + 40, b - 71), fill=hot, width=4)
                _text(pen, a + 33, b - 94, "F01", hot, 32, True, "mm")
        _text(pen, cx, 683, title, ink, 38, True, "mm")
    _text(
        pen,
        600,
        759,
        "F01 为同一工位   ·   固定中心轴   ·   圆周等分",
        muted,
        30,
        False,
        "mm",
    )
    im.paste(tile.resize((600, 403), Image.Resampling.LANCZOS), (605, 132))


def _reveal(im, colors, t):
    rows = im.info["rows"]
    for index, card in enumerate(rows):
        u = (t * len(rows) - index) * 3
        if u < 0:
            break
        if index and u < 1:
            card = Image.blend(
                Image.new("RGB", card.size, colors[5]), card, min(1, u + 0.05)
            )
        y = 207 + 106 * index
        im.paste(card, (620, y))
        if index == min(len(rows) - 1, int(t * len(rows))):
            ImageDraw.Draw(im).line((620, y, 620, y + 90), fill=colors[3], width=4)


def _encode(target, base, panel, caps, colors, frames, bg, at=0):
    cmd = FF + [
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s:v",
        "1280x720",
        "-r",
        "24",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "scale=out_color_matrix=bt709,format=yuv420p",
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
        "-video_track_timescale",
        "24000",
        "-movflags",
        "+faststart",
        str(target),
    ]
    media = _background(bg, frames, at) if bg else None
    with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL) as proc:
        try:
            for i in range(frames):
                im = base.copy()
                if media:
                    card = next(media)
                    pos = (905 - card.width // 2, 332 - card.height // 2)
                    im.paste(card, pos, card if card.mode == "RGBA" else None)
                elif panel in ("steps", "indexer"):
                    t = max(
                        0,
                        min(1, (i - caps[0][0]) / max(1, caps[-1][1] - caps[0][0] - 1)),
                    )
                    (_reveal if panel == "steps" else _draw_disk)(im, colors, t)
                elif panel == "heat":
                    _pulse(im, colors, i / FPS)
                else:
                    n = base.info.get("count", 1)
                    row = min(n - 1, i * n // frames)
                    y = 208 + row * 106
                    ImageDraw.Draw(im).rectangle((620, y, 624, y + 94), fill=colors[3])
                for a, b, sub in caps:
                    if a <= i < b:
                        im.paste(sub, (60, 566))
                        break
                d = ImageDraw.Draw(im)
                d.line(
                    (60, 97, 60 + round(1160 * (i + 1) / frames), 97),
                    fill=colors[3],
                    width=2,
                )
                proc.stdin.write(im.tobytes())
        finally:
            proc.stdin.close()
            if media:
                media.close()
    if proc.returncode:
        raise RuntimeError("FFmpeg 编码失败，请检查磁盘空间、FFmpeg 和 libx264。")


def _assemble(shot_file, cache_file, pcm):
    if pcm is None:
        shutil.copyfile(cache_file, shot_file)
        return
    _run(
        FF
        + [
            "-i",
            str(cache_file),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-i",
            "pipe:0",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(shot_file),
        ],
        pcm,
    )


def _clock(frame):
    ms = round(frame * 1000 / FPS)
    return (
        f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    )


def _contact(raw, samples):
    """One row per shot: decoded first, midpoint and last."""
    n = len(samples)
    if not n or n % 3 or len(raw) != n * 320 * 180 * 3:
        raise ValueError("接触表缺少实拍帧")
    sheet = Image.new("RGB", (1032, 20 + 226 * (n // 3)), "#131c22")
    d = ImageDraw.Draw(sheet)
    for i, frame in enumerate(samples):
        x, y = 20 + 336 * (i % 3), 16 + 226 * (i // 3)
        card = Image.frombytes("RGB", (320, 180), raw[i * 172800 : (i + 1) * 172800])
        sheet.paste(card, (x, y))
        _text(
            d,
            x,
            y + 189,
            ["入点", "中段", "末帧"][i % 3] + f"     F{frame:06d}",
            "#b8cacf",
            16,
        )
    return sheet


def captions_vtt(srt):
    lines = ["WEBVTT", ""]
    for block in re.split(r"\r?\n\r?\n", srt.strip()):
        group = block.splitlines()
        if len(group) < 3 or not re.fullmatch(
            r"\d{2,}:\d\d:\d\d,\d\d\d --> \d{2,}:\d\d:\d\d,\d\d\d", group[1]
        ):
            raise ValueError("仅支持带时段的内部字幕格式")
        lines += [
            group[1].replace(",", "."),
            html.escape("\n".join(group[2:]), quote=False),
            "",
        ]
    return "\n".join(lines) + "\n"


def chapters_vtt(shots):
    lines = ["WEBVTT", ""]
    for shot in shots:
        name = html.escape(" ".join(shot["title"].split()), quote=False)
        lines += [
            (_clock(shot["start_frame"]) + " --> " + _clock(shot["end_frame"])).replace(
                ",", "."
            ),
            f"{shot['id']} · {name}",
            "",
        ]
    return "\n".join(lines) + "\n"


def _csv_cell(x):
    if isinstance(x, str) and (
        x.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        or x.startswith(("\r", "\n", "\t"))
    ):
        return "'" + x
    return x


def _cuts(path, shots):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "镜号",
                "标题",
                "入点帧",
                "出点帧（不含）",
                "入点时间",
                "出点时间",
                "原镜映射",
                "来源",
                "送读",
                "字幕",
                "场记",
            ]
        )
        for sh in shots:
            a, b = sh["start_frame"], sh["end_frame"]
            writer.writerow(
                map(
                    _csv_cell,
                    [
                        sh["id"],
                        sh["title"],
                        a,
                        b,
                        _clock(a),
                        _clock(b),
                        sh["origin"],
                        sh["source"],
                        sh["narration"],
                        sh["caption"],
                        sh["note"],
                    ],
                )
            )


def _master(raw, out, frames):
    if raw.stat().st_size != frames * FRAME_BYTES:
        raise ValueError("母带样点与定剪不匹配")
    with wave.open(str(out), "wb") as w, raw.open("rb") as f:
        w.setparams((1, 2, RATE, frames * (RATE // FPS), "NONE", "not compressed"))
        while chunk := f.read(1024 * 1024):
            w.writeframesraw(chunk)
    return {
        "rate": RATE,
        "channels": 1,
        "samples": frames * (RATE // FPS),
        "sha256": _hash(out),
    }


def _readability(sid, cue, offset):
    out = []
    for a, b, t in cue:
        reasons = []
        cps = len("".join(t.split())) * FPS / (b - a)
        if b - a < 12:
            reasons.append("字幕少于半秒")
        if cps > 12:
            reasons.append("字速偏快")
        if reasons:
            out.append(
                {
                    "id": sid,
                    "start_frame": a + offset,
                    "end_frame": b + offset,
                    "cps": round(cps, 2),
                    "reasons": reasons,
                }
            )
    return out


def _inspect(movie, total, shots, speech, poster):
    info = json.loads(
        _run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(movie)])
    )
    v = next(x for x in info["streams"] if x["codec_type"] == "video")
    a = next((x for x in info["streams"] if x["codec_type"] == "audio"), None)
    if (
        int(v.get("nb_frames", -1)) != total
        or v["avg_frame_rate"] != "24/1"
        or v["width"] != WIDTH
        or v["height"] != HEIGHT
        or bool(a) != speech
    ):
        raise ValueError("输出画幅、帧率、帧数或音轨不符合计划。")
    if a and abs(float(a["duration"]) - total / FPS) > 1 / FPS:
        raise ValueError("音轨末尾与视频相差超过一帧。")
    pts = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v",
            "-show_entries",
            "frame=pts",
            "-of",
            "csv=p=0",
            str(movie),
        ],
        timeout=300,
    )
    num, den = map(int, v["time_base"].split("/"))
    actual = [
        int(row.split(b",", 1)[0])
        for row in pts.splitlines()
        if row and row.split(b",", 1)[0].isdigit()
    ]
    if len(actual) != total or any(
        abs(ts * num * FPS - i * den) > FPS * num / 2 for i, ts in enumerate(actual)
    ):
        raise ValueError("时间戳缺失或帧间隔不连续。")
    samples = [
        sh["start_frame"] + round((sh["end_frame"] - sh["start_frame"] - 1) * t)
        for sh in shots
        for t in (0, 0.5, 1)
    ]
    select = "+".join("eq(n\\," + str(i) + ")" for i in samples)
    proc = sp.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "info",
            "-xerror",
            "-i",
            str(movie),
            "-an",
            "-vf",
            "blackdetect=d=0.125:pix_th=0.03:pic_th=0.990,select="
            + select
            + ",scale=320:180,format=rgb24",
            "-fps_mode",
            "vfr",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        check=False,
        timeout=300,
    )
    if proc.returncode or len(proc.stdout) != 320 * 180 * 3 * len(samples):
        raise ValueError("抽帧数量不符或整片解码失败。")
    sheet = _contact(proc.stdout, samples)
    for i, shot in enumerate(shots):
        _text(
            ImageDraw.Draw(sheet),
            334,
            205 + 226 * i,
            shot["id"],
            "#88e4cb",
            16,
            True,
            "rt",
        )
    sheet.save(poster.parent / "contact.jpg", quality=92)
    black = []
    black_media = []
    for j, frame in enumerate(samples):
        pixels = (
            Image.frombytes(
                "RGB", (320, 180), proc.stdout[j * 172800 : (j + 1) * 172800]
            )
            .resize((160, 90))
            .convert("L")
            .tobytes()
        )
        if max(pixels) < 32:
            black.append(frame)
        # In a composited frame the surrounding title can disguise a blank insert.
        if shots[j // 3]["panel"] == "media" and (
            max(max(pixels[y * 160 + 78 : y * 160 + 148]) for y in range(22, 61)) < 32
        ):
            black_media.append(frame)
    intervals = re.findall(
        r"black_start:([\d.]+) black_end:([\d.]+)",
        proc.stderr.decode("utf-8", "replace"),
    )
    _run(
        FF
        + [
            "-ss",
            str(samples[1] / FPS),
            "-i",
            str(movie),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(poster),
        ]
    )
    return {
        "verified_pts": total,
        "sample_frames": samples,
        "black_samples": black,
        "black_media_samples": black_media,
        "black_intervals_seconds": intervals,
        "audio_seconds": float(a["duration"]) if a else None,
    }


def _render(project, shots, tmp, cache, voice, audio_hits):
    face, font_keys = _snapshot_faces()
    token = _render_font.set(face)
    try:
        return _render_sequence(
            project, shots, tmp, cache, voice, audio_hits, font_keys
        )
    finally:
        _render_font.reset(token)


def _render_sequence(project, shots, tmp, cache, voice, audio_hits, font_keys):
    cumulative = 0
    subtitles = []
    listing = []
    public = []
    warnings = []
    readability = []
    ffmpeg_version = _run(["ffmpeg", "-version"]).splitlines()[0].decode()
    theme = project.get("theme", "graphite")
    palette = PALETTES[theme]
    (tmp / "shots").mkdir()
    with (tmp / "mix.pcm").open("wb") as mix:
        for shot in shots:
            sid = shot["id"]
            bg = shot.get("background")
            preflight = audio_hits.get(sid, {})
            reasons = preflight.get("audio", []).copy()
            if not voice and "timing" in preflight:
                cue, size, approx = preflight["timing"]
                pcm, audio_hit = bytes(size), False
                timing = "measured_muted"
            else:
                second = []
                cue, pcm, approx, audio_hit = _audio(shot, cache, voice, second)
                if voice and not audio_hit:
                    reasons.extend(second)
                audio_hit = audio_hit and all(reason == "hit" for reason in reasons)
                timing = "voice" if voice else "estimate"
            frames = len(pcm) // FRAME_BYTES
            title = " ".join(str(project.get("title") or "知识视频").split())
            kind = (
                "media"
                if bg
                else "heat"
                if project.get("heat") in (1, 2)
                else "extract"
                if shot["motion"] == "auto"
                else shot["motion"]
            )
            frozen = _insert_age(bg, shot["in_frame"], frames)
            if frozen:
                warnings.append(f"{sid} 插片到尾，最后一帧延展 {frozen} 帧")
            base, audit = _base({"title": title}, shot, palette, kind)
            caps = _render_cues(cue, palette, audit)
            issues = _issues(audit)
            if issues:
                raise ValueError(f"{sid} 文字超框或重叠，缩短本镜。{','.join(issues)}")
            if approx:
                warnings.append(
                    sid + " 字幕与送读分段数不一致，按字数分配时长，需人工对齐。"
                )
            if shot["source"] == "依据待核":
                warnings.append(sid + " 来源待核。")
            bg_hash = _hash(bg) if bg else None
            signature = _key(
                ENGINE,
                ffmpeg_version,
                PIL.__version__,
                font_keys,
                theme,
                title,
                sid,
                kind,
                shot["text"],
                shot["title"],
                shot["source"],
                bg_hash,
                shot["in_frame"],
                cue,
                frames,
            )
            pic = cache / (signature + ".mp4")
            picture_state = _cache_state(pic)
            hit = picture_state == "hit"
            if not hit:
                build = tmp / "in-progress.mp4"
                _encode(build, base, kind, caps, palette, frames, bg, shot["in_frame"])
                _store(build, pic)
                build.unlink()
            shot_file = tmp / "shots" / (sid + ".mp4")
            mux_hit = False
            mux_state = "off"
            if voice:
                key = _key("mux", signature, hashlib.sha256(pcm).hexdigest())
                previous = cache / (key + ".mp4")
                mux_state = _cache_state(previous)
                mux_hit = mux_state == "hit"
                if mux_hit:
                    shutil.copyfile(previous, shot_file)
                else:
                    _assemble(shot_file, pic, pcm)
                    _store(shot_file, previous)
                mix.write(pcm)
            else:
                _assemble(shot_file, pic, None)
            readability.extend(_readability(sid, cue, cumulative))
            for start, end, txt in cue:
                subtitles.append(
                    f"{len(subtitles) + 1}\n{_clock(cumulative + start)} --> {_clock(cumulative + end)}\n{txt}\n\n"
                )
            # Concat video-only streams. AAC priming in playable shot files can
            # otherwise move the beginning of each shot by ~21 ms.
            visual = tmp / f"video-{sid}.mp4"
            try:
                os.link(pic, visual)
            except OSError:
                shutil.copyfile(pic, visual)
            listing.append(f"file '{visual.name}'\nduration {frames / FPS:.9f}\n")
            public.append(
                {
                    "id": sid,
                    "start_frame": cumulative,
                    "end_frame": cumulative + frames,
                    "frames": frames,
                    "source": shot["source"],
                    "cached": hit and (not voice or (audio_hit and mux_hit)),
                    "mux_cached": mux_hit,
                    "picture_cached": hit,
                    "audio_cached": audio_hit,
                    "cache_trace": {
                        "picture": picture_state,
                        "audio": reasons,
                        "mux": mux_state,
                        "timing": timing,
                        "retry": preflight.get("retry", False),
                        "failed": preflight.get("failed", False),
                    },
                    "layout_issues": issues,
                    "checked_text_boxes": len(audit),
                    "panel": kind,
                    "background_sha256": bg_hash,
                    "insert_hold_frames": frozen,
                    "insert_in_frame": shot["in_frame"],
                    "picture_key": signature,
                    "media": {
                        "mime": "video/mp4",
                        "color": "bt709",
                        "fps": f"{FPS}/1",
                        "first": cumulative,
                        "stop": cumulative + frames,
                    },
                    "sha256": _hash(shot_file),
                }
            )
            cumulative += frames
    (tmp / "inputs.txt").write_text("".join(listing), encoding="utf-8")
    movie = tmp / "movie.mp4"
    cmd = FF + ["-f", "concat", "-safe", "1", "-i", str(tmp / "inputs.txt")]
    if voice:
        cmd += [
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-i",
            str(tmp / "mix.pcm"),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
        ]
    else:
        cmd += ["-map", "0:v", "-an"]
    _run(cmd + ["-c:v", "copy", "-movflags", "+faststart", str(movie)], timeout=300)
    (tmp / "inputs.txt").unlink()
    master = (
        _master(tmp / "mix.pcm", tmp / "narration.wav", cumulative) if voice else None
    )
    (tmp / "mix.pcm").unlink()
    q = _inspect(movie, cumulative, public, voice, tmp / "poster.jpg")
    if q["black_intervals_seconds"] or q["black_samples"]:
        warnings.append("检出疑似黑场，请检查原件。")
    if q["black_media_samples"]:
        warnings.append("插入素材抽帧近黑，请核对插片。")
    if readability:
        warnings.append(f"有 {len(readability)} 条字幕时长或字速需人工复核")
    merged = [{**a, **b} for a, b in zip(shots, public)]
    _cuts(tmp / "cuts.csv", merged)
    (tmp / "chapters.vtt").write_text(chapters_vtt(merged), encoding="utf-8")
    (tmp / "captions.vtt").write_text(
        captions_vtt("".join(subtitles)), encoding="utf-8"
    )
    (tmp / "captions.srt").write_text("".join(subtitles), encoding="utf-8")
    deliverables = ["cuts.csv", "chapters.vtt", "captions.vtt", "contact.jpg"]
    if voice:
        deliverables.append("narration.wav")
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "theme": theme,
        "fps": FPS,
        "frames": cumulative,
        "seconds": round(cumulative / FPS, 6),
        "audio": voice,
        "audio_status": "local_tingting" if voice else "off",
        "warnings": warnings,
        "shots": public,
        "rendered": [x["id"] for x in public if not x["cached"]],
        "picture_rendered": [x["id"] for x in public if not x["picture_cached"]],
        "reused": [x["id"] for x in public if x["cached"]],
        "sha256": _hash(movie),
        "release_approved": False,
        "renderer_sha256": ENGINE,
        "caption_alerts": readability,
        "master": master,
        "deliverables": deliverables,
        "font_hashes": font_keys,
        "checks": q,
        "ffmpeg": ffmpeg_version,
        "pillow": PIL.__version__,
    }


def render(project: dict, out: Path, cache: Path) -> dict:
    """Compile a local project into a fresh release directory, retaining verified cache entries.

    A server must validate all media paths before invoking and serialize writes per output.
    Output replacement is per component. For immutable revisions use a NEW output directory.
    """
    shots = _validate(project)
    out, cache = Path(out).absolute(), Path(cache).absolute()
    out.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    requested = bool(project.get("voice", False))
    with tempfile.TemporaryDirectory(dir=out, prefix=".build-") as td:
        td = Path(td)
        voice = (
            requested and platform.system() == "Darwin" and bool(shutil.which("say"))
        )
        audio_hits = {}
        failure = "local_unavailable" if requested and not voice else None
        # Keep the whole timeline in one audio mode if the local voice is unavailable.
        if voice:
            audio_hits, failure = _voice_plan(shots, cache)
            voice = failure is None
        result = _render(project, shots, td, cache, voice, audio_hits)
        result["audio_fallback"] = failure
        if requested and not voice:
            result["warnings"].append("本机未能合成中文语音，整片退回无声预演。")
            result["audio_status"] = "unavailable"
        result["decision"] = "review" if result["warnings"] else "pass"
        (td / "quality.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        dest = out / "shots"
        if dest.is_symlink():
            raise ValueError("输出镜头目录不能是符号链接。")
        dest.mkdir(exist_ok=True)
        # exFAT on macOS moves AppleDouble metadata with its parent file.
        # Publish exactly the expected clips, never stale directory entries.
        for shot in shots:
            name = shot["id"] + ".mp4"
            os.replace(td / "shots" / name, dest / name)
        if not voice and (out / "narration.wav").is_file():
            (out / "narration.wav").unlink()
        for name in (
            "captions.srt",
            "poster.jpg",
            "movie.mp4",
            "quality.json",
            *result["deliverables"],
        ):
            os.replace(td / name, out / name)
        return result
