"""Identical briefs, image validation and provider-blind evaluation."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
from dataclasses import dataclass

from PIL import Image, ImageChops, UnidentifiedImageError

PROVIDERS = {"codex": "Codex Image", "seedream": "Seedream", "minimax": "MiniMax"}
SLOTS = ("A", "B", "C")
WEIGHTS = {"fidelity": 40, "material": 25, "light": 20, "composition": 15}
MAX_FILE = 6 * 1024**2
MAX_PIXELS = 8_847_360
MAX_SIDE = 4096
MIMES = {"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def compact(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def token(data):
    return digest(compact(data).encode())


def unbox(url):
    require(
        isinstance(url, str) and len(url) <= 8 * 1024**2 + 40, "图片过大或格式不正确"
    )
    header, _, payload = url.partition(",")
    fmt = re.fullmatch(r"data:image/(png|jpeg|webp);base64", header)
    require(fmt, "请提交 PNG、JPEG 或 WebP 的图片内容")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("图片内容编码不正确") from None
    require(0 < len(raw) <= MAX_FILE, "图片为空或超过 6 MiB")
    return MIMES[fmt[1]], raw


def decode(raw, expected=None):
    # Confirm file signature, full payload and reported dimensions before decode.
    def read():
        return Image.open(io.BytesIO(raw), formats=list(MIMES.values()))

    try:
        with read() as image:
            if expected and expected != image.format:
                raise ValueError("图片标识与文件内容不符")
            w, h = image.size
            if not (
                16 <= w <= MAX_SIDE and 16 <= h <= MAX_SIDE and w * h <= MAX_PIXELS
            ):
                raise ValueError("图片尺寸超出限制")
            if getattr(image, "is_animated", False):
                raise ValueError("请提交单张静帧")
            image.verify()
        with read() as image:
            if image.getexif().get(274, 1) != 1:
                raise ValueError("请先按实际机位校正图片方向")
            image.load()
            out = image.convert("RGBA")
            out.info.clear()
            return out
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        OverflowError,
        TypeError,
        EOFError,
        IndexError,
    ) as exc:
        raise ValueError("图片无法完整解码") from exc


def as_png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def preview(image):
    thumb = image.copy()
    thumb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    return "data:image/png;base64," + base64.b64encode(as_png(thumb)).decode("ascii")


@dataclass
class Scene:
    brief: dict
    source: str | None
    reference: Image.Image | None

    @property
    def contract(self):
        return token(self.brief)

    @classmethod
    def parse(cls, obj, *, extras=()):
        keys = {
            "task",
            "prompt",
            "camera",
            "constraints",
            "width",
            "height",
            "reference",
            "protected",
        }
        require(
            type(obj) is dict and set(obj) <= keys.union(extras), "场景包含未登记字段"
        )
        brief = {"schema": "ft-scene/1"}
        for key, label, limit in (
            ("prompt", "场景要求", 8000),
            ("camera", "机位", 1000),
            ("constraints", "技术约束", 4000),
            ("task", "任务编号", 100),
        ):
            value = obj.get(key, "" if key == "task" else None)
            require(
                isinstance(value, str) and "\x00" not in value and len(value) <= limit,
                f"请检查{label}，最多 {limit} 字",
            )
            require(key == "task" or bool(value.strip()), f"请填写{label}")
            brief[key] = value.strip()
        w, h = obj.get("width"), obj.get("height")
        require(
            type(w) is int
            and type(h) is int
            and 16 <= w <= MAX_SIDE
            and 16 <= h <= MAX_SIDE
            and w * h <= MAX_PIXELS,
            "宽高需为 16 至 4096 的整数，面积不超过 8,847,360 像素",
        )
        url = obj.get("reference")
        ref = None
        ref_digest = None
        if url not in (None, ""):
            fmt, raw = unbox(url)
            ref = decode(raw, fmt)
            require(ref.size == (w, h), "参考图尺寸必须与任务一致")
            ref_digest = digest(raw)
        zones = obj.get("protected", [])
        require(type(zones) is list and len(zones) <= 16, "每次最多 16 个矩形锁区")
        require(not zones or ref is not None, "锁区需要同尺寸的参考图")
        for box in zones:
            require(
                type(box) is list
                and len(box) == 4
                and all(type(x) is int for x in box)
                and 0 <= box[0] < box[2] <= w
                and 0 <= box[1] < box[3] <= h,
                "锁区需为图片范围内的 [左, 上, 右, 下] 整数坐标",
            )
        brief.update(width=w, height=h, protected=zones, referenceSha256=ref_digest)
        return cls(brief, url or None, ref)


def examine(scene, url):
    """Return safe preview, pixel identity and raw bytes, never EXIF or original paths."""
    fmt, raw = unbox(url)
    image = decode(raw, fmt)
    brief = scene.brief
    issues = []
    if image.size != (brief["width"], brief["height"]):
        issues.append("原图尺寸与任务不符")
    elif scene.reference is not None:
        delta = ImageChops.difference(scene.reference, image)
        if delta.getbbox(alpha_only=False) is None:
            issues.append("与参考图完全相同")
        elif any(
            delta.crop(box).getbbox(alpha_only=False) for box in brief["protected"]
        ):
            issues.append("锁区发生像素变化")
    if image.getchannel("A").getbbox() is None:
        issues.append("图片完全透明")
    if all(lo == hi for lo, hi in image.getextrema()):
        issues.append("画面为单一色块")
    card = {
        "width": image.width,
        "height": image.height,
        "preview": preview(image),
        "issues": issues,
    }
    return card, token([*image.size, digest(image.tobytes())]), raw


def grade(ratings, mapping):
    require(type(ratings) is dict and ratings.keys() == set(SLOTS), "需评完三张候选")
    table = []
    for slot in SLOTS:
        values = ratings[slot]
        require(
            type(values) is dict and values.keys() == WEIGHTS.keys(),
            "每张需填写四项评分",
        )
        require(
            all(type(v) is int and 0 <= v <= 100 for v in values.values()),
            "分数应为 0 到 100 的整数",
        )
        weighted = {k: values[k] * weight for k, weight in WEIGHTS.items()}
        points = sum(weighted.values())
        issues = []
        if values["fidelity"] < 80:
            issues.append("工程保真低于 80")
        if points < 7000:
            issues.append("总分低于 70")
        table.append(
            {
                "id": slot,
                "provider": PROVIDERS[mapping[slot]],
                "score": points / 100,
                "eligible": not issues,
                "issues": issues,
                "ratings": values,
                "contributions": {k: v / 100 for k, v in weighted.items()},
            }
        )
    table.sort(key=lambda item: (not item["eligible"], -item["score"]))
    eligible = [v for v in table if v["eligible"]]
    winner = None
    if not eligible:
        status, issues = "below_threshold", ["三家均未达到工程保真和总分要求，保留原稿"]
    elif len(eligible) >= 2 and eligible[0]["score"] == eligible[1]["score"]:
        status, issues = "tie", ["合格首位并列，保留原稿并安排复审"]
    else:
        status, issues = "winner", []
        winner = eligible[0]["id"]
    return {
        "status": status,
        "winner": winner,
        "ranking": table,
        "issues": issues,
        "weights": WEIGHTS,
    }
