"""Linear, full-float EXR negatives with separate viewing transforms. Requires optional colour extras."""

import errno
import hashlib
import math
import os
import re
import shutil
import uuid

from .cg_render import RESERVE, digest, write
from .fusion import LENGTH, sha

SPACE = "Linear Rec.709"
MAGIC = "ft.negative.v1"
LOOKS = {"AgX", "Standard", "ACES 2.0"}
DISPLAYS = {"sRGB", "Display P3", "Rec.1886"}


def budget(width, height, count, free, channels=4):
    if any(type(n) != int for n in (width, height, count, free, channels)) or not (
        0 < width <= 8192
        and 0 < height <= 8192
        and 1 <= count <= LENGTH
        and channels in (3, 4)
        and free >= 0
    ):
        raise ValueError("分辨率、数量或可用容量不合法")
    raw = width * height * channels * 4
    # Reserve header and staging headroom without assuming any compression.
    each = math.ceil(raw * 1.02) + 2**20
    total = each * (count + 1) + RESERVE
    return {
        "raw_bytes": raw * count,
        "required_free_bytes": total,
        "free_bytes": free,
        "capacity_ok": free >= total,
        "max_frames": min(count, max(0, (free - RESERVE) // each - 1)),
    }


def fill(values):
    import numpy as np

    x = np.asarray(values)
    if (
        x.ndim != 3
        or x.shape[-1] not in (3, 4)
        or not (0 < x.shape[0] <= 8192 and 0 < x.shape[1] <= 8192)
        or x.dtype != np.float32
    ):
        raise ValueError("需要 RGB 或 RGBA 全浮点数据")
    if not np.isfinite(x).all():
        raise ValueError("含无效像素")
    if x.shape[-1] == 4 and ((x[..., 3] < 0).any() or (x[..., 3] > 1).any()):
        raise ValueError("无效遮罩")
    return np.ascontiguousarray(x)


def hash_pixels(values):
    return hashlib.sha256(memoryview(fill(values)).cast("B")).hexdigest()


def window(header):
    import numpy as np

    lo, hi = header["dataWindow"]
    size = tuple(int(hi[k]) - int(lo[k]) + 1 for k in range(2))
    if (
        list(lo) != [0, 0]
        or not all(0 < n <= 8192 for n in size)
        or not np.array_equal(header["dataWindow"], header["displayWindow"])
    ):
        raise ValueError("不可裁边或错位")
    return size


def open_linear(path, tagged=True):
    import OpenEXR as exr

    if (
        path.suffix.lower() != ".exr"
        or path.is_symlink()
        or path.stat().st_size > 1_200_000_000
    ):
        raise ValueError("需要本机 EXR 原件")
    with exr.File(str(path), header_only=True, num_threads=1) as f:
        if len(f.parts) != 1:
            raise ValueError("此路径只接收单层净片")
        h = dict(f.header())
        size = window(h)
        if h["type"] != exr.scanlineimage or h["compression"] not in (
            exr.ZIP_COMPRESSION,
            exr.ZIPS_COMPRESSION,
            exr.PIZ_COMPRESSION,
            exr.NO_COMPRESSION,
        ):
            raise ValueError("非受支持的无损压缩")
        if {c.name for c in h["channels"]} not in (set("RGB"), set("RGBA")) or any(
            c.xSampling != 1 or c.ySampling != 1 for c in h["channels"]
        ):
            raise ValueError("需要同采样的彩色净片")
        if tagged and (
            h.get("ftSchema") != MAGIC
            or h.get("ftSpace") != SPACE
            or h.get("ftAssociation") != "premultiplied"
            or type(h.get("ftFrame")) is not int
            or not 1 <= h["ftFrame"] <= LENGTH
            or not all(
                isinstance(h.get(k), str) and re.fullmatch(r"[0-9a-f]{64}", h[k])
                for k in ("ftSource", "ftPixels")
            )
        ):
            raise ValueError("色域、预乘或来源未声明")
    with exr.File(str(path), num_threads=1) as f:
        channels = f.channels()
        if set(channels) not in ({"RGB"}, {"RGBA"}):
            raise ValueError("通道结构改变")
        rgb = fill(next(iter(channels.values())).pixels).copy()
    if rgb.shape[:2] != size[::-1] or (tagged and h["ftPixels"] != hash_pixels(rgb)):
        raise ValueError("EXR 与像素回执不符")
    return rgb, h


def publish_verified(original, destination):
    """No clobber. On exFAT readers require the receipt, not just a directory entry."""
    try:
        os.link(original, destination)
        return "link"
    except OSError as error:
        if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise
    # Do not replace, truncate or remove a competing writer's file. A failure
    # leaves an unreceipted destination which a later run must explicitly review.
    with original.open("rb") as src, destination.open("xb") as out:
        shutil.copyfileobj(src, out, 1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    if destination.is_symlink() or sha(original) != sha(destination):
        raise ValueError("独占写入后文件不一致，未签发回执")
    return "exclusive_copy"


def store_linear(path, values, frame, source, compression="ZIP"):
    import OpenEXR as exr

    if (
        path.suffix != ".exr"
        or path.is_symlink()
        or path.exists()
        or type(frame) != int
        or not 1 <= frame <= LENGTH
        or not re.fullmatch("[a-f0-9]{64}", source)
    ):
        raise ValueError("请提供新文件、合法帧号和源文件摘要")
    x = fill(values)
    modes = {"ZIP": exr.ZIP_COMPRESSION, "PIZ": exr.PIZ_COMPRESSION}
    if compression not in modes:
        raise ValueError("禁止有损压缩")
    header = {
        "type": exr.scanlineimage,
        "compression": modes[compression],
        "ftSpace": SPACE,
        "ftSchema": MAGIC,
        "ftFrame": frame,
        "ftSource": source,
        "ftPixels": hash_pixels(x),
        "ftAssociation": "premultiplied",
    }
    tmp = path.with_name(f".{uuid.uuid4().hex}.exr")
    try:
        with exr.File(header, {"RGBA" if x.shape[2] == 4 else "RGB": x}) as f:
            f.write(str(tmp))
        y, check = open_linear(tmp)
        if (
            hash_pixels(y) != header["ftPixels"]
            or check["ftFrame"] != frame
            or check["ftSource"] != source
        ):
            raise ValueError("像素不一致，不入库")
        how = publish_verified(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return {
        "frame": frame,
        "source": source,
        "pixel": header["ftPixels"],
        "sha256": sha(path),
        "size": list(x.shape),
        "bytes": path.stat().st_size,
        "publication": how,
    }


def grade(x, ev=0.0, gains=(1, 1, 1), contrast=1.0, saturation=1.0):
    """Non-destructive, scene-linear controls. Keep negative values and superwhites."""
    import numpy as np

    if (
        len(gains) != 3
        or any(
            type(v) not in (float, int) or not math.isfinite(v)
            for v in (ev, *gains, contrast, saturation)
        )
        or not -10 <= ev <= 10
        or not all(0.125 <= v <= 8 for v in gains)
        or not 0.25 <= contrast <= 4
        or not 0 <= saturation <= 3
    ):
        raise ValueError("调色参数越界")
    y = fill(x).copy()
    rgb = y[..., :3]
    a = y[..., 3:4] if y.shape[2] == 4 else 1.0
    rgb *= np.asarray(gains, dtype="f") * (2.0**ev)
    if contrast != 1:
        rgb[:] = rgb * contrast + (0.18 * a) * (1.0 - contrast)
    if saturation != 1:
        gray = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype="f")
        rgb[:] = gray[..., None] * (1.0 - saturation) + rgb * saturation
    return fill(y)


def view_pixels(values, config, display="sRGB", view="AgX", look=None):
    import numpy as np
    import PyOpenColorIO as ocio

    if display not in DISPLAYS or view not in LOOKS:
        raise ValueError("未知监看变换")
    cfg = ocio.Config.CreateFromFile(str(config))
    if cfg.getColorSpace("scene_linear").getName() != SPACE or view not in cfg.getViews(
        display
    ):
        raise ValueError("配置不匹配")
    x = fill(values)
    rgb = np.ascontiguousarray(x[..., :3]).copy()
    if x.shape[2] == 4:
        a = x[..., 3:4]
        rgb = np.divide(rgb, a, out=np.zeros_like(rgb), where=a > 1e-7)
    if look is None:
        proc = cfg.getProcessor(
            SPACE, display, view, ocio.TRANSFORM_DIR_FORWARD
        ).getDefaultCPUProcessor()
    else:
        if (
            view != "AgX"
            or look not in cfg.getLookNames()
            or not look.startswith("AgX - ")
        ):
            raise ValueError("监看风格不匹配")
        display_transform = ocio.DisplayViewTransform(
            src=SPACE, display=display, view=view
        )
        pipeline = ocio.LegacyViewingPipeline()
        pipeline.setDisplayViewTransform(display_transform)
        pipeline.setLooksOverride(look)
        pipeline.setLooksOverrideEnabled(True)
        proc = pipeline.getProcessor(cfg).getDefaultCPUProcessor()
    proc.applyRGB(rgb)
    if not np.isfinite(rgb).all():
        raise ValueError("无效监看结果")
    stats = {
        "ocio": ocio.__version__,
        "display": display,
        "view": view,
        "config_sha256": sha(config),
        "processor": proc.getCacheID(),
        "look": look,
        "outside_pct": round(float(np.mean((rgb < 0) | (rgb > 1))) * 100, 5),
        "alpha": "straight",
    }
    return np.rint(np.clip(rgb, 0, 1) * 255).astype("uint8"), stats


def scopes(values):
    import numpy as np

    x = fill(values)
    rgb = x[..., :3]
    mask = x[..., 3] > 1e-6 if x.shape[2] == 4 else np.ones(x.shape[:2], dtype=bool)
    if not mask.any():
        raise ValueError("没有可见像素")
    p = rgb[mask]
    if x.shape[2] == 4:
        p = p / x[..., 3][mask, None]
    luma = p @ np.array([0.2126, 0.7152, 0.0722], dtype="f")
    return {
        "rgb_min": p.min(axis=0).tolist(),
        "rgb_max": p.max(axis=0).tolist(),
        "luma_p01_p50_p99": np.percentile(luma, [1, 50, 99]).tolist(),
        "negative_pct": float(np.any(p < 0, axis=-1).mean() * 100),
        "over_one_pct": float(np.any(p > 1, axis=-1).mean() * 100),
        "visible_pixels": int(p.shape[0]),
    }


def proof_strip(path, config, dest, controls, display="sRGB", view="AgX"):
    from PIL import Image

    raw, h = open_linear(path)
    adjusted = grade(raw, **controls)
    preview, transform = view_pixels(adjusted, config, display, view)
    label = {
        "frame": h["ftFrame"],
        "source": sha(path),
        "settings": controls,
        "transform": transform,
    }
    dest.mkdir()
    image = dest / "monitor.png"
    with image.open("xb") as f:
        Image.fromarray(preview).save(f, format="PNG")
    doc = {
        **label,
        "look_id": digest(label),
        "output": sha(image),
        "before": scopes(raw),
        "after": scopes(adjusted),
        "signed_off": False,
    }
    write(dest / "look.json", doc)
    return doc


def check_sequence(folder, first, last, source):
    if type(first) != int or type(last) != int or not 1 <= first <= last <= LENGTH:
        raise ValueError("帧范围无效")
    rows = []
    shape = None
    seen = set()
    for n in range(first, last + 1):
        path = folder / f"{n:04}.exr"
        x, h = open_linear(path)
        if (
            h["ftSource"] != source
            or h["ftFrame"] != n
            or (shape is not None and shape != x.shape)
        ):
            raise ValueError("混入别的工程、错序或画幅变化")
        shape = x.shape
        rows.append({"n": n, "hash": sha(path), "repeat": h["ftPixels"] in seen})
        seen.add(h["ftPixels"])
    return {
        "first": first,
        "last": last,
        "shape": list(shape),
        "frames": rows,
        "signed_off": False,
        "source": source,
        "id": digest(rows),
    }
