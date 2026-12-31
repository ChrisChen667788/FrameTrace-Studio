"""Bounded local chart rendering with a separate host-only content store."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from ..pipeline_registry.guard import digest, need
from .binding import pages, snapshot
from .common import fields, flag, name, number, outcome, vector


def _chart(samples, colour):
    image = Image.new("RGB", (640, 360), "#131921")
    draw = ImageDraw.Draw(image)
    for y in range(30, 331, 60):
        draw.line((20, y, 620, y), fill="#354050", width=1)
    points = [
        (round(20 + 600 * i / (len(samples) - 1)), 330 - 3 * x)
        for i, x in enumerate(samples)
    ]
    draw.line(points, fill=colour, width=3)
    for x, y in points:
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#f8fafc")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def render(d):
    fields(d, "plan attachment volume mounted free codec samples series", ["expected"])
    plan = snapshot(d["plan"])
    source = pages(d["attachment"])
    volume = name(d["volume"])
    pid = d["plan"]["context"]["project"]
    # User-facing values are aliases. Filesystem paths are bound only by publish().
    slots = {
        key: digest([volume, pid, d["plan"]["context"]["domain"], key])
        for key in ("cache", "models", "outputs")
    }
    warnings = [*plan["issues"], *source["issues"]]
    if any(
        d["attachment"][k] != d["plan"]["context"][k] for k in ("project", "domain")
    ):
        warnings.append("计划与材料不在同一项目域")
    if not flag(d["mounted"]):
        warnings.append("工作盘离线")
    if not flag(d["codec"]):
        warnings.append("缺少 PNG 编码")
    if number(d["free"], 0, 2**54) < 1024**2:
        warnings.append("缓存空间不足")
    series = d["series"]
    need(series in ("solid", "liquid"), "请选择固相或液相")
    samples = [number(x, 0, 100) for x in vector(d["samples"], 256, 2)]
    binding = digest([plan["plan"], source["mapping"], series, samples, slots])
    if d.get("expected", binding) != binding:
        warnings.append("图表、原页或绑定盘已变，请重新预览")
    if warnings:
        return outcome("本地工艺指标图", warnings, slots=slots, artifacts=[])
    raw = _chart(samples, "#efa94f" if series == "solid" else "#16cab6")
    h = hashlib.sha256(raw).hexdigest()
    artifact = {
        "name": h + ".png",
        "mime": "image/png",
        "base64": base64.b64encode(raw).decode("ascii"),
    }
    return outcome(
        "本地工艺指标图",
        slots=slots,
        artifacts=[artifact],
        sha256=h,
        binding=binding,
    )


def publish(trusted_root: Path, d):
    """Host-side only. Reject disconnected roots, never clobber existing masters."""
    result = render(d)
    need(result["state"] == "review", "作业受阻")
    root = trusted_root.resolve(strict=True)
    blob = base64.b64decode(result["artifacts"][0]["base64"])
    need(shutil.disk_usage(root).free > len(blob) + 1024**2, "空间不足")
    folder = root / result["slots"]["outputs"]
    folder.mkdir(mode=0o700, exist_ok=True)
    need(not folder.is_symlink() and folder.is_dir(), "成品目录异常")
    path = folder / result["artifacts"][0]["name"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "render.part"
        with stage.open("xb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(stage, path)
        except FileExistsError:
            need(
                not path.is_symlink()
                and path.is_file()
                and path.stat().st_size == len(blob)
                and path.read_bytes() == blob,
                "已有成品冲突，保留原件",
            )
    return path
