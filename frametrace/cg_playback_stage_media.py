"""Frame-aware playback session, proxy-level QC, sample-accurate local reels."""

import contextlib
import json
import subprocess
from bisect import bisect_right
from fractions import Fraction
from math import floor

from PIL import Image, ImageChops, ImageFilter, ImageStat

from .advisor.cases_core import integer, need
from .cg_cast_audio import _read, unpack
from .cg_edit_next import Index, edit, ledger, rate, rational, signature, step
from .cg_edit_next_delivery import view_conflicts
from .cg_edit_next_mix import chunks, diff, sample
from .cg_playback_stage import (
    FF,
    _input,
    check_clock,
    decode,
    file_hash,
    identity,
    picture,
    probe,
    read_small,
)
from .power_review.common import sha256, wave_data


class Playback:
    """One active document, a read-only proxy and optional drag offsets."""

    def __init__(self, project, ref, store):
        self.index = Index(project)
        self.fps = project["fps"]
        self.store = store
        self.end = self.index.tracks["V1"][-1]["stop"]
        self.origins = {}
        self.rates = {}
        asset = project["assets"]["camera"]
        need(
            (asset["sha256"], asset["frames"], rate(asset["fps"]))
            == (ref["camera"], ref["frames"], rate(ref["fps"]))
            and store.source == signature(ref),
            "代理不属于该工程",
        )
        for c in self.index.tracks["V1"]:
            need(c["asset"] == "camera", "主画轨未绑定")
            self.rates[c["id"]] = step(project, c)
            self.origins[c["id"]] = rational(c["src"])
        self.offsets = {}
        self._drag = None

    def locate(self, t, original=False):
        integer(t, 0, self.end - 1)
        i = bisect_right(self.index.starts["V1"], t) - 1
        row = self.index.tracks["V1"]
        need(i >= 0 and row[i]["stop"] > t, "记录帧为空隙")
        c = row[i]
        key = c["id"]
        src = (
            self.origins[key] if original else self.offsets.get(key, self.origins[key])
        )
        return key, floor(src + (t - c["start"]) * self.rates[key])

    def show(self, t, original=False):
        _, source = self.locate(t, original)
        return self.store.frame(source)

    def drag(self, operations, base):
        preview = self.index.preview_slips(operations, base)
        need(all(key in self.origins for key in preview["sources"]), "仅支持主画轨移源")
        self.offsets = {k: rational(x) for k, x in preview["sources"].items()}
        self._drag = preview
        return {"base": base, "changed": preview["changed"].get("V1", [])}

    def cancel(self):
        self.offsets.clear()
        self._drag = None

    def commit(self, project):
        need(self._drag, "没有预览")
        q = self.index.commit_slips(project, self._drag)
        # A slip preserves all timings and speeds but changes the bound revision.
        refreshed = Index(q)
        self.origins = {c["id"]: rational(c["src"]) for c in refreshed.tracks["V1"]}
        self.index = refreshed
        self.cancel()
        return q


def as_image(store, raw):
    need(len(raw) == store.block, "RGB 大小不符")
    return Image.frombytes("RGB", (store.width, store.height), raw)


def wipe(store, original, edited, divider):
    """Vertical split showing original on the left, edited on the right."""
    x = integer(divider, 0, store.width)
    result = as_image(store, edited)
    if x:
        result.paste(as_image(store, original).crop((0, 0, x, store.height)), (0, 0))
    return result


def zoom(frame, center, width, height, scale):
    w = integer(width, 1, frame.width)
    h = integer(height, 1, frame.height)
    integer(scale, 1, 8)
    need(w * h * scale * scale <= 4096 * 2160, "检查窗过大")
    x = min(frame.width - w, max(0, integer(center[0], 0, frame.width - 1) - w // 2))
    y = min(frame.height - h, max(0, integer(center[1], 0, frame.height - 1) - h // 2))
    return frame.crop((x, y, x + w, y + h)).resize(
        (w * scale, h * scale), Image.Resampling.NEAREST
    )


def clipping(frame):
    histogram = frame.convert("L").histogram()
    n = frame.width * frame.height
    return {"black": sum(histogram[:5]) / n, "white": sum(histogram[251:]) / n}


def delta(before, after):
    need(
        before.size == after.size and before.mode == after.mode == "RGB", "像素格式不符"
    )
    d = ImageChops.difference(before, after)
    box = d.getbbox()
    return {"box": list(box) if box else None, "mad": sum(ImageStat.Stat(d).mean) / 3}


def freezes(hashes, cuts, minimum):
    integer(minimum, 2)
    start = 0
    out = []
    for t in range(1, len(hashes) + 1):
        if t == len(hashes) or t in cuts or hashes[t] != hashes[t - 1]:
            if t - start >= minimum:
                out.append([start, t])
            start = t
    return out


def discontinuities(deltas, cuts, threshold):
    need(0 < threshold <= 255, "跳变阈值有误")
    return [t for t, d in enumerate(deltas) if t and t not in cuts and d > threshold]


def sharpness(frame):
    need(min(frame.size) > 4, "图像过小")
    mono = frame.convert("L")
    edge = mono.filter(ImageFilter.FIND_EDGES).crop(
        (1, 1, mono.width - 1, mono.height - 1)
    )
    return ImageStat.Stat(edge).mean[0]


def scan(player):
    """QC of the actual selected proxies, never of unseen source pixels."""
    history = []
    hashes = []
    last = None
    for t in range(player.end):
        key, source = player.locate(t)
        raw = player.store.frame(source)
        im = as_image(player.store, raw)
        hashes.append(sha256(raw))
        history.append(
            {
                "t": t,
                "clip": key,
                "source": source,
                "rgb": hashes[-1],
                "mad": delta(last, im)["mad"] if last is not None else 0,
                "detail": sharpness(im),
                **clipping(im),
            }
        )
        last = im
    cuts = set(player.index.starts["V1"])
    return {
        "frames": history,
        "freezes": freezes(hashes, cuts, 5),
        "jumps": discontinuities([r["mad"] for r in history], cuts, 65),
        "exposure": [r["t"] for r in history if max(r["black"], r["white"]) > 0.95],
    }


def audio_bounds(a, b, fps):
    integer(b, integer(a) + 1)
    return sample(a, fps), sample(b, fps)


def audio_cut(pcm, a, b, fps):
    first, last = audio_bounds(a, b, fps)
    need(len(pcm) % 2 == 0 and last * 2 <= len(pcm), "句轨不足")
    return pcm[2 * first : 2 * last]


def peaks(pcm, bins):
    need(len(pcm) % 2 == 0, "PCM16 长度异常")
    data = _read(pcm)
    n = len(data)
    integer(bins, 1, min(4096, n))
    out = []
    for i in range(bins):
        window = data[i * n // bins : (i + 1) * n // bins]
        out.append([min(window), max(window)])
    return out


def dialogue(path, project, expected):
    raw = read_small(path, 60 * 1024**2)
    need(sha256(raw) == expected, "句轨换版")
    hz, ch, pcm = unpack(raw, stem=True)
    end = max(c["stop"] for c in project["clips"])
    need(
        (hz, ch) == (48000, 1) and len(pcm) == 2 * sample(end, project["fps"]),
        "句轨必须单声道且与项目等长",
    )
    return pcm


def replay(before, after, recipe=None):
    """Prove reachability by whole-frame V1 slips; infer net operations for old packs."""
    if recipe is None:
        need(len(before["clips"]) == len(after["clips"]), "片段增删不是移源")
        operations = []
        for old, new in zip(before["clips"], after["clips"], strict=True):
            change = rational(new["src"]) - rational(old["src"])
            if not change:
                continue
            increment = step(before, old)
            need(old["track"] == "V1" and increment != 0, "非主轨或静帧不能移源")
            n = change / increment
            need(n.denominator == 1, "移源须按完整记录帧")
            operations.append({"op": "slip", "id": old["id"], "delta": int(n)})
        base = signature(before)
    else:
        base = recipe["base"]
        operations = recipe["operations"]
        allowed = {c["id"] for c in before["clips"] if c["track"] == "V1"}
        need(
            operations
            and all(op["op"] == "slip" and op["id"] in allowed for op in operations),
            "操作记录仅允许主轨移源",
        )
    result = edit(before, operations, base) if operations else before

    def normalized(doc):
        clips = [dict(c, src=str(rational(c["src"]))) for c in doc["clips"]]
        return signature(dict(doc, clips=clips))

    need(normalized(result) == normalized(after), "移源重放不符，存在其他编辑")
    return operations


def plan(before, after, length=240, *, recipe=None):
    need(
        before["assets"] == after["assets"] and before["fps"] == after["fps"],
        "素材或帧率变化，请重套",
    )
    for p in (before, after):
        tracks = ledger(p)
        need(
            "V1" in tracks and not (set(tracks) - {"V1", "A1", "T1"}),
            "仅接受主画轨及旁白字幕",
        )
        need(all(c["asset"] == "camera" for c in tracks["V1"]), "未绑定的主画轨")
    need(
        [c for c in before["clips"] if c["track"] != "V1"]
        == [c for c in after["clips"] if c["track"] != "V1"],
        "须先重组句轨字幕",
    )
    replay(before, after, recipe)
    current = Index(after)
    end = current.tracks["V1"][-1]["stop"]
    need(
        end
        == max(c["stop"] for c in before["clips"])
        == max(c["stop"] for c in after["clips"])
        and not current.gaps("V1", 0, end),
        "变长或空隙须先处理",
    )
    changes = diff(before, after).get("V1", [])
    jobs = chunks(changes, current.starts["V1"][1:], end, integer(length, 1, 1440))
    return {
        "dirty_ranges": changes,
        "jobs": [x["core"] for x in jobs],
        "source_view_conflicts": view_conflicts(after, current.tracks["V1"]),
    }


def timeline_pixels(player, a, b):
    integer(b, integer(a) + 1, player.end)
    for t in range(a, b):
        yield player.show(t)


def encode(player, a, b, wav, path, *, web=False):
    store = player.store
    n = integer(b, integer(a) + 1, player.end) - a
    need(
        path.suffix == (".mp4" if web else ".mkv") and not path.exists(), "需要新建输出"
    )
    need(not path.is_symlink(), "禁止覆盖链接")
    source = identity(wav)
    opts = (
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
        ]
        if web
        else [
            "-c:v",
            "ffv1",
            "-pix_fmt",
            "bgr0",
            "-level",
            "3",
            "-slicecrc",
            "1",
            "-c:a",
            "pcm_s16le",
        ]
    )
    cmd = (
        FF
        + [
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s:v",
            f"{store.width}x{store.height}",
            "-r",
            str(rate(player.fps)),
            "-threads",
            "1",
            "-i",
            "pipe:0",
            "-protocol_whitelist",
            "file",
            "-f",
            "wav",
            "-threads",
            "1",
            "-i",
            str(wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map_metadata",
            "-1",
        ]
        + opts
        + ["-threads:v", "1", "-threads:a", "1", str(path)]
    )
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        try:
            for raw in timeline_pixels(player, a, b):
                need(proc.stdin.write(raw) == store.block, "短写")
            proc.stdin.close()
            need(proc.wait(timeout=90) == 0, "编码失败")
        finally:
            if proc.poll() is None:
                proc.kill()
    need(source == identity(wav), "合成期间对白改变")
    return n


def effective_samples(path, stream, expected):
    """Count audible samples after AAC priming and last packet padding.

    PCM timestamps in Matroska are rounded to the nearest millisecond. Sample
    counts, unlike their PTS, are never rounded.
    """
    command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-read_intervals",
        "%+#100001",
        "-show_entries",
        "frame=pts,duration,nb_samples",
        "-of",
        "json",
    ] + _input(path)
    result = subprocess.run(command, check=True, timeout=45, stdout=subprocess.PIPE)
    rows = json.loads(result.stdout)["frames"]
    need(0 < len(rows) <= 100000, "音频帧数异常")
    tick = Fraction(stream["time_base"]) * 48000
    web = stream["codec_name"] == "aac"
    need(0 < tick <= 48 and (not web or tick == 1), "音频时钟精度不足")
    cursor = 0
    for i, row in enumerate(rows):
        stamp = integer(row["pts"]) * tick
        need(abs(stamp - cursor) <= (0 if web else tick / 2), "音频时间戳缺口或重叠")
        length = integer(row["nb_samples"], 1, 65536)
        if web:
            duration = integer(row["duration"], 1, length)
            need(i == len(rows) - 1 or duration == length, "AAC 中段裁剪")
            length = duration
        cursor += length
    need(cursor == expected, "音频末端或有效样点数与画面不一致")
    return cursor


def check_reel(path, w, h, fps, n, *, web=False, first_frame=0):
    streams = probe(path)
    video = picture(streams)
    sound = [x for x in streams if x["codec_type"] == "audio"]
    need(
        len(streams) == 2
        and len(sound) == 1
        and sound[0]["channels"] == 1
        and sound[0]["sample_rate"] == "48000"
        and Fraction(sound[0]["start_time"]) == 0,
        "对白格式或起点错误",
    )
    need(
        (video["width"], video["height"], rate(video["r_frame_rate"]))
        == (w, h, rate(fps)),
        "导出画幅或速率错误",
    )
    need(
        (video["codec_name"], sound[0]["codec_name"])
        == (("h264", "aac") if web else ("ffv1", "pcm_s16le")),
        "导出编码不符",
    )
    check_clock(path, video, fps, n)
    expected = sample(first_frame + n, fps) - sample(first_frame, fps)
    return effective_samples(path, sound[0], expected)


def compare_pixels(expected, actual):
    history = []
    for i, (a, b) in enumerate(zip(expected, actual, strict=True)):
        need(a == b, f"本地重排像素错误，片内第 {i} 帧")
        history.append(sha256(a))
    need(history, "空画轨")
    return signature(history)


def compare_pcm(path, expected):
    # Bound decode to at most one sample over the expected duration.
    command = (
        FF
        + _input(path)
        + [
            "-map",
            "0:a:0",
            "-vn",
            "-af",
            f"atrim=end_sample={len(expected) // 2 + 1}",
            "-c:a",
            "pcm_s16le",
            "-threads",
            "1",
            "-f",
            "s16le",
            "pipe:1",
        ]
    )
    result = subprocess.run(command, check=True, timeout=35, stdout=subprocess.PIPE)
    need(result.stdout == expected, "对白比对失败")
    return sha256(result.stdout)


def verify_segment(player, pcm, a, b, path):
    original = identity(path)
    w, h = player.store.width, player.store.height
    check_reel(path, w, h, player.fps, b - a, first_frame=a)
    with contextlib.closing(decode(path, w, h, b - a)) as frames:
        rgb = compare_pixels(timeline_pixels(player, a, b), frames)
    voice = audio_cut(pcm, a, b, player.fps)
    voice_hash = compare_pcm(path, voice)
    value = file_hash(path)
    need(original == identity(path), "回读期间片段变化")
    return {
        "range": [a, b],
        "file": path.name,
        "frames": b - a,
        "samples": len(voice) // 2,
        "sha256": value,
        "rgb": rgb,
        "pcm": voice_hash,
        "record_to_source": [player.locate(t)[1] for t in range(a, b)],
    }


def segment(player, pcm, a, b, out):
    name = f"cut-{a:06d}-{b:06d}"
    wav = out / (name + ".wav")
    reel = out / (name + ".mkv")
    with wav.open("xb") as f:
        f.write(wave_data(audio_cut(pcm, a, b, player.fps), 48000))
    encode(player, a, b, wav, reel)
    return verify_segment(player, pcm, a, b, reel)
