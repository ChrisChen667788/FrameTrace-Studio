"""Fixed offline media operations. Job input never supplies an executable or command flags."""

import io
import json
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from ..pipeline_registry.guard import need
from ..runtime_next.common import number
from .storage import sha


def load(path, limit):
    path = Path(path)
    need(path.is_file() and 0 < path.stat().st_size <= limit, "材料为空或过大")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    need(0 < len(data) <= limit, "材料大小异常")
    return data


def _image(data):
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as src:
        need(
            16 <= src.width <= 8192
            and 16 <= src.height <= 8192
            and src.width * src.height <= 16_777_216,
            "底图分辨率不支持",
        )
        return ImageOps.exif_transpose(src).convert("RGB")


def motion(plate, spec, i):
    # Smoothstep eased push-in. Crop from original on every frame, never from the previous frame.
    t = i / (spec["count"] - 1)
    zoom = 1 + 0.1 * t * t * (3 - 2 * t)
    width, height = plate.size
    scale = min(width / spec["width"], height / spec["height"]) / zoom
    w, h = scale * spec["width"], scale * spec["height"]
    image = plate.resize(
        (spec["width"], spec["height"]),
        Image.Resampling.LANCZOS,
        ((width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2),
    )
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def prepare(
    store, path, count=50, fps=25, width=1280, height=720, audio=None, references=()
):
    data = load(path, 64 << 20)
    if data.startswith(b"%PDF-"):
        need(not audio, "课件不接受音轨")
        reader = PdfReader(io.BytesIO(data), strict=True)
        need(not reader.is_encrypted, "不支持加密课件")
        pages = number(len(reader.pages), 1, 1000)
        refs = sorted({number(i, 1, pages) for i in references})
        return "pages", {
            "source": store.write("cache", data),
            "count": pages,
            "references": refs,
        }
    need(not references, "图像不接受页码")
    _image(data)
    spec = {
        "count": number(count, 2, 3600),
        "fps": number(fps, 1, 120),
        "width": number(width, 16, 3840),
        "height": number(height, 16, 2160),
    }
    need(not (width % 2 or height % 2), "输出尺寸需要偶数")
    if audio:
        sound = load(audio, 128 << 20)
        with wave.open(io.BytesIO(sound)) as f:
            need(
                f.getnchannels() in (1, 2)
                and 8000 <= f.getframerate() <= 96000
                and f.getnframes() > 0,
                "需有效 PCM WAV",
            )
        spec["audio"] = store.write("cache", sound)
    spec["source"] = store.write("cache", data)
    return "frame", spec


def page(data, index):
    reader = PdfReader(io.BytesIO(data), strict=True)
    original = reader.pages[index - 1]
    text = original.extract_text().strip()
    need(text, "无可提取文字，请补页或先 OCR")
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_page(original)
    writer.write(out)
    return out.getvalue(), text


def _run(command, deadline):
    remaining = deadline - perf_counter()
    if remaining <= 0:
        raise TimeoutError
    return subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=remaining,
        check=True,
    ).stdout


def compose(store, spec, frames, deadline):
    need(len(frames) == spec["count"], "缺帧")
    cache = store.directory("cache")
    with TemporaryDirectory(dir=cache) as folder:
        for idx, row in enumerate(frames):
            need(row["idx"] == idx, "帧序错误")
            frame = store.read("cache", row["content"], ".png")
            (Path(folder) / f"{idx:06d}.png").hardlink_to(frame)
        output = Path(folder) / "out.mp4"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-framerate",
            str(spec["fps"]),
            "-i",
            folder + "/%06d.png",
        ]
        if spec.get("audio"):
            cmd.extend(
                [
                    "-f",
                    "wav",
                    "-i",
                    str(store.read("cache", spec["audio"])),
                    "-af",
                    "apad",
                    "-shortest",
                    "-c:a",
                    "aac",
                ]
            )
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output),
            ]
        )
        _run(cmd, deadline)
        streams = json.loads(
            _run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-count_frames",
                    "-show_streams",
                    "-of",
                    "json",
                    str(output),
                ],
                deadline,
            )
        )["streams"]
        video = next(v for v in streams if v["codec_type"] == "video")
        need(
            (video["width"], video["height"], int(video["nb_read_frames"]))
            == (spec["width"], spec["height"], len(frames)),
            "编码尺寸或帧数异常",
        )
        need(
            any(v["codec_type"] == "audio" for v in streams) == ("audio" in spec),
            "音轨缺失",
        )
        return load(output, 512 << 20)


def estimate(store, spec):
    started = perf_counter()
    image = _image(store.read("cache", spec["source"]).read_bytes())
    opened = perf_counter() - started
    durations = []
    sizes = []
    for idx in (0, spec["count"] // 2, spec["count"] - 1):
        start = perf_counter()
        sizes.append(len(motion(image, spec, idx)))
        durations.append(perf_counter() - start)
    return {
        "open_seconds": opened,
        "frame_seconds": durations,
        "sample_bytes": sizes,
        "serial_frame_seconds": (opened + sum(durations) / 3) * spec["count"],
    }


def execute(store, lease, deadline):
    spec, step, index = lease["spec"], lease["step"], lease["idx"]
    data = store.read("cache", spec["source"]).read_bytes()
    if step == "pages":
        content, text = page(data, index)
        return content, {"text_digest": sha(text.encode())}
    if step == "frame":
        return motion(_image(data), spec, index), {}
    if step == "encode":
        frames = store.db.execute(
            "SELECT idx,content FROM parts WHERE batch=? AND step='frame' AND state='done' ORDER BY idx",
            (lease["batch"],),
        ).fetchall()
        return compose(store, spec, frames, deadline), {}
    raise ValueError("未登记操作")


def validate_frame(data, spec):
    with Image.open(io.BytesIO(data), formats=("PNG",)) as img:
        need(
            img.size == (spec["width"], spec["height"])
            and img.mode == "RGB"
            and not img.is_animated,
            "帧格式不符",
        )
        img.load()
