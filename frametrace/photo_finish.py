"""Measure local sRGB appearance proxies from human-selected opaque photo patches.

A source label is a declaration by the operator. Image data and EXIF cannot
authenticate provenance, remove scene lighting or recover a physical BRDF.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageCms, ImageFilter, ImageOps

SCHEMA = "frametrace.photo-finish.v1"
SOURCES = ("field-photo", "field-copy", "video-frame", "reference-photo")
MAX_BYTES = 64 * 1024**2
MAX_PIXELS = 64_000_000


class PhotoError(ValueError):
    """Operator-facing error messages without source paths."""


def _linear(n):
    value = n / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _quantile(histogram, q):
    target = max(1, math.ceil(q * sum(histogram)))
    count = 0
    for value, freq in enumerate(histogram):
        count += freq
        if count >= target:
            return value
    raise PhotoError("取样区域无有效像素")


def _box(roi, size):
    if (
        not isinstance(roi, list)
        or len(roi) != 4
        or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in roi)
    ):
        raise PhotoError("取样框须为相对坐标 [左,上,右,下]，范围 0 至 1")
    x0, y0, x1, y1 = [round(v * span) for v, span in zip(roi, size * 2, strict=True)]
    if min(x1 - x0, y1 - y0) < 16:
        raise PhotoError("取样框倒置或短边不足 16 像素")
    return x0, y0, x1, y1


def _measure(image, roi, profile):
    box = _box(roi, image.size)
    patch = image.crop(box)
    if profile:
        patch = ImageCms.profileToProfile(
            patch, profile, ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
    patch.thumbnail((512, 512), Image.Resampling.LANCZOS)
    if min(patch.size) < 10:
        raise PhotoError("取样框长宽比过大")
    channel_med = [_quantile(c.histogram(), 0.5) for c in patch.split()]
    light = patch.convert("L")
    levels = light.histogram()
    pixels = sum(levels)
    center = _quantile(levels, 0.5)
    clipped = (sum(levels[:5]) + sum(levels[251:])) / pixels
    if center < 20 or center > 235 or clipped > 0.1:
        raise PhotoError("取样过暗、过亮或存在明显剪切，请改选中间调区域")
    # Remove low-frequency lighting before measuring the remaining local
    # contrast. Values can include dust, grime, compression and sensor noise.
    radius = max(1.0, min(patch.size) / 16)
    smooth = light.filter(ImageFilter.GaussianBlur(radius))
    residual = ImageChops.subtract(light, smooth, offset=128).histogram()
    spread = (_quantile(residual, 0.90) - _quantile(residual, 0.10)) / center
    threshold = max(6, round(center * 0.06))
    dark = sum(residual[: 129 - threshold]) / pixels
    return {
        "box_px": list(box),
        "sample_px": list(patch.size),
        "rgb": channel_med,
        "luma_p10_p50_p90": [_quantile(levels, q) for q in (0.10, 0.50, 0.90)],
        "clip_fraction": round(clipped, 6),
        "residual_span": round(spread, 6),
        "dark_fraction": round(dark, 6),
        "filter_radius_px": round(radius, 4),
        "dark_threshold": threshold,
    }


def _summarize(patches):
    # Each view votes once, so a larger file or ROI does not dominate.
    rgb = [round(median(item["rgb"][i] for item in patches)) for i in range(3)]
    linear = list(map(_linear, rgb))
    energy = sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
    if energy < 0.002:
        raise PhotoError("取样包含多种强色，无法可靠估计单一颜色")
    return {
        "srgb": "#" + bytes(rgb).hex().upper(),
        "tint_linear": [round(max(0.18, min(2.5, c / energy)), 6) for c in linear],
        "variation": min(0.35, round(median(p["residual_span"] for p in patches), 6)),
        "wear": round(median(p["dark_fraction"] for p in patches), 6),
        "views": len(patches),
    }


def calibrate(sources, base=Path(".")):
    """Process a private manifest; output never includes file paths or camera metadata."""
    if not isinstance(sources, list) or not 1 <= len(sources) <= 16:
        raise PhotoError("请提供 1 到 16 份可信照片")
    records = []
    groups = {}
    seen = set()
    for item in sources:
        if (
            not isinstance(item, dict)
            or set(item) != {"file", "sha256", "source", "regions"}
            or item["source"] not in SOURCES
        ):
            raise PhotoError("需要照片路径、摘要、来源类别和材质取样框")
        regions = item["regions"]
        if (
            not isinstance(regions, dict)
            or not 1 <= len(regions) <= 16
            or any(
                not isinstance(name, str)
                or not re.fullmatch("[a-z][a-z0-9_-]{0,31}", name)
                for name in regions
            )
        ):
            raise PhotoError("材质标识无效，须提供 1 到 16 个取样框")
        if not isinstance(item["file"], str) or not item["file"]:
            raise PhotoError("需要本机照片路径")
        path = base / item["file"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise PhotoError("照片须为不超过 64 MiB 的本地普通文件")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) > MAX_BYTES or digest != item["sha256"] or digest in seen:
            raise PhotoError("照片摘要不符或照片重复")
        seen.add(digest)
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as image:
            # Some cameras store the full-size JPEG and a dependent preview
            # together in an MPO container. Only sample the primary image.
            primary = image.format == "MPO" and image.tell() == 0
            if (
                image.mode != "RGB"
                or (not primary and getattr(image, "n_frames", 1) != 1)
                or image.width * image.height > MAX_PIXELS
                or "transparency" in image.info
            ):
                raise PhotoError("需提供 6400 万像素以内的单帧不透明 RGB 照片")
            icc = image.info.get("icc_profile")
            profile = ImageCms.ImageCmsProfile(io.BytesIO(icc)) if icc else None
            ImageOps.exif_transpose(image, in_place=True)
            patches = {
                name: _measure(image, roi, profile) for name, roi in regions.items()
            }
            for name, patch in patches.items():
                groups.setdefault(name, []).append(patch)
            records.append(
                {
                    "source": item["source"],
                    "sha256": digest,
                    "display_size": list(image.size),
                    "image_selection": "mpo-primary" if primary else "single",
                    "color": "icc-to-srgb" if profile else "assumed-srgb",
                    "regions": patches,
                }
            )
    return {
        "schema": SCHEMA,
        "scope": "photographic_appearance_only",
        "materials": {
            name: _summarize(patches) for name, patches in sorted(groups.items())
        },
        "evidence": records,
    }
