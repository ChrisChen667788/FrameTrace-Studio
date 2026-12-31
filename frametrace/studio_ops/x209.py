import hashlib
import json

from ..geometry_next import scale_review, six_views
from ..production import dump, grid, need, num, option, real, result, spec, upload
from .x206 import loaded
from .x208 import verify

MARKERS = "外部坐标与镜像错轴"
SPEC = spec(
    "外部坐标与镜像错轴复核 · 图纸尺寸与相机标尺 · 六视图",
    "错轴沿用 x208 markers.json，逐帧填写原点和 XYZ 正向各 10 mm 的世界坐标。尺寸模式可手录，或读取 1:1 毫米 DXF、单实体 STEP、每行如 X=2 in 的文字 PDF。六视图可先留空生成标定表，再提交实测 JSON 或六张标记图 ZIP。",
    option(
        "mode",
        "复核对象",
        MARKERS,
        scale_review.SCENE,
        scale_review.CAMERA,
        scale_review.UNKNOWN,
        six_views.MODE,
    ),
    upload(
        "observed",
        "错轴测点 / 尺寸图源 / 六视图实测包",
        ".json,.dxf,.pdf,.step,.stp,.png,.jpg,.jpeg,.zip",
        False,
    ),
    num("tol", "偏差绝对限值 mm", 0.001, 0.00001, 0.25, step=0.00001),
    grid(
        "axes",
        "尺寸模式 · 每个长度带单位，如 2 in 或 50.8 mm。相机另填视图名、显示像素和同平面标尺。",
        scale_review.GRID,
        visibleWhen={
            "key": "mode",
            "value": [scale_review.SCENE, scale_review.CAMERA, scale_review.UNKNOWN],
        },
    ),
    option("geometry", "基准来源", six_views.EXTERNAL, "参数树零件", "DXF 签认件")
    | {"visibleWhen": {"key": "mode", "value": six_views.MODE}},
    num(
        "pixels",
        "投影误差上限 px",
        0.5,
        0.0001,
        50,
        step=0.0001,
        visibleWhen={"key": "mode", "value": six_views.MODE},
    ),
    kind="cad",
)


def run(ctx, d):
    if d.get("mode") == six_views.MODE:
        return six_views.run(ctx, d)
    if d.get("mode", MARKERS) != MARKERS:
        return scale_review.run(ctx, d)
    need(d.get("observed"), "错轴复核请上传外部测点 JSON")
    _, b, m = loaded(ctx)
    raw = d["observed"]
    doc = json.loads(raw)
    need(type(doc) == dict and len(raw) <= 5_000_000, "测点结构无效")
    checks = verify(doc.get("markers"), b["frames"], real(d["tol"], 0.00001, 0.25))
    failed = [r for r in checks if not r["passed"]]
    out = {
        "source": m["id"],
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "tol": d["tol"],
        "suspects": sorted({f["key"] for f in failed}),
        "failed": len(failed),
        "total": len(checks),
    }
    dump(ctx, "frame-audit.json", dict(**out, checks=checks))
    return result(
        "坐标标记通过" if not failed else f"{len(failed)} 个实例帧异常 · 已隔离",
        [
            {
                "实例": r["key"],
                "帧": r["frame"],
                "镜像": r["mirror"],
                "错轴": r["axis_mismatch"],
                "最大偏差_mm": max(r["deltas_mm"]),
            }
            for r in failed[:80]
        ],
        **out,
    )
