"""Registered view importer for curved plates."""

from ..geometry_next.inspection import measurements
from ..geometry_next.multiview import DEMO_FIT, decode, demo
from ..geometry_next.registered_review import mapping, render
from ..production import (
    dump,
    expect,
    fingerprint,
    grid,
    need,
    real,
    result,
    spec,
    text,
    upload,
)
from .n017 import sha, slug

POSITION = {"xy_tol_mm": 0.05, "source": "DEMO-PLAN-01", "datum": "DEMO-XYMIN-ZMAX"}


def make(raw, table, position):
    need(
        type(position) == dict and set(position) == set(POSITION),
        "需填写中心坐标公差、来源与基准",
    )
    expect(position["source"])
    expect(position["datum"])
    real(position["xy_tol_mm"], 0.000001, 10)
    try:
        model, lines = decode(raw, table)
    except (KeyError, IndexError, TypeError, ArithmeticError) as exc:
        raise ValueError("图纸或配合带字段无效") from exc
    return {
        "model": model,
        "lines": lines,
        "position": position,
        "dimensions": measurements(model, position),
    }


SPEC = spec(
    "三视图 · 曲边与沉孔",
    "文本 DXF。外轮廓 PROFILE，槽 CUT，圆孔 PLAN，引线及标题 NOTES，基准框和孔底线 FRONT / RIGHT。第三角、1:1、毫米。留空演示。真件请替换检验计划与配合带，未用配合带填 []。",
    upload("drawing", "三视图 DXF", ".dxf", False),
    upload("scan", "可选 · 俯视扫描 PNG，仅用于本机复核", ".png", False),
    grid("registration", "扫描图外形包围框像素 [左,上,右,下]，无图填 []", []),
    text("operator", "初录人代号", "draft-01"),
    grid("table", "孔配合偏差 μm · 下界开、上界闭", DEMO_FIT),
    grid("position", "特征包围盒中心 XY 相对外形最小 XY，深度自顶面起", POSITION),
    kind="cad",
)


def run(ctx, d):
    raw = d["drawing"] if d.get("drawing") is not None else demo()
    sample = raw == demo()
    data = make(raw, d["table"], d["position"])
    if not sample:
        need(
            not any(
                str(v[k]).strip().upper().startswith("DEMO-")
                for v, k in [
                    (d["position"], "source"),
                    (d["position"], "datum"),
                    *((row, "authority") for row in data["dimensions"].values()),
                ]
            ),
            "真实图纸必须替换示例依据和基准",
        )
    groups = {}
    for f in data["model"]["features"]:
        if "d" in f:
            groups.setdefault((f["d"], f["fit"], *f["deviation"]), []).append(
                {"id": f["id"], "depth": f["depth"], "through": f["through"]}
            )
    data["diameter_groups"] = [
        {"diameter": k[0], "fit": k[1], "deviation": list(k[2:]), "features": v}
        for k, v in groups.items()
    ]
    data.update(
        operator=slug(d["operator"]),
        source_sha256=sha(raw),
        sample=sample,
        extractor="registered-dxf/1",
        table=d["table"],
    )
    data["scan"] = mapping(
        d.get("scan"), data["model"]["profile"]["box"], d["registration"]
    )
    if data["scan"]:
        data["scan_sha256"] = sha(d["scan"])
        (ctx.out / "plan-original.png").write_bytes(d["scan"])
    data["id"] = fingerprint(data)
    (ctx.out / "views.dxf").write_bytes(raw)
    dump(ctx, "registered-candidate.json", data)
    from .x213 import record

    dump(ctx, "second-entry.json", record(data, True))
    render(ctx, data, d.get("scan"))
    return result(
        f"{len(data['model']['features'])} 个三视图特征 · {len(data['dimensions'])} 项待复核",
        [
            {
                "特征": h["id"],
                "类型": "孔" if "d" in h else "异形槽",
                "深度_mm": h["depth"],
                "正视行": data["lines"][h["id"]]["FRONT"],
                "侧视行": data["lines"][h["id"]]["RIGHT"],
            }
            for h in data["model"]["features"]
        ],
        ["尚未签认。仅核对投影对应关系，立体有效性在建模时检查。"],
        **data,
    )
