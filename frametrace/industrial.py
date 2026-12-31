"""Engineering views derived from parameters or a verified current revision.

Coordinates are millimetres in the centred XY plane. None of these reports
approve manufacturing, inspect a physical object or change an existing part.
"""

import csv
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from itertools import combinations
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
import zipfile

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from . import cad
from .store import Stale


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Parse(Strict):
    kind: str
    text: str = Field(max_length=16384)


class Analyze(Strict):
    params: dict
    margin: float = Field(default=2, ge=0, le=5000)
    density: float = Field(default=7.85, gt=0, le=100)
    quantity: int = Field(default=1, ge=1, le=100000)
    price: float = Field(default=0, ge=0, le=1000000)


class Fit(Strict):
    params: dict
    shaft: float = Field(gt=0, le=5000)
    bore_lo: float = Field(ge=-5000, le=5000)
    bore_hi: float = Field(ge=-5000, le=5000)
    shaft_lo: float = Field(ge=-5000, le=5000)
    shaft_hi: float = Field(ge=-5000, le=5000)


class Ref(Strict):
    pid: str = Field(pattern=r"^[0-9a-f]{32}$")
    v: int = Field(ge=1, le=2000000000)


class Mate(Ref):
    other: Ref
    angle: float = Field(ge=-360, le=360)
    threshold: float = Field(ge=0, le=100)


class Measure(Ref):
    text: str = Field(max_length=65536)
    centre: float = Field(ge=0, le=100)
    diameter: float = Field(ge=0, le=100)


class Batch(Ref):
    thicknesses: list[float] = Field(min_length=1, max_length=5)


def _csv(text, headers):
    try:
        rows = list(csv.reader(StringIO(text.lstrip("\ufeff")), strict=True))
    except csv.Error as e:
        raise ValueError("请提供逗号分隔的完整表格。") from e
    if not rows or rows[0] not in headers:
        raise ValueError("请保留导出表头 " + ",".join(headers[0]))
    for i, row in enumerate(rows[1:], 2):
        if len(row) != len(rows[0]):
            raise ValueError(f"第 {i} 行列数不符。")
        yield i, [s.strip() for s in row]


def _decimal(text, i):
    if not re.fullmatch(r"[+-]?\d{1,6}(?:\.\d{1,12})?", text):
        raise ValueError(f"第 {i} 行需要普通十进制数值。")
    return Decimal(text)


def parse(req: Parse):
    template = cad.defaults(req.kind)
    result = {"kind": req.kind, "unit": "mm"}
    aliases = {cad.NAMES[k]: k for k in template if k not in result}
    aliases.update({k: k for k in template if k not in result})
    for i, (field, text, unit) in _csv(req.text, [["field", "value", "unit"]]):
        key = aliases.get(field)
        if not key or key in result:
            raise ValueError(f"第 {i} 行字段未知或重复。")
        num = _decimal(text, i)
        if key in ("hole_count", "rows"):
            if unit != "个" or num != num.to_integral_value():
                raise ValueError(f"第 {i} 行需要整孔数，单位为个。")
            result[key] = int(num)
        else:
            factor = {"mm": Decimal(1), "cm": Decimal(10), "in": Decimal("25.4")}.get(
                unit
            )
            if not factor:
                raise ValueError(f"第 {i} 行单位必须是 mm、cm 或 in。")
            mm = num * factor
            if mm.normalize().as_tuple().exponent < -3:
                raise ValueError(f"第 {i} 行换算后超过三位小数，请人工核实。")
            result[key] = float(mm)
    return cad.validate(result)


def analyze(req: Analyze):
    p = cad.validate(req.params)
    w, h, r, xy = cad.features(p)
    holes = [("centre", 0, 0, r)] + [
        (f"mount-{n}", x, y, p["hole_diameter"] / 2) for n, (x, y) in enumerate(xy, 1)
    ]
    circular = p["kind"] in ("flange", "sleeve")
    gaps = []
    for name, x, y, radius in holes:
        width = (
            w / 2 - math.hypot(x, y)
            if circular
            else min(w / 2 - abs(x), h / 2 - abs(y))
        ) - radius
        gaps.append((round(width, 10), name, "edge"))
    for (a, x, y, r1), (b, u, v, r2) in combinations(holes, 2):
        gaps.append((round(math.hypot(x - u, y - v) - r1 - r2, 10), a, b))
    gaps.sort()
    area = math.pi * (w / 2) ** 2 if circular else w * h
    blank = area * p["thickness"]
    net = (area - sum(math.pi * t[3] ** 2 for t in holes)) * p["thickness"]
    stock = blank * req.density / 1e6 * req.quantity
    return dict(
        margin=req.margin,
        minimum=gaps[0][0],
        checks=len(gaps),
        closest=gaps[:12],
        violations=[g for g in gaps if g[0] < req.margin],
        utilization=net / blank,
        stock_kg=stock,
        net_kg=stock * net / blank,
        scrap_kg=stock * (1 - net / blank),
        cost=round(stock * req.price, 2),
        approved=False,
    )


def fit(req: Fit):
    p = cad.validate(req.params)

    def interval(n, lo, hi):
        base = Decimal(str(n))
        low = base + Decimal(str(lo))
        high = base + Decimal(str(hi))
        if low <= 0 or low > high:
            raise ValueError("极限尺寸必须为正，上偏差不能小于下偏差。")
        return low, high

    b = interval(
        p.get("bore_diameter", p.get("opening_diameter")), req.bore_lo, req.bore_hi
    )
    s = interval(req.shaft, req.shaft_lo, req.shaft_hi)
    low, high = b[0] - s[1], b[1] - s[0]
    label = (
        "间隙"
        if low > 0
        else "过盈"
        if high < 0
        else "过渡"
        if low < 0 < high
        else "接触边界"
    )
    return dict(
        bore=list(map(float, b)),
        shaft=list(map(float, s)),
        minimum=float(low),
        maximum=float(high),
        label=label,
        approved=False,
    )


def verified(store, ref):
    v, p = store.read(ref.pid)
    if v != ref.v:
        raise Stale("工程已有新修订，请重新打开后再操作。")
    if p.kind != "cad":
        raise ValueError("需要已生成的工业零件。")
    state = store.view(ref.pid)
    if (
        state["v"] != v
        or state["status"] != "ready"
        or not state["report"].get("passed")
    ):
        raise ValueError("请先生成当前修订并通过回读。")
    directory = store.root / ref.pid / str(v)
    report = state["report"]
    try:
        for name in ("model.step", "parameters.json"):
            if (
                sha256((directory / name).read_bytes()).hexdigest()
                != report["sha256"][name]
            ):
                raise ValueError("资产文件指纹发生变化，请重新建立修订。")
        if (
            json.loads((directory / "parameters.json").read_bytes()) != p.params
            or json.loads((directory / "inspection.json").read_bytes()) != report
        ):
            raise ValueError("模型、参数与回读报告版本不一致。")
    except (OSError, KeyError) as e:
        raise ValueError("资产回执缺失，请检查版本目录。") from e
    return p, report, directory


HOLES = [
    "feature",
    "x_mm",
    "y_mm",
    "diameter_mm",
    "position_error_mm",
    "diameter_error_mm",
]


def hole_rows(report):
    for c in report["cylinders"]:
        if c["feature"] == "shell":
            continue
        yield [
            c["feature"],
            *c["centre_mm"],
            c["diameter_mm"],
            c["position_error_mm"],
            c["diameter_error_mm"],
        ]


def hole_csv(report):
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(HOLES)
    for name, *values in hole_rows(report):
        writer.writerow([name, *[f"{x:.12f}" for x in values]])
    return buf.getvalue().encode("utf-8-sig")


def measure(req: Measure, report):
    expected = {x[0]: x[1:4] for x in hole_rows(report)}
    result = []
    for i, row in _csv(req.text, [HOLES, HOLES[:4]]):
        key = row[0]
        if key not in expected:
            raise ValueError(f"第 {i} 行特征重复或不属于该版本。")
        x, y, d = map(lambda s: float(_decimal(s, i)), row[1:4])
        if d <= 0:
            raise ValueError(f"第 {i} 行孔径必须为正。")
        nominal = expected.pop(key)
        position = round(math.dist(nominal[:2], [x, y]), 10)
        diameter = round(abs(nominal[2] - d), 10)
        result.append(
            dict(
                feature=key,
                nominal=nominal,
                position=position,
                diameter=diameter,
                within=position <= req.centre and diameter <= req.diameter,
            )
        )
    return dict(
        rows=result,
        missing=list(expected),
        within=not expected and all(r["within"] for r in result),
        approved=False,
    )


def profile(p):
    w, h, r, xy = cad.features(p)
    lines = []

    def put(*pairs):
        for k, value in zip(pairs[::2], pairs[1::2]):
            lines.extend(
                [str(k), f"{value:.12f}" if type(value) is float else str(value)]
            )

    put(
        0,
        "SECTION",
        2,
        "HEADER",
        9,
        "$ACADVER",
        1,
        "AC1015",
        9,
        "$INSUNITS",
        70,
        4,
        0,
        "ENDSEC",
        0,
        "SECTION",
        2,
        "TABLES",
        0,
        "TABLE",
        2,
        "LAYER",
        5,
        "2",
        330,
        "0",
        100,
        "AcDbSymbolTable",
        70,
        4,
    )
    for handle, (name, col) in enumerate(
        [("0", 7), ("PROFILE", 7), ("BORE", 4), ("MOUNT", 3)], 3
    ):
        put(
            0,
            "LAYER",
            5,
            f"{handle:X}",
            330,
            "2",
            100,
            "AcDbSymbolTableRecord",
            100,
            "AcDbLayerTableRecord",
            2,
            name,
            70,
            0,
            62,
            col,
            6,
            "CONTINUOUS",
        )
    put(0, "ENDTAB", 0, "ENDSEC", 0, "SECTION", 2, "ENTITIES")

    def circle(layer, x, y, radius):
        put(
            0,
            "CIRCLE",
            100,
            "AcDbEntity",
            8,
            layer,
            100,
            "AcDbCircle",
            10,
            x,
            20,
            y,
            30,
            0,
            40,
            radius,
        )

    if p["kind"] in ("flange", "sleeve"):
        circle("PROFILE", 0, 0, w / 2)
    else:
        pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
        for (x, y), (u, v) in zip(pts, pts[1:] + pts[:1]):
            put(
                0,
                "LINE",
                100,
                "AcDbEntity",
                8,
                "PROFILE",
                100,
                "AcDbLine",
                10,
                x,
                20,
                y,
                30,
                0,
                11,
                u,
                21,
                v,
                31,
                0,
            )
    circle("BORE", 0, 0, r)
    for x, y in xy:
        circle("MOUNT", x, y, p["hole_diameter"] / 2)
    put(0, "ENDSEC", 0, "EOF")
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def stl(p, directory):
    with cad._LOCK:
        try:
            return cad._kernel().binary_stl(
                p, cad.features(p), directory / "model.step"
            )
        except Exception as exc:
            raise ValueError("派生 STL 失败，请重建零件并核验。") from exc


def mate(first, second, req: Mate):
    if any(r["kind"] != "flange" for r in (first, second)):
        raise ValueError("转位核对只接受两个法兰。")
    a, b = (
        [r[1:4] for r in hole_rows(report) if r[0].startswith("mount-")]
        for report in (first, second)
    )
    if len(a) != len(b):
        raise ValueError("两法兰孔数不同，无法逐孔转位。")
    cos, sin = math.cos(math.radians(req.angle)), math.sin(math.radians(req.angle))
    moved = [[x * cos - y * sin, y * cos + x * sin, d] for x, y, d in b]

    def mapping(shift):
        rows = []
        for i, (x, y, d) in enumerate(a):
            j = (i + shift) % len(a)
            u, v, r = moved[j]
            rows.append(
                dict(
                    a=i + 1,
                    b=j + 1,
                    delta=round(math.hypot(x - u, y - v), 10),
                    diameter_delta=round(abs(d - r), 10),
                )
            )
        return rows

    best = min(
        (mapping(s) for s in range(len(a))),
        key=lambda rows: (max(r["delta"] for r in rows), rows[0]["b"]),
    )
    worst = max(row["delta"] for row in best)
    return dict(
        first=a,
        rotated=moved,
        maximum=worst,
        pairs=best,
        aligned=worst <= req.threshold and all(r["diameter_delta"] == 0 for r in best),
        approved=False,
    )


def variants(p, req: Batch):
    if len(set(req.thicknesses)) != len(req.thicknesses):
        raise ValueError("请移除重复的厚度。")
    plans = [cad.validate(dict(p, thickness=t)) for t in req.thicknesses]
    buf = BytesIO()
    with (
        TemporaryDirectory() as tmp,
        zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z,
    ):
        rows = []
        for n, item in enumerate(plans, 1):
            name = f"part-{n:02d}"
            root = Path(tmp) / name
            report = cad.build(item, root)
            files = {}
            for f in sorted(root.iterdir()):
                content = f.read_bytes()
                files[f.name] = sha256(content).hexdigest()
                z.writestr(f"{name}/{f.name}", content)
            rows.append(
                dict(
                    folder=name,
                    dimensions_mm=report["dimensions_mm"],
                    volume_mm3=report["volume_mm3"],
                    files=files,
                )
            )
        summary = dict(
            count=len(rows),
            items=rows,
            source_revision=req.v,
            kind=p["kind"],
            manufacturing_approved=False,
            note="标称样件，未继承图纸定位、材料与制造审核。",
        )
        z.writestr("index.json", json.dumps(summary, ensure_ascii=False, indent=2))
    return buf.getvalue()


def mount(app, get_store):
    from . import photo_library, source_review

    source_review.mount(app, get_store)
    photo_library.mount(app, get_store)
    router = APIRouter(prefix="/api/industrial")
    gate = BoundedSemaphore(1)
    router.post("/parse")(parse)
    router.post("/analyze")(analyze)
    router.post("/fit")(fit)

    @router.get("/flanges")
    def flanges():
        store = get_store()
        candidates = []
        for item in store.listing():
            if item["kind"] == "cad" and not item.get("archived"):
                state = store.view(item["pid"])
                if (
                    state["status"] == "ready"
                    and state["data"]["params"]["kind"] == "flange"
                ):
                    candidates.append(
                        dict(
                            pid=item["pid"], title=state["data"]["title"], v=state["v"]
                        )
                    )
        return candidates

    @router.get("/{pid}/{v}/{name}")
    def export(pid: str, v: int, name: str):
        if name not in ("holes.csv", "profile.dxf", "preview-mm.stl"):
            raise KeyError()
        p, report, directory = verified(get_store(), Ref(pid=pid, v=v))
        if name == "holes.csv":
            content, mime = hole_csv(report), "text/csv"
        elif name == "profile.dxf":
            content, mime = profile(p.params), "application/dxf"
        else:
            content, mime = stl(p.params, directory), "model/stl"
        return attachment(content, f"R{v}-{name}", mime)

    @router.post("/measure")
    def measurements(req: Measure):
        return measure(req, verified(get_store(), req)[1])

    @router.post("/mate")
    def compare(req: Mate):
        store = get_store()
        return mate(verified(store, req)[1], verified(store, req.other)[1], req)

    @router.post("/batch")
    def batch(req: Batch):
        store = get_store()
        p, _, _ = verified(store, req)
        if p.reference and len(p.pins) < len(p.params) - 2:
            raise ValueError("对照图还有未定位的尺寸，请先复核原规格。")
        if not gate.acquire(blocking=False):
            raise ValueError("已有批量任务，请在完成后再试。")
        try:
            data = variants(p.params, req)
            if store.read(req.pid)[0] != req.v:
                raise Stale("生成期间修订已更新，请重试。")
        finally:
            gate.release()
        return attachment(data, f"R{req.v}-variants.zip", "application/zip")

    app.include_router(router)


def attachment(content, name, mime):
    return Response(
        content,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
