from ..production import *

from .n017 import previous
from .n032 import chain
from .. import cad
from . import v204, v205

FAMILIES = {k: cad.defaults(k) for k in cad.SCHEMAS} | {
    "shaft": defaults(v204.SPEC),
    "mount": defaults(v205.SPEC),
    "gasket": dict(cad.defaults(), outer_diameter=138, thickness=2),
}
SPEC = spec(
    "参数树与尺寸锁",
    "签认尺寸禁止就地改写。模板可局部覆盖，导出的参数树记录算法及公差出处。",
    option("source", "来源", "模板", "已签尺寸", "当前工程"),
    option("family", "模板族", *FAMILIES),
    grid("edits", '覆盖参数，例如 {"thickness":12}', {}),
    grid("locks", "锁定的参数及原值", {}),
)


def design(f, p):
    features = []

    def add(i, x, y, d, z, t, hole):
        features.append(dict(id=i, x=x, y=y, d=d, z=z, depth=t, internal=hole))

    if f == "shaft":
        z = w = 0
        b = real(p["hole"], 0, 5000)
        for i, r in enumerate(seq(p["steps"], 12)):
            need(set(r) == {"D", "L"}, "轴段字段错误")
            d, l = real(r["D"], b + 0.2, 5000), real(r["L"], 0.1, 5000)
            need(not i or p["steps"][i - 1]["D"] != d, "相邻等径段请先合并")
            add(f"S{i + 1:02}", 0, 0, d, z, l, False)
            w = max(w, d)
            z += l
        need(z <= 5000, "轴过长")
        if b:
            add("C00", 0, 0, b, 0, z, True)
        h = w
        t = z
    elif f == "mount":
        w, h, t = (real(p[k], 0.1, 5000) for k in ("w", "h", "t"))
        for i, a in enumerate(seq(p["holes"], 32)):
            need(set(a) == {"x", "y", "d", "depth"}, "需声明孔深，通孔使用 null")
            x, y, d = [real(a[k], -5000, 5000) for k in ("x", "y", "d")]
            depth = t if a["depth"] is None else real(a["depth"], 0.1, t - 0.1)
            need(
                d >= 0.1
                and min(w / 2 - abs(x), h / 2 - abs(y)) >= d / 2 + 0.1
                and all(
                    math.hypot(u["x"] - x, u["y"] - y) >= (d + u["d"]) / 2 + 0.1
                    for u in features
                ),
                "孔位与边界或其他孔干涉",
            )
            add(f"H{i + 1:02}", x, y, d, t - depth, depth, True)
    else:
        cad.validate(p)
        w, h, r, pts = cad.features(p)
        t = p["thickness"]
        if p["kind"] in ("flange", "sleeve"):
            add("R00", 0, 0, w, 0, t, False)
        add("C00", 0, 0, r * 2, 0, t, True)
        for i, (x, y) in enumerate(pts, 1):
            add(f"H{i:02}", x, y, p["hole_diameter"], 0, t, True)
    return features, [-w / 2, -h / 2, 0, w / 2, h / 2, t]


def run(ctx, d):
    source = d["source"]
    sig = None
    tol = {}
    if source == "已签尺寸":
        a = previous(ctx, "n032")
        need(
            a["approved"] and chain(ctx)[2]["id"] == a["review"] and not d["edits"],
            "签认缺失、失效或参数被改写",
        )
        p = a["params"]
        f = p["kind"]
        sig = a["id"]
        tol = a["tolerance"]
    elif source == "当前工程":
        p = cad.validate(ctx.project.params)
        f = p["kind"]
    else:
        f = d["family"]
        p = FAMILIES[f]
    delta = d["edits"]
    need(
        type(delta) == dict and delta.keys() <= p.keys() - {"kind", "unit"},
        "不能切换参数族或单位",
    )
    p = p | delta
    need(
        type(d["locks"]) == dict
        and all(k in p and p[k] == v for k, v in d["locks"].items()),
        "锁定参数发生变化",
    )
    features, box = design(f, p)
    out = dict(
        source=source,
        signature=sig,
        tolerance=tol,
        family=f,
        params=p,
        locks=d["locks"],
        features=features,
        bounds=box,
        unit="mm",
        generator="ft-analytic-1",
    )
    out["id"] = fingerprint(out)
    dump(ctx, "recipe.json", out)
    return result(f"{f} · {len(features)} 个圆柱面 · Z 向基准", features, **out)
