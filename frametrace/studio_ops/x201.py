from ..production import *
from ..geometry_next.drawing import decode, demo
from ..geometry_next.review import drawing
from .n017 import slug

SPEC = spec(
    "DXF 轮廓与引线",
    "仅 1:1 毫米 XY 图，单多边形轮廓和圆孔。留空使用演示图。下载 review.html 可框选及批注。",
    upload("drawing", "文本 DXF", ".dxf", False),
    text("operator", "初录人代号", "draft-01"),
    kind="cad",
)


def run(ctx, d):
    raw = d["drawing"] if d.get("drawing") is not None else demo()
    try:
        model, lines = decode(raw)
    except (IndexError, KeyError, TypeError, OverflowError) as e:
        raise ValueError("DXF 字段缺失或格式无效") from e
    (ctx.out / "source.dxf").write_bytes(raw)
    out = dict(
        model=model,
        lines=lines,
        operator=slug(d["operator"]),
        extractor="xy-leader/1.0",
        source_sha256=hashlib.sha256(raw).hexdigest(),
        sample=not d.get("drawing"),
        state="candidate",
    )
    out["id"] = fingerprint(out)
    dump(ctx, "candidate.json", out)
    drawing(ctx, out)
    return result(
        f"{model['header']['part']} · {len(model['outline'])} 边 · {len(model['features'])} 孔 · 待双录",
        [
            dict(
                孔=h["id"],
                直径=h["d"],
                底高=h["z"],
                配合=h["fit"],
                原行=str(lines[h["id"]]),
            )
            for h in model["features"]
        ],
        **out,
    )
