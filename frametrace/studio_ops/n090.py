"""Read-only proposal based on an unambiguous, unit-bearing correction."""

import re
from decimal import Decimal
from ..production import spec, text, area, need, result, dump, fingerprint, expect
from ..projects import Project
from .v500 import code

SPEC = spec(
    "改口尺寸预演",
    "在当前零件上输入数值与单位，更正用「改为」或 instead 分隔。只生成差异，换窗口或换版须重新预演。",
    text("focus", "零件类型代号", "flange"),
    text("window", "窗口代号", "W1"),
    text("param", "参数字段", "thickness"),
    area("phrase", "手动转写 · 必须带单位", "15 mm 改为 1.8 cm"),
    kind="cad",
)


def run(ctx, d):
    obj = ctx.project.model_dump(mode="json")
    p = obj["params"]
    key = code(d["param"])
    window = code(d["window"])
    need(
        p
        and p["kind"] == code(d["focus"])
        and p.get("unit") == "mm"
        and type(p.get(key)) in (float, int)
        and (
            "diameter" in key
            or key in ("length", "width", "height", "thickness", "depth", "hole_count")
        ),
        "零件、字段或单位不匹配",
    )
    inputs = re.split(
        r"\s*(?:改为|更正为|instead|改成)\s*", expect(d["phrase"]), flags=re.I
    )
    factors = {
        "毫米": 1,
        "mm": 1,
        "cm": 10,
        "厘米": 10,
        "m": 1000,
        "米": 1000,
        "in": 25.4,
        "英寸": 25.4,
    }
    vals = []
    for part in inputs:
        m = re.fullmatch(r"(\d{1,7}(?:\.\d{1,6})?)\s*([a-zA-Z\u4e00-\u9fa5]+)", part)
        need(m, "每一次改口只接受一个数值与单位，重新确认")
        x, u = Decimal(m[1]), m[2].lower()
        if key == "hole_count":
            need(u in ("孔", "个", "holes") and x == int(x), "孔数需要整数和计数单位")
            vals.append(int(x))
        else:
            need(u in factors, "请使用可转换的长度单位")
            vals.append(float(x * Decimal(str(factors[u]))))
    old = p[key]
    new = vals[-1]
    need(old != new, "结果与当前值相同")
    p[key] = new
    Project.model_validate(obj)
    changes = dict(
        field=key,
        before=old,
        after=new,
        discarded=vals[:-1],
        unit="孔" if key == "hole_count" else "mm",
        revision=ctx.v,
        window=window,
        object=p["kind"],
    )
    digest = fingerprint([ctx.pid, ctx.project.model_dump(mode="json"), changes])
    dump(ctx, "proposal.json", dict(changes, digest=digest, executable=False))
    return result(
        "待人工确认 · 未写入工程",
        [
            dict(
                字段=key,
                原值=old,
                改为=new,
                单位=changes["unit"],
                舍弃改口=len(inputs) - 1,
            )
        ],
        ["仅验证项目结构，几何完整性另行验算。"],
        proposal=changes,
        digest=digest,
        written=False,
    )
