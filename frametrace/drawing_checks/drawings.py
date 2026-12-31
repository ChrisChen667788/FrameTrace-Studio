"""Drawing intake. Geometry proposals never release a model by themselves."""

import base64
import hashlib
import itertools
import math
import re
import unicodedata
from io import BytesIO

from PIL import Image, ImageFilter, ImageOps

from .. import receipts
from ..industrial_review.common import (
    digest,
    fields,
    ident,
    integer,
    items,
    need,
    number,
    outcome,
    vector,
)


def text(s, n=120):
    need(type(s) is str and 0 < len(s) <= n, "文字长度无效")
    return unicodedata.normalize("NFKC", s).strip()


def heading(d):
    fields(d, "text")
    body = text(d["text"], 16000)
    join = r"[ \t]*[:=]?[ \t]*"
    rules = {
        "drawing": (
            r"图样编号|图号|drawing[ \t]+no\.?|dwg\.?(?:[ \t]+no\.?)?",
            r"[a-z0-9][a-z0-9_.-]{0,63}",
        ),
        "revision": (r"修订版?|版本|版次|rev(?:ision)?\.?", r"[a-z0-9_.-]{1,16}"),
        "unit": (r"单位|units?", r"mm|cm|in|m|毫米|厘米|米|英寸"),
        "projection": (
            r"投影(?:法)?|projection",
            r"第?[一三13]角(?:投影)?法?|first(?:[ -]angle)?|third(?:[ -]angle)?",
        ),
        "scale": (r"比例|scale", r"[0-9]{1,6}[ \t]*[:/][ \t]*[0-9]{1,6}"),
    }
    result = {}
    spans = {}
    issues = []
    for name, (label, pattern) in rules.items():
        found = []
        for match in re.finditer(
            r"(?<![A-Za-z0-9])(?:"
            + label
            + r")"
            + join
            + "("
            + pattern
            + r")(?![\w.-])",
            body,
            re.IGNORECASE,
        ):
            raw = match[1]
            value = raw.upper()
            if name == "projection":
                value = (
                    "first" if re.search("一|1|first", raw, re.IGNORECASE) else "third"
                )
            elif name == "unit":
                value = {"毫米": "mm", "厘米": "cm", "米": "m", "英寸": "in"}.get(
                    raw, raw.lower()
                )
            elif name == "scale":
                a, b = map(int, re.split("[:/]", raw))
                need(a * b > 0, "缩放比例不能为零")
                value = f"{a}:{b}"
            found.append({"span": list(match.span(1)), "value": value})
        spans[name] = found
        values = {r["value"] for r in found}
        if len(values) != 1:
            issues.append(name)
        else:
            result[name] = values.pop()
    return outcome(
        issues,
        metadata=result,
        candidates=spans,
        scope="含中文或英文标签的标题栏候选。坐标对应 NFKC 规范化文本，字段歧义不自动签认。",
    )


def _box(v):
    x, y, r, b = vector(v, 4)
    need(x < r and y < b, "矩形框为空或反向")
    return x, y, r, b


def scan(d):
    fields(d, "png_base64 crop_px score calibration")
    encoded = d["png_base64"]
    need(type(encoded) is str and len(encoded) <= 2_000_000, "图片过大")
    original = base64.b64decode(encoded, validate=True)
    try:
        with Image.open(BytesIO(original), formats=["PNG"]) as image:
            need(image.width * image.height <= 4_000_000, "限制 400 万像素")
            x, y, r, b = _box(d["crop_px"])
            need(
                0 <= x
                and 0 <= y
                and r <= image.width
                and b <= image.height
                and all(type(i) is int for i in (x, y, r, b)),
                "裁切区域越界",
            )
            roi = image.crop((x, y, r, b)).convert("L")
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError("PNG 无法读取") from e
    need(min(roi.size) >= 16 and max(roi.size) <= 1024, "裁切范围须在16–1024像素")
    # Search for the maximum horizontal projection energy of text baselines.
    thumb = roi.copy()
    thumb.thumbnail((192, 192))

    def energy(angle):
        img = thumb.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        rows = ImageOps.invert(img).resize((1, img.height), Image.Resampling.BOX)
        return sum(x * x for x in rows.tobytes())

    values = [(energy(t / 2), -abs(t), t / 2) for t in range(-20, 21)]
    high, _, theta = max(values)
    corrected = ImageOps.autocontrast(
        roi.rotate(theta, Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    ).filter(ImageFilter.UnsharpMask())
    content = BytesIO()
    corrected.save(content, format="PNG")
    score = number(d["score"], 0, 1)
    indices = set()
    results = []
    for rec in items(d["calibration"], 2048, 0):
        fields(rec, "id score correct")
        key = ident(rec["id"])
        need(
            key not in indices and type(rec["correct"]) is bool,
            "校准记录重复或缺少真值",
        )
        indices.add(key)
        if min(9, int(10 * number(rec["score"], 0, 1))) == min(9, int(score * 10)):
            results.append(rec["correct"])
    n = len(results)
    interval = None
    if n:
        z = 1.959963984540054
        p = sum(results) / n
        c = (p + z * z / (2 * n)) / (1 + z * z / n)
        h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        interval = [max(0, c - h), min(1, c + h)]
    issues = []
    if n < 10:
        issues.append("相同分值档校准样本不足")
    if not high or high == min(values)[0] or abs(theta) >= 10:
        issues.append("纠偏峰值缺失或达到搜索边界")
    return outcome(
        issues,
        uncertain=bool(issues),
        original_sha256=hashlib.sha256(original).hexdigest(),
        rotation_deg=theta,
        processed_png=base64.b64encode(content.getvalue()).decode(),
        raw_score=score,
        bucket_count=n,
        wilson_95=interval,
        scope="保留源图摘要，派生图仅含选区。区间表示输入校准集所在十分档的命中比例，不代表单张识别准确率。",
    )


def leaders(d):
    fields(d, "views feature radius_px")
    feature = ident(d["feature"])
    gate = number(d["radius_px"], 0.01, 1000)
    names = set()
    observations = []
    projections = set()
    for row in items(d["views"], 12):
        fields(row, "view projection marks leader_px label")
        name = ident(row["view"])
        need(
            name not in names and row["projection"] in ("first", "third"),
            "视图重复或投影法不明",
        )
        names.add(name)
        projections.add(row["projection"])
        points = [vector(p, 2) for p in items(row["leader_px"], 64, 2)]
        need(all(p != q for p, q in itertools.pairwise(points)), "引线节点重合")
        ids = set()
        candidates = []
        for mark in items(row["marks"], 512):
            fields(mark, "id centre_px radius_px")
            k = ident(mark["id"])
            need(k not in ids, "候选孔重复")
            ids.add(k)
            error = abs(
                math.dist(points[-1], vector(mark["centre_px"], 2))
                - number(mark["radius_px"], 0.01, 1e6)
            )
            if error <= gate:
                candidates.append(k)
        need(candidates == [feature], "引线端点未唯一指向指定孔边")
        m = re.fullmatch(
            r"(?:(\d{1,3})\s*[x×-]\s*)?[Ø⌀Φ]\s*(\d+(?:\.\d+)?)\s*([A-Za-z]\d{1,2})?\s*(?:±\s*(\d+(?:\.\d+)?))?\s*(?:(通孔|THRU)|(?:深|↧)\s*(\d+(?:\.\d+)?))",
            text(row["label"]),
        )
        need(m, "孔注须给出直径和通孔或明确孔深")
        count, diam, fit, tol, through, depth = m.groups()
        record = {
            "count": integer(int(count or 1), 1, 999),
            "diameter_mm": number(float(diam), 1e-9),
            "fit": fit,
            "tolerance_mm": None if not tol else number(float(tol), 0),
            "depth_mm": None if through else number(float(depth), 1e-9),
        }
        observations.append({"view": name, "feature": feature, "measurements": record})
    issues = []
    if len(projections) > 1:
        issues.append("多视图投影法冲突")
    if any(q["measurements"]["tolerance_mm"] is None for q in observations):
        issues.append("缺数值公差，配合代号不能直接替代")
    for key in observations[0]["measurements"]:
        if len({obs["measurements"][key] for obs in observations}) > 1:
            issues.append(f"{key} 视图不一致")
    return outcome(
        issues,
        observations=observations,
        scope="按引线末端到圆轮廓的像素距离关联。未从光栅图自动识别引线，不查配合表。",
    )


def compare_views(d):
    need(len(d["views"]) >= 2, "至少需要两幅视图")
    return leaders(d)


def selection(d):
    fields(d, "page pan_px zoom drag_px rows notes")
    page = integer(d["page"], 1)
    u, v = vector(d["pan_px"], 2)
    zoom = number(d["zoom"], 0.01, 100)
    x, y, r, b = vector(d["drag_px"], 4)
    x, r = sorted([(x - u) / zoom, (r - u) / zoom])
    y, b = sorted([(y - v) / zoom, (b - v) / zoom])
    need(x < r and y < b, "请拖动框选")
    rows = {}
    chosen = []
    for row in items(d["rows"], 2048):
        fields(row, "id page rect value reference")
        k = ident(row["id"])
        need(k not in rows, "尺寸号重复")
        l, t, right, bottom = _box(row["rect"])
        rows[k] = {
            "id": k,
            "delta": number(row["value"]) - number(row["reference"]),
            "notes": [],
        }
        if (
            integer(row["page"], 1) == page
            and max(x, l) < min(right, r)
            and max(t, y) < min(b, bottom)
        ):
            chosen.append(rows[k])
    ids = set()
    for n in items(d["notes"], 4096, 0):
        fields(n, "id row author note")
        key = ident(n["id"])
        need(key not in ids and ident(n["row"]) in rows, "批注重复或未关联尺寸")
        ids.add(key)
        rows[n["row"]]["notes"].append(
            {"id": key, "author": ident(n["author"]), "note": text(n["note"], 500)}
        )
    return outcome(
        [],
        box=[x, y, r, b],
        selected=chosen,
        scope="页面与缩放平移坐标换算，按相交范围选择并归并批注。",
    )


def signatures(d, ctx=None):
    """Only a host-supplied project context can resolve trust. No client key registry."""
    fields(d, "project revision original_sha256 feature readings")
    need(re.fullmatch("[0-9a-f]{64}", d["original_sha256"]), "图纸摘要无效")
    rows = items(d["readings"], 2, 2)
    for rec in rows:
        fields(rec, "diameter_mm tolerance_mm signature")
        number(rec["diameter_mm"], 1e-9)
        number(rec["tolerance_mm"], 0)
    values = [{k: v for k, v in row.items() if k != "signature"} for row in rows]
    payload = {
        "kind": "ft-drawing/1",
        "project": ident(d["project"]),
        "revision": integer(d["revision"]),
        "source": d["original_sha256"],
        "feature": ident(d["feature"]),
        "readings": values,
    }
    issues = []
    if values[0] != values[1]:
        issues.append("双录尺寸不一致")
    if ctx is None or any(r["signature"] is None for r in rows):
        issues.append("缺服务器工程上下文或独立签名")
    elif not issues:
        need(
            ctx.pid == payload["project"] and ctx.v == payload["revision"],
            "工程或版次不匹配",
        )
        registry = receipts.registry(ctx)
        people = [
            receipts.validate(registry, payload, r["signature"], role)
            for role, r in zip(("drawing-entry", "drawing-review"), rows)
        ]
        need(people[0] != people[1], "双录须由独立责任人签署")
    return outcome(
        issues,
        uncertain=bool(issues),
        payload=payload,
        digest=digest(payload),
        released_candidate=None if issues else values[0],
        scope="仅服务器上下文可复核名册与签名。客户端只能准备离线签认内容。",
    )
