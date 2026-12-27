"""Millimetre through-hole components. No external geometry or scripts are run."""

from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock


_FLANGE = dict(
    kind="flange",
    unit="mm",
    outer_diameter=140,
    bore_diameter=64,
    thickness=16,
    pitch_diameter=108,
    hole_diameter=11,
    hole_count=8,
)
_PANEL = dict(
    kind="panel",
    unit="mm",
    width=160,
    height=100,
    thickness=6,
    opening_diameter=52,
    hole_diameter=6.5,
    edge_x=12,
    edge_y=12,
)
_SLEEVE = dict(
    kind="sleeve", unit="mm", outer_diameter=40, bore_diameter=20, thickness=50
)
_RAIL = dict(
    kind="rail",
    unit="mm",
    width=160,
    height=100,
    thickness=6,
    opening_diameter=52,
    hole_diameter=6.5,
    edge_x=12,
    rows=5,
    row_pitch=16,
)
_LOCK = RLock()
SCHEMAS = {"flange": _FLANGE, "panel": _PANEL, "rail": _RAIL, "sleeve": _SLEEVE}
NAMES = {
    "outer_diameter": "外径",
    "bore_diameter": "中心孔直径",
    "thickness": "厚度",
    "pitch_diameter": "分度圆直径",
    "hole_diameter": "安装孔直径",
    "hole_count": "安装孔数量",
    "width": "板宽",
    "height": "板高",
    "opening_diameter": "中心开孔直径",
    "edge_x": "水平孔心边距",
    "edge_y": "垂直孔心边距",
    "unit": "单位",
    "rows": "每侧孔数",
    "row_pitch": "孔列节距",
}


def defaults(kind="flange"):
    if not isinstance(kind, str) or kind not in SCHEMAS:
        raise ValueError("请选择法兰、仪器面板、轴套或多孔仪表板。")
    return SCHEMAS[kind].copy()


def features(p):
    """Return (width, height, centre hole radius, mount centres) in source mm."""
    if p["kind"] == "sleeve":
        return p["outer_diameter"], p["outer_diameter"], p["bore_diameter"] / 2, []
    if p["kind"] == "rail":
        dx = p["width"] / 2 - p["edge_x"]
        mid = (p["rows"] - 1) / 2
        return (
            p["width"],
            p["height"],
            p["opening_diameter"] / 2,
            [
                (x, (mid - i) * p["row_pitch"])
                for x in (dx, -dx)
                for i in range(p["rows"])
            ],
        )
    if p["kind"] == "flange":
        n = p["hole_count"]
        r = p["pitch_diameter"] / 2
        xy = [
            (r * math.cos(i * math.tau / n), r * math.sin(i * math.tau / n))
            for i in range(n)
        ]
        return p["outer_diameter"], p["outer_diameter"], p["bore_diameter"] / 2, xy
    dx, dy = p["width"] / 2 - p["edge_x"], p["height"] / 2 - p["edge_y"]
    return (
        p["width"],
        p["height"],
        p["opening_diameter"] / 2,
        [(dx, dy), (-dx, dy), (-dx, -dy), (dx, -dy)],
    )


def validate(params):
    if not isinstance(params, dict):
        raise ValueError("需要一份完整的结构化尺寸对象。")
    expected = defaults(params.get("kind"))
    missing = [NAMES.get(k, k) for k in expected if k not in params]
    if missing:
        raise ValueError("缺少尺寸或字段：" + "、".join(missing))
    if set(params) != set(expected):
        raise ValueError("存在该零件未定义的字段，请先核对图纸类型。")
    if params["unit"] != "mm":
        raise ValueError("必须明确填写单位 mm。其他单位须核实换算后再建模。")
    p = {}
    for key in expected:
        val = params[key]
        if key not in ("unit", "kind"):
            if key == "rows":
                if type(val) is not int or not 2 <= val <= 24:
                    raise ValueError("每侧孔数必须是 2 至 24 的整数。")
            elif key == "hole_count":
                if type(val) is not int or not 3 <= val <= 48:
                    raise ValueError("安装孔数量必须是 3 至 48 的整数。")
            elif (
                type(val) not in (int, float)
                or not 0.1 <= val <= 5000
                or -Decimal(str(val)).as_tuple().exponent > 3
            ):
                raise ValueError(
                    NAMES[key] + "须为 0.1 至 5000 mm 的数字，最多三位小数。"
                )
        p[key] = val
    # Numerical separation, NOT an engineering clearance or strength rule.
    gap = 0.01
    w, h, r, xy = features(p)
    if p["kind"] == "sleeve":
        if w / 2 < r + gap:
            raise ValueError("轴套外径应大于内径，并留出至少 0.01 mm 壁厚。")
        return p
    drill = p["hole_diameter"] / 2
    edge_y = (
        (h - (p["rows"] - 1) * p["row_pitch"]) / 2
        if p["kind"] == "rail"
        else p.get("edge_y")
    )
    if p["kind"] == "flange":
        pr = p["pitch_diameter"] / 2
        if pr + drill + gap > w / 2 or pr - drill < r + gap:
            raise ValueError("分度圆或孔径使安装孔过于靠近外缘或内孔。")
    elif (
        p["edge_x"] >= w / 2
        or edge_y >= h / 2
        or min(p["edge_x"], edge_y) < drill + gap
        or min(w, h) / 2 < r + gap
    ):
        raise ValueError("中心开孔或安装孔边距与面板尺寸冲突。")
    for i, point in enumerate(xy):
        if math.hypot(*point) < r + drill + gap:
            raise ValueError("安装孔与中心孔相交或过近。")
        if any(math.dist(point, other) < drill * 2 + gap for other in xy[:i]):
            raise ValueError("相邻安装孔重叠或过近。")
    return p


def loads_params(data):
    """Reject repeated keys and preserve decimal precision before conversion."""

    def unique(pairs):
        record = dict(pairs)
        if len(record) != len(pairs):
            raise ValueError("尺寸文件包含重复字段，请核对原图并删除冲突值。")
        return record

    def decimal(raw):
        value = Decimal(raw)
        if (
            not Decimal("0.1") <= value <= 5000
            or value.normalize().as_tuple().exponent < -3
        ):
            raise ValueError("尺寸值应为 0.1 至 5000 mm 且最多三位小数。")
        result = float(value)
        if Decimal(str(result)) != value:
            raise ValueError("原始尺寸不能无损读取，请核对小数精度。")
        return result

    if not isinstance(data, (bytes, str)) or len(data) > 500_000:
        raise ValueError("请选择小于 500 KB 的尺寸 JSON。")
    try:
        return validate(json.loads(data, object_pairs_hook=unique, parse_float=decimal))
    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        RecursionError,
        ArithmeticError,
    ) as exc:
        raise ValueError("尺寸 JSON 格式无效，无法读取。") from exc


def _json(value):
    return (
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2)
        + "\n"
    )


def drawing(params):
    from .cad_drawing import render

    p = validate(params)
    return render(p, features(p))


def read_drawing(data):
    """Accept byte-exact generated drawings only. Never parse executable SVG/XML."""
    if not isinstance(data, (bytes, str)) or len(data) > 500_000:
        raise ValueError("请选择小于 500 KB 的镜证参数图。")
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        raw = text.split('<metadata id="frametrace-dimensions">', 1)[1].split(
            "</metadata>", 1
        )[0]
        p = loads_params(raw)
    except (KeyError, IndexError, ValueError, RecursionError) as exc:
        raise ValueError("未找到镜证有效尺寸。普通图纸请人工核对并录入尺寸。") from exc
    if drawing(p).replace("\r\n", "\n").strip() != text.replace("\r\n", "\n").strip():
        raise ValueError("图形或标注已被编辑，不能直接采用隐藏参数。请逐项复核。")
    return p


def _kernel():
    try:
        from . import cad_kernel
    except (ImportError, OSError) as exc:
        raise ValueError(
            "三维内核不可用，请安装 cadquery-ocp-novtk==8.0.1.2.0。"
        ) from exc
    return cad_kernel


def inspect_step(params, file):
    """Round-trip check for locally built parts only."""
    p = validate(params)
    with _LOCK:
        return _kernel().inspect(p, features(p), Path(file))[1]


def build(params, out):
    """Generate a checked STEP, a view mesh and an inspectable drawing in a fresh directory."""
    p = validate(params)
    files = (
        "model.step",
        "model.glb",
        "drawing.svg",
        "parameters.json",
        "inspection.json",
    )
    output = Path(out)
    with _LOCK:
        kernel = _kernel()
        output.mkdir(parents=True, exist_ok=True)
        if any((output / f).exists() or (output / f).is_symlink() for f in files):
            raise ValueError("此版本已有工件，请使用新版本目录。")
        try:
            with TemporaryDirectory(prefix=".part-", dir=output) as tmp:
                stage = Path(tmp)
                (stage / "parameters.json").write_text(_json(p), encoding="utf-8")
                (stage / "drawing.svg").write_text(drawing(p), encoding="utf-8")
                dims = features(p)
                kernel.write_step(p, dims, stage / "model.step")
                shape, report = kernel.inspect(p, dims, stage / "model.step")
                if not report["passed"]:
                    raise ValueError("STEP 回读与尺寸记录不符，未输出任何可用模型。")
                report["mesh"] = kernel.write_mesh(shape, stage / "model.glb", p)
                report["sha256"] = {
                    f: sha256((stage / f).read_bytes()).hexdigest() for f in files[:-1]
                }
                (stage / "inspection.json").write_text(_json(report), encoding="utf-8")
                # The inspection receipt is installed last and identifies complete sets.
                for f in files:
                    (stage / f).replace(output / f)
                return report
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("三维构建异常，检查输入、可用空间和内核环境。") from exc
