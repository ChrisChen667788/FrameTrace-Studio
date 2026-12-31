"""Bounded, in-memory utilities. The caller never supplies a filesystem path."""

import base64
import hashlib
import io
import wave

from PIL import Image

from ..advisor.cases_core import integer, need


def fields(obj, required, optional=""):
    required = set(required.split())
    need(
        type(obj) is dict and required <= set(obj) <= required | set(optional.split()),
        "字段缺失或不支持",
    )
    return obj


def binary(s, limit=2_000_000):
    need(type(s) is str and 0 < len(s) <= 4 * ((limit + 2) // 3), "材料为空或过大")
    raw = base64.b64decode(s, validate=True)
    need(len(raw) <= limit, "材料过大")
    return raw


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def artifact(name, mime, data):
    if isinstance(data, str):
        data = data.encode()
    return {"name": name, "mime": mime, "base64": base64.b64encode(data).decode()}


def png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def pixels(raw, size=None):
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        need(
            im.mode == "RGB"
            and im.n_frames == 1
            and im.width * im.height <= 2_100_000
            and (size is None or im.size == size),
            "需要尺寸一致的单张 RGB PNG",
        )
        im.load()
        return im.copy()


def wave_data(raw, rate):
    need(len(raw) % 2 == 0 and len(raw) > 0, "需要 16 位单声道 PCM")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(integer(rate, 8000, 96000))
        f.writeframes(raw)
    return buf.getvalue()


def pcm(value, *, limit=2_000_000):
    raw = binary(value, limit)
    with wave.open(io.BytesIO(raw)) as f:
        need(
            f.getnchannels() == 1
            and f.getsampwidth() == 2
            and f.getcomptype() == "NONE",
            "仅接受单声道 PCM16 WAV",
        )
        rate = integer(f.getframerate(), 8000, 96000)
        count = integer(f.getnframes(), 1, limit // 2)
        samples = f.readframes(count)
        need(len(samples) == count * 2, "WAV 样点截断")
        return samples, rate
