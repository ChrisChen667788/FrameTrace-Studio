from .v200 import form, field, number, nums, need, dump, label

SPEC = form(
    "热态尺寸链",
    "用于自由、均匀升温的线性尺寸链预算。符号 sign 取 1 或 −1，alpha 单位 μm/(m·K)，tol 是双侧等公差半宽。",
    number("temp", "工作温度 °C", 80, -200, 500),
    number("base", "基准温度 °C", 20, -200, 500),
    field(
        "chain",
        "带符号尺寸链",
        "json",
        [
            dict(code="孔", value=40, tol=0.012, unit="mm", alpha=12, sign=1),
            dict(code="轴", value=39.95, tol=0.01, unit="mm", alpha=23, sign=-1),
        ],
    ),
)


def run(ctx, d):
    chain = d["chain"]
    need(type(chain) == list and 2 <= len(chain) <= 64)
    delta = nums(d["temp"], -200, 500) - nums(d["base"], -200, 500)
    cold = hot = tol = margin = 0
    ids = set()
    rows = []
    for r in chain:
        need(
            type(r) == dict
            and set(r) == {"code", "value", "tol", "unit", "alpha", "sign"}
            and r["unit"] == "mm",
            "每一项必须明确以 mm 给出标称长度和公差",
        )
        code = label(r["code"])
        need(code not in ids, "重复环号")
        ids.add(code)
        value = nums(r["value"])
        t = nums(r["tol"], 0, value / 2)
        a = nums(r["alpha"], -30, 200)
        sign = r["sign"]
        need(type(sign) == int and sign in (-1, 1), "长度项方向必须是 ±1")
        scale = 1 + a * delta / 1e6
        cold += sign * value
        hot += sign * value * scale
        tol += t
        margin += t * scale
        rows.append(
            {
                "环号": code,
                "冷态 mm": value * sign,
                "热态 mm": round(sign * scale * value, 6),
                "热态 ±mm": round(t * scale, 6),
            }
        )
    data = dict(
        cold=[round(cold - tol, 9), round(cold + tol, 9)],
        hot=[round(hot - margin, 9), round(hot + margin, 9)],
    )
    lo, hi = data["hot"]
    dump(ctx, "thermal.json", dict(inputs=d, results=data))
    return dict(
        summary=f"热态闭环 {lo:g} 至 {hi:g} mm",
        data=data,
        rows=rows,
        warnings=(["热态最小间隙不大于零"] if lo <= 0 else [])
        + ["未考虑约束应力、材料非线性或局部温差。"],
    )
