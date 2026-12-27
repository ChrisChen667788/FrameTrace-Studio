from ..production import *

from .n017 import slug

BOM = [
    dict(
        id="A01",
        part="BASE",
        rev="1",
        parent="",
        offset=[0, 0, 0],
        joint="fixed",
        axis="z",
        limits=[0, 0],
        drive=0,
        radius=10,
    ),
    dict(
        id="B02",
        part="ARM",
        rev="2",
        parent="A01",
        offset=[50, 0, 0],
        joint="hinge",
        axis="z",
        limits=[-60, 60],
        drive=45,
        radius=9,
    ),
    dict(
        id="C03",
        part="CAP",
        rev="1",
        parent="B02",
        offset=[28, 0, 0],
        joint="slider",
        axis="x",
        limits=[0, 20],
        drive=12,
        radius=6,
    ),
]
SPEC = spec(
    "装配树与共用件身份",
    "按父件在前排列，坐标和滑移为 mm，旋转为度。radius 对应独立的碰撞球代理。",
    grid("parts", "物料与关节", BOM),
    grid("replace", '成组替换，例如 {"ARM":{"from":"2","to":"3"}}', {}),
    text("focus", "跨镜追踪实例", "B02"),
)


def vector(a):
    need(type(a) == list and len(a) == 3, "需要三维偏移")
    return [real(x, -50000, 50000) for x in a]


def run(ctx, d):
    parts = {}
    versions = {}
    bom = {}
    updates = d["replace"]
    need(type(updates) == dict, "替换表格式错误")
    for a in seq(d["parts"], 48):
        need(type(a) == dict and set(a) == set(BOM[0]), "存在欠约束或额外字段")
        i, p, v = map(slug, (a["id"], a["part"], a["rev"]))
        need(
            i == a["id"]
            and i not in parts
            and (a["parent"] in parts or not parts and a["parent"] == ""),
            "重复实例、缺父件或多根装配",
        )
        need(p == a["part"] and v == versions.setdefault(p, v), "同件多版，请拆分件号")
        if p in updates:
            u = updates[p]
            need(v == u["from"], "旧版与替换依据不同")
            v = slug(u["to"])
        need(
            a["joint"] in ("fixed", "slider", "hinge")
            and a["axis"] in ("x", "y", "z")
            and len(a["limits"]) == 2,
            "关节定义不完整",
        )
        lo, hi = map(real, a["limits"])
        val = real(a["drive"], -50000, 50000)
        need(
            lo <= 0 <= hi
            and lo <= val <= hi
            and ((lo == hi) == (a["joint"] == "fixed"))
            and (a["joint"] != "hinge" or abs(val) <= 360),
            "关节越界、锁死或未固定",
        )
        real(a["radius"], 0.01, 10000)
        parts[i] = a | dict(rev=v, offset=vector(a["offset"]))
        bom.setdefault((p, v), []).append(i)
    need(updates.keys() <= versions.keys() and d["focus"] in parts, "未找到指定件")
    rows = [
        dict(件号=p, 修订=v, 数量=len(ids), 实例=" / ".join(ids))
        for (p, v), ids in bom.items()
    ]
    out = dict(items=list(parts.values()), focus=d["focus"], bom=rows)
    out["id"] = fingerprint(out)
    dump(ctx, "assembly.json", out)
    return result(f"{len(parts)} 个独立实例 · {len(rows)} 组物料", rows, **out)
