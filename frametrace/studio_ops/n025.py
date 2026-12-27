from ..production import *
from .n017 import slug

SPEC = spec(
    "受限算式与工况",
    "可调整变量、unit 和 + - * / 节点，不执行脚本。支持功率、热容流率、绝对温度及温差。",
    grid(
        "variables",
        "题设量",
        [
            dict(id="Q", value=20, unit="kW"),
            dict(id="Cin", value=30, unit="°C"),
            dict(id="F", value=1, unit="kW/K"),
        ],
    ),
    grid(
        "formula",
        "有向算式",
        [
            dict(id="delta", left="Q", op="/", right="F", unit="K"),
            dict(id="Cout", left="Cin", op="+", right="delta", unit="°C"),
        ],
    ),
    text("edit", "改动的输入量", "F"),
    num("value", "新值", 2, -1e6, 1e6),
    num("limit", "出口温度上限 °C", 90, -273, 2000),
    toggle("fixed", "外部调节维持恒定换热量", True),
)
UNITS = {
    "W": (0.001, "kW"),
    "kW": (1, "kW"),
    "W/K": (0.001, "kW/K"),
    "kW/K": (1, "kW/K"),
    "°C": (1, "°C"),
    "K": (1, "K"),
    "1": (1, "1"),
}


def compute(items, formulas):
    values = {}
    wait = {}
    for row in seq(items, 100):
        k = slug(row["id"])
        u = row["unit"]
        need(k not in values and u in UNITS, "变量重复或单位不支持")
        scale, v = UNITS[u]
        values[k] = (real(row["value"]) * scale, v)
    for f in seq(formulas, 100):
        k = slug(f["id"])
        need(k not in values and k not in wait, "算式标识重复")
        wait[k] = f
    while wait:
        n = len(wait)
        for k, f in list(wait.items()):
            if f["left"] not in values or f["right"] not in values:
                continue
            x, u = values[f["left"]]
            y, v = values[f["right"]]
            op = f["op"]
            out = {
                ("kW", "/", "kW/K"): "K",
                ("kW", "/", "K"): "kW/K",
                ("kW/K", "*", "K"): "kW",
                ("K", "*", "kW/K"): "kW",
                ("°C", "+", "K"): "°C",
                ("°C", "-", "K"): "°C",
                ("°C", "-", "°C"): "K",
            }.get((u, op, v))
            if u == v and u != "°C" and op in ("+", "-", "/"):
                out = "1" if op == "/" else u
            need(out and f["unit"] == out, "量纲不相容或未支持的算式 · " + k)
            need(op != "/" or y != 0, "分母为零")
            values[k] = (
                real(
                    {"+": x + y, "-": x - y, "*": x * y, "/": x / y if y else None}[op]
                ),
                out,
            )
            del wait[k]
        need(len(wait) < n, "循环引用或缺少输入")
    for k, (x, u) in values.items():
        if u in ("kW", "kW/K"):
            need(x > 0, "热负荷与流率必须大于零")
        if u == "°C":
            need(x >= -273.15, "低于绝对零度")
    return values


def run(ctx, d):
    need(d["fixed"] is True, "未确认边界条件")
    items = d["variables"]
    edit = slug(d["edit"])
    need(any(i["id"] == edit for i in seq(items, 100)), "需要修改已知输入")
    a = compute(items, d["formula"])
    b = compute(
        [dict(i, value=d["value"]) if i["id"] == edit else i for i in items],
        d["formula"],
    )
    need(all(x <= d["limit"] for x, u in b.values() if u == "°C"), "给定温度上限不足")
    rows = [dict(变量=k, 原值=a[k][0], 现值=x, 单位=u) for k, (x, u) in b.items()]
    o = dict(
        before=a,
        after=b,
        changed=[k for k in b if b[k] != a[k]],
        signature=fingerprint(d),
    )
    dump(ctx, "calculation.json", o)
    return result(f"{len(o['changed'])} 个量变动 · 稳态教学算例", rows, **o)
