"""Operation 27: verify object-index, camera-space Z and specular passes at landmarks."""

import base64
import hashlib
import io
import math

from PIL import Image

from ..industrial_review.common import (
    fields,
    ident,
    integer,
    items,
    need,
    number,
    vector,
)


def _pass(payload, bits):
    fields(payload, "sha256 png")
    data = payload["png"]
    need(type(data) is str and 0 < len(data) <= 8_000_000, "图层缺失或过大")
    raw = base64.b64decode(data, validate=True)
    need(hashlib.sha256(raw).hexdigest() == payload["sha256"], "图层摘要不符")
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG",)) as source:
            need(
                source.size == (1920, 1080)
                and source.n_frames == 1
                and source.mode == ("L" if bits == 8 else "I;16"),
                "图层须为单帧 1080p 单通道指定整数位深",
            )
            source.load()
            return source.copy()
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("图层损坏") from exc


def _sample(images, xy, expected, depth):
    px, py = map(math.floor, xy)
    need(2 <= px < 1918 and 2 <= py < 1078, "五像素采样窗超出成片")
    labels, z, reflection = images
    counts = {
        "no_hit": 0,
        "wrong_part": 0,
        "foreground": 0,
        "behind": 0,
        "glare": 0,
        "clear": 0,
    }
    for x in range(px - 2, px + 3):
        for y in range(py - 2, py + 3):
            k = (x, y)
            obj = labels.getpixel(k)
            distance = z.getpixel(k)
            if not distance or not obj:
                counts["no_hit"] += 1
                continue
            if obj != expected:
                counts["wrong_part"] += 1
            if distance < depth - 2:
                counts["foreground"] += 1
            if distance > depth + 2:
                counts["behind"] += 1
            if reflection.getpixel(k) >= 192:
                counts["glare"] += 1
            if (
                obj == expected
                and abs(distance - depth) <= 2
                and reflection.getpixel(k) < 192
            ):
                counts["clear"] += 1
    return counts


def evaluate(spec, cams, observations, markers, source, points):
    fields(spec, "parts views focus_marker")
    parts = spec["parts"]
    need(
        type(parts) is dict
        and set(parts) == {ident(v["part"]) for v in markers.values()},
        "缺少部件与对象通道的对应关系",
    )
    need(
        len({integer(n, 1, 65535) for n in parts.values()}) == len(parts),
        "对象通道编号重复",
    )
    target = ident(spec["focus_marker"])
    need(target in markers, "焦点标记不存在")
    seen = set()
    problems = []
    focus = []
    details = []
    for section in items(spec["views"], 8, 8):
        fields(section, "name frame revision unit_m focus_m object_id z_mm specular")
        name = ident(section["name"])
        need(name in cams and name not in seen, "图层机位重复或不存在")
        seen.add(name)
        cam = cams[name]
        need(
            section["revision"] == source and integer(section["frame"]) == cam["frame"],
            "图层版本或切点错误",
        )
        scale = number(section["unit_m"], 1e-9, 1e6)
        focus_m = number(section["focus_m"], 1e-6, 1e6)
        acq = observations.get(name, {}).get("acquisition")
        if acq is not None:
            need(
                acq["unit_m"] == scale and abs(acq["focus"] * scale - focus_m) <= 1e-4,
                "回读与图层单位或焦点不符",
            )
        matrix = cam["matrix"]
        zaxis = [row[2] for row in matrix[:3]]
        centre = [row[3] for row in matrix[:3]]
        images = [
            _pass(section[key], bits)
            for key, bits in (("object_id", 16), ("z_mm", 16), ("specular", 8))
        ]
        for key, marker in markers.items():
            local = [x - y for x, y in zip(centre, vector(marker["xyz"]))]
            depth = math.sumprod(zaxis, local) * scale * 1000
            need(0 < depth <= 65535, "标记超出 Z 通道量程")
            if key == target:
                error = abs(focus_m - depth / 1000)
                focus.append(
                    {
                        "frame": cam["frame"],
                        "name": name,
                        "focus_m": focus_m,
                        "target_m": depth / 1000,
                        "delta_m": error,
                    }
                )
                if error > 0.02 + 1e-9:
                    problems.append(f"{name} 动态焦点偏离目标超过 20 mm")
            counts = _sample(images, points[(name, key)], parts[marker["part"]], depth)
            if counts["clear"] < 25:
                hits = " ".join(k for k, v in counts.items() if k != "clear" and v)
                problems.append(f"{name} · {key} 区域需复核 {hits}")
            details.append(
                {
                    "camera": name,
                    "marker": key,
                    "part": marker["part"],
                    "expected_z_mm": depth,
                    "counts": counts,
                }
            )
    return {
        "focus": sorted(focus, key=lambda k: k["frame"]),
        "samples": details,
        "issues": problems,
        "scope": "仅在声明的平坦标记邻域复核 5×5 像素。对象编号、轴向 Z 与高光均依赖已配准的渲染分层。高光阈值只提示人工复看，不能认定材质失真。",
    }
