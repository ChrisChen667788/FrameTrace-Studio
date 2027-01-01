"""Lossless cropped EXRs with a beauty layer, auxiliary passes and a pinned display canvas."""

import hashlib
import re
import uuid

from .cg_gate import check
from .cg_negative import DISPLAYS, LOOKS, SPACE, fill, grade, publish_verified
from .cg_render import digest
from .fusion import LENGTH, sha

SCHEMA = "ft.negative.layers.v1"
PASSES = {
    "Beauty": "RGBA",
    "Diffuse": "RGB",
    "Specular": "RGB",
    "Normal": "XYZ",
    "Motion": "XY",
    "Depth": "Z",
    "QC": "Y",
}
MASKS = {"QC.Negative", "QC.AboveOne", "QC.DisplayLow", "QC.DisplayHigh"}
MAX_VALUES = 160_000_000


def bounds(canvas, rect):
    """All arguments are x,y,width,height. Only the canvas origin is fixed."""
    check(
        len(canvas) == 2
        and len(rect) == 4
        and all(type(n) is int for n in (*canvas, *rect)),
        "窗口坐标需为整数",
    )
    w, h = canvas
    x, y, a, b = rect
    check(0 <= x < x + a <= w <= 8192 and 0 <= y < y + b <= h <= 8192, "裁切范围越界")
    return (slice(y, y + b), slice(x, x + a))


def _names(keys):
    check({"Beauty.R", "Beauty.G", "Beauty.B"} <= keys, "缺失净片通道")
    rest = set(keys) - MASKS
    for name, components in PASSES.items():
        group = {name + "." + k for k in components}
        if group & rest:
            check(
                group <= rest or (name == "Beauty" and group - rest == {"Beauty.A"}),
                "图层分量不全",
            )
            rest -= group
    check(not rest, "不支持此图层")


def _metadata(canvas, rect, frame, source, names):
    bounds(canvas, rect)
    check(
        type(frame) is int
        and 1 <= frame <= LENGTH
        and isinstance(source, str)
        and re.fullmatch("[a-f0-9]{64}", source),
        "帧号或源文件摘要错误",
    )
    _names(set(names))
    check(rect[2] * rect[3] * len(names) <= MAX_VALUES, "图层解码预算超限")
    return {
        "canvas": list(canvas),
        "rect": list(rect),
        "frame": frame,
        "source": source,
    }


def _manifest(meta, planes):
    import numpy as np

    hashes = {}
    for key, plane in planes.items():
        check(
            plane.dtype == np.float32
            and plane.shape == tuple(meta["rect"][2:][::-1])
            and np.isfinite(plane).all(),
            "需要同尺寸有限全浮点图层",
        )
        if key == "Beauty.A" or key in MASKS:
            check(plane.min() >= 0 and plane.max() <= 1, "遮罩越界")
        if key == "Depth.Z":
            check(plane.min() >= 0, "深度不可为负")
        hashes[key] = hashlib.sha256(
            memoryview(np.ascontiguousarray(plane)).cast("B")
        ).hexdigest()
    return {**meta, "planes": hashes}


def read_layers(path, expected=None):
    """Return separate float32 planes, without allocating or filling missing canvas pixels."""
    import OpenEXR as exr

    check(
        path.suffix == ".exr"
        and not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= 1_200_000_000,
        "无效分层 EXR",
    )
    if expected is not None:
        check(sha(path) == expected, "分层文件摘要不符")
    with exr.File(str(path), header_only=True, num_threads=1) as f:
        check(len(f.parts) == 1, "只接受单部件多层 EXR")
        h = f.header()
        check(
            h["type"] == exr.scanlineimage
            and h["compression"] in (exr.ZIP_COMPRESSION, exr.PIZ_COMPRESSION)
            and h.get("ftSchema") == SCHEMA
            and h.get("ftSpace") == SPACE
            and h.get("ftAssociation") == "premultiplied",
            "分层 EXR 格式有误",
        )
        check(
            all(ch.xSampling == ch.ySampling == 1 for ch in h["channels"]),
            "图层采样不一致",
        )
        lo, hi = h["displayWindow"]
        check(list(lo) == [0, 0], "画布原点异常")
        canvas = [int(n) + 1 for n in hi]
        (x, y), (x1, y1) = ([int(v) for v in p] for p in h["dataWindow"])
        names = [c.name for c in h["channels"]]
        meta = _metadata(
            canvas,
            [x, y, x1 - x + 1, y1 - y + 1],
            h.get("ftFrame"),
            h.get("ftSource"),
            names,
        )
        pin = h.get("ftLayers")
    with exr.File(str(path), separate_channels=True, num_threads=1) as f:
        planes = {k: v.pixels.copy() for k, v in f.channels().items()}
    check(set(names) == set(planes), "图层改变")
    manifest = _manifest(meta, planes)
    check(pin == digest(manifest), "图层、帧号或窗口校验失败")
    if expected is not None:
        check(sha(path) == expected, "读取期间分层文件改变")
    return planes, manifest


def write_layers(path, canvas, rect, frame, source, planes, compression="ZIP"):
    import numpy as np
    import OpenEXR as exr

    check(
        path.suffix == ".exr" and not path.exists() and not path.is_symlink(),
        "需要新的分层 EXR 文件",
    )
    modes = {"ZIP": exr.ZIP_COMPRESSION, "PIZ": exr.PIZ_COMPRESSION}
    check(compression in modes, "只支持 ZIP 或 PIZ")
    meta = _metadata(canvas, rect, frame, source, planes)
    manifest = _manifest(meta, planes)
    x, y, w, h = rect
    header = {
        "type": exr.scanlineimage,
        "compression": modes[compression],
        "displayWindow": ((0, 0), (canvas[0] - 1, canvas[1] - 1)),
        "dataWindow": ((x, y), (x + w - 1, y + h - 1)),
        "ftFrame": frame,
        "ftSource": source,
        "ftSpace": SPACE,
        "ftAssociation": "premultiplied",
        "ftSchema": SCHEMA,
        "ftLayers": digest(manifest),
    }
    tmp = path.with_name(f".{uuid.uuid4().hex}.exr")
    try:
        with exr.File(
            header, {k: np.ascontiguousarray(v) for k, v in planes.items()}
        ) as f:
            f.write(str(tmp))
        check(read_layers(tmp)[1] == manifest, "图层回读失败")
        pin = sha(tmp)
        mode = publish_verified(tmp, path)
        check(sha(path) == pin, "分层发布摘要异常")
    finally:
        tmp.unlink(missing_ok=True)
    return {**manifest, "sha256": pin, "publication": mode, "signed_off": False}


def insert(base, base_sha, frame, planes, manifest):
    """Replace only the window of an explicitly matched full-size source, never pad with black."""
    import numpy as np

    x = fill(base).copy()
    check(
        manifest["source"] == base_sha
        and manifest["frame"] == frame
        and manifest["canvas"] == [x.shape[1], x.shape[0]],
        "底板来源、帧或画幅不匹配",
    )
    target = bounds(manifest["canvas"], manifest["rect"])
    meta = _metadata(manifest["canvas"], manifest["rect"], frame, base_sha, planes)
    check(_manifest(meta, planes) == manifest, "置入图层与回执不符")
    keys = ["Beauty." + k for k in "RGBA" if "Beauty." + k in planes]
    check(len(keys) == x.shape[2], "净片分量不一致")
    x[target] = np.stack([planes[q] for q in keys], axis=-1)
    return x


def diagnose(values, config, display="sRGB", view="AgX", saturation=1.0, ev=0.0):
    """Return an unmodified premultiplied beauty plus diagnostic channels for the selected look."""
    import numpy as np
    import PyOpenColorIO as ocio

    x = fill(values)
    check(display in DISPLAYS and view in LOOKS, "监看配置不支持")
    cfg = ocio.Config.CreateFromFile(str(config))
    check(
        cfg.getColorSpace("scene_linear").getName() == SPACE
        and view in cfg.getViews(display),
        "监看空间不匹配",
    )
    visible = x[..., 3] > 1e-6 if x.shape[-1] == 4 else np.ones(x.shape[:2], dtype=bool)
    check(visible.any(), "窗口无可见像素")
    proc = cfg.getProcessor(
        SPACE, display, view, ocio.TRANSFORM_DIR_FORWARD
    ).getDefaultCPUProcessor()

    def flags(image):
        rgb = np.ascontiguousarray(image[..., :3]).copy()
        if image.shape[-1] == 4:
            np.divide(rgb, image[..., 3:4], out=rgb, where=visible[..., None])
        rgb[~visible] = 0
        under = (rgb < 0).any(axis=2)
        over = (rgb > 1).any(axis=2)
        luma = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype="f")
        proc.applyRGB(rgb)
        check(np.isfinite(rgb).all() and np.isfinite(luma).all(), "色域监看数值无效")
        return {
            "QC.Y": luma,
            "QC.Negative": under,
            "QC.AboveOne": over,
            "QC.DisplayLow": (rgb < 0).any(axis=2) & visible,
            "QC.DisplayHigh": (rgb > 1).any(axis=2) & visible,
        }

    before = flags(x)
    after = flags(grade(x, saturation=saturation, ev=ev))
    diagnostics = {
        k: {
            "before": int(before[k].sum()),
            "after": int(after[k].sum()),
            "new": int((~before[k] & after[k]).sum()),
        }
        for k in sorted(MASKS)
    }
    planes = {"Beauty." + k: x[..., i] for i, k in enumerate("RGBA"[: x.shape[-1]])}
    planes.update({k: v.astype("f") for k, v in after.items()})
    return planes, {
        "display": display,
        "view": view,
        "config_sha": sha(config),
        "ocio": ocio.__version__,
        "saturation": saturation,
        "ev": ev,
        "visible_pixels": int(visible.sum()),
        "diagnostics": diagnostics,
    }
