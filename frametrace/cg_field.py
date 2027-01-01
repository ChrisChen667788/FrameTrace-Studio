"""Source-bound observations. Evidence class and operator identity are declarations.

Each source has a stable ID and pinned SHA-256. Automatic comparisons deliberately
do not confer sign-off, even where records agree numerically.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

KINDS = {
    "design_pdf",
    "drawing_pdf",
    "nameplate",
    "field_image",
    "scale_record",
    "survey",
    "video_clip",
    "camera_original",
    "time_record",
    "feature_count",
    "tachometer",
    "sieve_csv",
    "drop_record",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(obj, *names):
    require(
        type(obj) is dict and set(obj) == set(names),
        "缺失或未知字段，应有 " + "、".join(names),
    )


def code(word):
    require(
        type(word) is str
        and bool(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", word)),
        "编号格式无效",
    )
    return word


def number(value, low=0, high=1e9):
    require(
        type(value) in (int, float) and low <= value <= high and math.isfinite(value),
        "数值异常或单位超界",
    )
    return float(value)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@dataclass(frozen=True)
class Source:
    id: str
    kind: str
    path: Path
    sha256: str

    def check(self):
        require(
            not self.path.is_symlink()
            and self.path.is_file()
            and 0 < self.path.stat().st_size <= 512 * 1024**2
            and self.sha256 == digest(self.path),
            "来源缺失、不是普通文件、超过 512 MiB 或摘要变化",
        )
        return self

    def as_kind(self, *expected):
        require(self.kind in expected, "原件种类不匹配，不能替代所需证据")
        return self


def witness(src, kind, **facts):
    """A lab/operator statement must bind the observation to its exact source."""
    src.as_kind(kind).check()
    require(src.path.stat().st_size <= 16384, "复核记录过大")

    def strict(entries):
        parsed = dict(entries)
        require(len(parsed) == len(entries), "复核记录存在重复字段")
        return parsed

    data = json.loads(src.path.read_bytes(), object_pairs_hook=strict)
    fields(data, "observer", "kind", "facts")
    code(data["observer"])
    require(
        data["kind"] == kind and data["facts"] == facts, "复核记录字段或来源摘要不符"
    )
    return data["observer"]


def sources(base, items):
    require(type(items) is list and 1 <= len(items) <= 128, "需 1 到 128 份本机证据")
    out = {}
    seen = set()
    for record in items:
        fields(record, "id", "kind", "file", "sha256")
        uid = code(record["id"])
        h = record["sha256"]
        require(
            uid not in out
            and isinstance(h, str)
            and bool(re.fullmatch("[0-9a-f]{64}", h))
            and h not in seen,
            "重复来源或摘要无效",
        )
        require(
            isinstance(record["file"], str)
            and record["file"]
            and code(record["kind"]) in KINDS,
            "路径或原件类别无效",
        )
        path = Path(record["file"])
        if not path.is_absolute():
            require(".." not in path.parts, "相对路径不允许回溯目录")
            path = base / path
        out[uid] = Source(uid, record["kind"], path, h).check()
        seen.add(h)
    return out


def pdf_anchor(src, page, quote):
    """Bind a transcription to a unique, contiguous span of one physical page."""
    from pypdf import PdfReader

    src.as_kind("design_pdf", "drawing_pdf")
    require(
        type(page) is int and page >= 1 and type(quote) is str and len(quote) <= 400,
        "页码或文本错误",
    )
    require(src.path.stat().st_size <= 64 * 1024**2, "文档超过本地解析限额")
    anchor = "".join(quote.split())
    require(len(anchor) >= 5, "引用过短")
    with src.path.open("rb") as f:
        reader = PdfReader(f)
        require(
            not reader.is_encrypted and page <= len(reader.pages), "PDF 加密或页码越界"
        )
        text = "".join(reader.pages[page - 1].extract_text().split())
    require(text.count(anchor) == 1, "引用须在指定页唯一出现")
    return {
        "source": src.id,
        "page": page,
        "offset": text.index(anchor),
        "quote": anchor,
        "page_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "scope": "design_only",
    }


def _single(pattern, text):
    found = re.findall(pattern, text, flags=re.IGNORECASE)
    require(len(found) == 1, "设备字段不唯一或缺少明确单位")
    return found[0]


def _len_mm(dimension, unit):
    result = number(float(dimension), 1e-6) * {"m": 1000, "mm": 1}[unit.lower()]
    return round(result, 6)


def mill_spec(src, table, process, grading):
    """Three excerpts from the same published scheme. No as-built inference."""
    src.as_kind("design_pdf")
    excerpts = []
    for record in (table, process, grading):
        fields(record, "page", "quote")
        excerpts.append(pdf_anchor(src, **record))
    a, b, c = (r["quote"] for r in excerpts)
    require(
        "球磨机" in a and "球磨机" in b and table["page"] != process["page"],
        "请分别定位设备表和球磨机流程",
    )

    def dims(text):
        d, du, length, lu = _single(
            r"[ΦφØ](\d+(?:\.\d+)?)(mm|m)[×x](\d+(?:\.\d+)?)(mm|m)", text
        )
        return [_len_mm(d, du), _len_mm(length, lu)]

    first = dims(a)
    second = dims(b)
    require(first == second, "设备表与工艺段规格冲突，保留原页人工复核")
    power = number(float(_single(r"装机功率(\d+(?:\.\d+)?)kW", b)), 0.001)
    aperture, passing = _single(
        r"磨矿产品细度[-−](\d+(?:\.\d+)?)(?:mm)占(\d+(?:\.\d+)?)%", c
    )
    return {
        "excerpts": excerpts,
        "nominal_diameter_mm": first[0],
        "nominal_length_mm": first[1],
        "rated_kw": power,
        "passing_percent": number(float(passing), 0, 100),
        "sieve_um": round(number(float(aperture), 1e-6) * 1000, 6),
        "scope": "design_only",
        "working_diameter_mm": None,
        "p80_um": None,
    }


def photo(src):
    src.as_kind("field_image", "nameplate")
    with Image.open(src.path, formats=["JPEG", "PNG"]) as im:
        require(im.width * im.height <= 64_000_000, "照片过大")
        orientation = im.getexif().get(274, 1)
        require(orientation in range(1, 9), "方向标记无效")
        ImageOps.exif_transpose(im, in_place=True)
        return {
            "source": src.id,
            "display_size": list(im.size),
            "orientation": orientation,
            "scope": "pixels_only",
        }


def segment(observation, size):
    fields(observation, "plane", "points")
    code(observation["plane"])
    pts = observation["points"]
    require(type(pts) is list and len(pts) == 2, "需要两个标注点")
    for pt in pts:
        require(type(pt) is list and len(pt) == 2, "每点需要 x、y")
        for v, s in zip(pt, size, strict=True):
            number(v, 0, s - 1)
    length = math.dist(*pts)
    require(length >= 4, "线段太短")
    return length


def measure(src, feature, *, scale=None):
    """Bound worst-case endpoint errors for two same-plane image segments.

    This assumes a rectified image. It does not estimate lens distortion,
    perspective, parallax, out-of-plane displacement or uncertainty of focus.
    """
    meta = photo(src.as_kind("field_image"))
    size = meta["display_size"]
    span = segment(feature, size)
    out = {**meta, "trace": feature, "span_px": round(span, 5), "interval_mm": None}
    if scale is None:
        return out
    fields(
        scale,
        "record",
        "line",
        "length_mm",
        "tolerance_mm",
        "point_error_px",
        "rectified",
    )
    witness(
        scale["record"],
        "scale_record",
        sha256=src.sha256,
        **{k: v for k, v in scale.items() if k != "record"},
    )
    fields(scale["line"], "plane", "points")
    require(
        scale["rectified"] is True and feature["plane"] == scale["line"].get("plane"),
        "需校正影像及同平面量尺",
    )
    baseline = segment(scale["line"], size)
    require(
        sorted(feature["points"]) != sorted(scale["line"]["points"]),
        "不能把待测线段本身作为量尺",
    )
    e = 2 * number(scale["point_error_px"], 0.01, min(span, baseline) * 0.45)
    length = number(scale["length_mm"], 1e-5)
    u = number(scale["tolerance_mm"], 0, length * 0.5)
    require(baseline >= 10 * e, "量尺像素跨度不足")
    return {
        **out,
        "scope": "operator_rectified_estimate",
        "scale_record": scale["record"].id,
        "scale_px": round(baseline, 5),
        "estimate_mm": span * length / baseline,
        "interval_mm": [
            (span - e) * (length - u) / (baseline + e),
            (span + e) * (length + u) / (baseline - e),
        ],
    }


def reconcile(feature_views, survey, mm, uncertainty_mm):
    """Intersect independent same-feature observation ranges with a survey."""
    survey.as_kind("survey")
    mm = number(mm, 0.001)
    tol = number(uncertainty_mm, 0, mm * 0.5)
    require(
        type(feature_views) is list and 2 <= len(feature_views) <= 40,
        "至少两份独立视图",
    )
    ids = set()
    low, high = mm - tol, mm + tol
    offsets = {}
    for v in feature_views:
        require(
            v["scope"] == "operator_rectified_estimate"
            and v["source"] not in ids
            and v["trace"]["plane"] == feature_views[0]["trace"]["plane"],
            "需独立有尺同基准视图",
        )
        ids.add(v["source"])
        low = max(low, v["interval_mm"][0])
        high = min(high, v["interval_mm"][1])
        offsets[v["source"]] = v["estimate_mm"] - mm
    witness(
        survey,
        "survey",
        views=sorted(ids),
        plane=feature_views[0]["trace"]["plane"],
        mm=mm,
        uncertainty_mm=tol,
    )
    return {
        "survey": survey.id,
        "views": sorted(ids),
        "offsets_mm": [offsets[k] for k in sorted(ids)],
        "consistent": low <= high,
        "overlap_mm": [low, high] if low <= high else None,
        "scope": "survey_comparison_only",
    }


def plate_region(src, region):
    """Record an unresolved plate without promoting a partial logo to identity."""
    meta = photo(src.as_kind("nameplate"))
    require(type(region) is list and len(region) == 4, "请定位铭牌")
    for v, s in zip(region, meta["display_size"] * 2, strict=True):
        number(v, 0, s)
    require(
        min(region[2] - region[0], region[3] - region[1]) >= 16, "铭牌取样框过小或倒置"
    )
    return {
        **meta,
        "region": region,
        "scope": "unresolved_plate",
        "kw": None,
        "equipment": None,
    }


def plate_comparison(src, spec, *, region, readings):
    """Compare two independent transcriptions of one identified nameplate."""
    meta = plate_region(src, region)
    require(type(readings) is list and len(readings) == 2, "铭牌必须独立复读")
    for row in readings:
        fields(row, "observer", "equipment", "kw", "legible")
        code(row["observer"])
        code(row["equipment"])
        require(row["legible"] is True, "铭牌不可读")
        number(row["kw"], 0.001)
    a, b = readings
    require(
        a["observer"] != b["observer"]
        and a["equipment"] == b["equipment"]
        and a["kw"] == b["kw"],
        "设备或铭牌转录不一致",
    )
    return {
        **meta,
        "region": region,
        "equipment": a["equipment"],
        "kw": a["kw"],
        "delta_kw": a["kw"] - spec["rated_kw"],
        "scope": "manual_transcription_only",
    }
