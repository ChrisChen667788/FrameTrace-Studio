from ..production import *

SPEC = spec(
    "量纲与依赖求值",
    "温差单位 K。运算图仅接受 +、−、乘、除，基准单位 W 与 K。",
    grid(
        "nodes",
        "带单位的输入或引用节点",
        [
            dict(id="Q", value=20, unit="kW"),
            dict(id="C", value=2000, unit="W/K"),
            dict(id="dT", a="Q", b="C", op="/"),
        ],
    ),
)


def run(ctx, d):
    items = seq(d["nodes"], 70)
    nodes = {expect(n["id"]): n for n in items}
    need(len(nodes) == len(items), "节点名重复")
    units = {
        "kW": (1000, 1, 0),
        "W": (1, 1, 0),
        "W/K": (1, 1, -1),
        "kW/K": (1000, 1, -1),
        "K": (1, 0, 1),
        "1": (1, 0, 0),
    }
    active = set()
    memo = {}

    def solve(k):
        if k in memo:
            return memo[k]
        need(k in nodes and k not in active, "缺少输入或循环依赖 · " + k)
        active.add(k)
        n = nodes[k]
        if "value" in n:
            need(n["unit"] in units and "op" not in n, "单位或输入格式不支持")
            scale, x, y = units[n["unit"]]
            v = real(n["value"]) * scale
        else:
            a, x, y = solve(n["a"])
            b, j, h = solve(n["b"])
            op = n["op"]
            if op in ["+", "-"]:
                need((x, y) == (j, h), "加减两端量纲须相同")
                v = a + b if op == "+" else a - b
            elif op in ["*", "/"]:
                need(op == "*" or b != 0, "分母不能为零")
                m = 1 if op == "*" else -1
                v = a * b if m == 1 else a / b
                x += m * j
                y += m * h
            else:
                raise ValueError("不支持此运算")
        need(abs(v) < 1e30 and max(abs(x), abs(y)) <= 10, "数值或指数过大")
        active.remove(k)
        memo[k] = (v, x, y)
        return memo[k]

    for k in nodes:
        solve(k)
    rows = [
        {
            "节点": k,
            "结果": v,
            "单位": next(
                (key for key, t in units.items() if t == (1, x, y)), f"W^{x} K^{y}"
            ),
        }
        for k, (v, x, y) in memo.items()
    ]
    dump(ctx, "derivation.json", dict(nodes=items, steps=rows))
    return result(f"{len(rows)} 步量纲一致", rows)
