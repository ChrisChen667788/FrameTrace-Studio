"""Read-only drawing checks indexed by the original work-order numbers."""

import base64
import json
import math
from copy import deepcopy
from io import BytesIO

from PIL import Image, ImageDraw

from ..industrial_review.common import digest, need
from . import assembly, drawings, metrology
from .formats import inspect_asset

_OPS = {
    14: assembly.selection,
    31: assembly.migration,
    35: inspect_asset,
    57: drawings.heading,
    58: drawings.scan,
    59: drawings.leaders,
    60: drawings.signatures,
    61: drawings.selection,
    62: drawings.compare_views,
    66: assembly.overlay,
    70: metrology.profile,
    72: assembly.recover,
    82: metrology.dial,
    93: assembly.snapshot,
    99: assembly.overlay,
}


def run(n: int, data: dict) -> dict:
    need(type(n) is int and n in _OPS and type(data) is dict, "未知工单或参数类型错误")
    try:
        source = digest(data)
        result = _OPS[n](data)
        result.update(operation=n, source_sha256=source)
        json.dumps(result, allow_nan=False)
        return result
    except (
        KeyError,
        TypeError,
        IndexError,
        RecursionError,
        ArithmeticError,
        UnicodeError,
        AttributeError,
    ) as exc:
        raise ValueError("请检查字段、单位、视图和部件代号") from exc


def _fixture():
    thumb = Image.new("L", (160, 96), 255)
    pen = ImageDraw.Draw(thumb)
    for y in (16, 30, 44, 58, 72):
        pen.line((10, y, 150, y), fill=0, width=2)
    stream = BytesIO()
    thumb.rotate(5, fillcolor=255).save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode()


def examples() -> dict[int, dict]:
    nodes = {
        "project": "A",
        "revision": "R1",
        "parts": [
            {
                "id": "root",
                "parent": None,
                "material_ref": "P1",
                "status": "checked",
                "axis": [0, 0, 1],
                "origin_mm": [10, 0, 0],
                "angle_deg": 90,
                "features": [],
            },
            {
                "id": "rod",
                "parent": "root",
                "material_ref": "P2",
                "status": "checked",
                "axis": [0, 0, 1],
                "origin_mm": [10, 0, 0],
                "angle_deg": 0,
                "features": [{"id": "H1", "xyz_mm": [5, 0, 0]}],
            },
        ],
    }
    before = {
        "part": "P2",
        "unit": "mm",
        "origin": [10, 0, 0],
        "holes": [{"id": "H1", "centre": [5, 0, 0], "diameter": 8}],
    }
    after = {
        "part": "P2",
        "unit": "cm",
        "origin": [1, 0, 0],
        "holes": [{"id": "H1", "centre": [0.5, 0, 0], "diameter": 0.8}],
    }
    archived = deepcopy(before)
    archived["holes"].append({"id": "H2", "centre": [15, 0, 0], "diameter": 8})
    step = "ISO-10303-21;HEADER;ENDSEC;DATA;#1=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));ENDSEC;END-ISO-10303-21;"
    linked = {
        "feature": "H1",
        "radius_px": 2,
        "views": [
            {
                "view": v,
                "projection": "first",
                "marks": [{"id": "H1", "centre_px": [x, 100], "radius_px": 12}],
                "leader_px": [[10, 10], [40, 10], [x, 88]],
                "label": "2×Ø8 H7 ±0.02 深12",
            }
            for v, x in (("front", 150), ("top", 230))
        ],
    }
    overlay = {
        "assembly": deepcopy(nodes),
        "part": "rod",
        "feature": "H1",
        "local_measured_mm": [5.01, 0, 0],
        "tolerance_mm": 0.02,
        "step_mm": 2,
        "ticks": 6,
        "direction": [1, 0, 0],
        "camera": {
            "matrix": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 50], [0, 0, 0, 1]],
            "projection": [
                [0.01, 0, 0, 0],
                [0, 0.01, 0, 0],
                [0, 0, -0.01, 0],
                [0, 0, 0, 1],
            ],
        },
    }
    return {
        14: {
            "old": deepcopy(nodes),
            "current": deepcopy(nodes),
            "part": "rod",
            "feature": "H1",
        },
        31: {"before": deepcopy(before), "after": after, "threshold_mm": 0.00001},
        35: {"format": "step", "data_b64": base64.b64encode(step.encode()).decode()},
        57: {
            "text": "图号：FT-205  |  REV. B  |  投影法 第一角法\n比例 １：２  |  单位 mm"
        },
        58: {
            "png_base64": _fixture(),
            "crop_px": [0, 0, 160, 96],
            "score": 0.93,
            "calibration": [
                {"id": f"demo{i}", "score": 0.95, "correct": i != 0} for i in range(12)
            ],
        },
        59: deepcopy(linked),
        62: linked,
        60: {
            "project": "A",
            "revision": 2,
            "original_sha256": digest("demo"),
            "feature": "H1",
            "readings": [
                {"diameter_mm": 8, "tolerance_mm": 0.02, "signature": None}
                for _ in range(2)
            ],
        },
        61: {
            "page": 1,
            "pan_px": [10, 10],
            "zoom": 2,
            "drag_px": [100, 80, 12, 20],
            "rows": [
                {
                    "id": "a",
                    "page": 1,
                    "rect": [10, 10, 15, 20],
                    "value": 8.1,
                    "reference": 8,
                },
                {
                    "id": "b",
                    "page": 2,
                    "rect": [10, 10, 15, 20],
                    "value": 7,
                    "reference": 8,
                },
            ],
            "notes": [
                {"id": "n1", "row": "a", "author": "review1", "note": "请核对原始视图"},
                {
                    "id": "n2",
                    "row": "a",
                    "author": "review2",
                    "note": "存在 0.1 mm 差异",
                },
            ],
        },
        66: deepcopy(overlay),
        70: {
            "station_mm": [
                {
                    "z": z,
                    "points_xy": [
                        [r * math.cos(math.pi * j / 8), r * math.sin(math.pi * j / 8)]
                        for j in range(16)
                    ],
                }
                for z, r in ((0, 8), (10, 7), (20, 6))
            ],
            "start_radius_mm": 8,
            "end_radius_mm": 6,
            "tolerance_mm": 0.02,
            "position_tol_mm": 0.03,
            "axis_tol_deg": 0.05,
        },
        72: {
            "archive": archived,
            "archive_sha256": digest(archived),
            "current": before,
            "locked_holes": ["H1"],
            "blocked_revisions": [],
        },
        82: {
            "camera": "cam1",
            "glass": "G1",
            "centre_px": [100, 100],
            "clockwise": True,
            "marks": [
                {"xy": [0, 100], "value": 0},
                {"xy": [100, 0], "value": 40},
                {"xy": [200, 100], "value": 100},
            ],
            "pointer_px": [180, 20],
            "checks": [{"xy": [40, 40], "value": 20}, {"xy": [160, 40], "value": 70}],
            "tolerance": 0.1,
        },
        93: nodes,
        99: overlay,
    }
