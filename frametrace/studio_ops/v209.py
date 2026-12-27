from .v200 import form, field, nums, need, dump, label
from collections import Counter
import math

SAMPLE = [
    {
        "id": "BASE",
        "part": "B180",
        "box": [180, 96, 12],
        "xyz": [0, 0, -6],
        "share": True,
    },
    {
        "id": "LEFT",
        "part": "END",
        "box": [12, 80, 36],
        "xyz": [-74, 0, 24],
        "parent": "BASE",
        "share": True,
    },
    {
        "id": "RIGHT",
        "part": "END",
        "box": [12, 80, 36],
        "xyz": [74, 0, 24],
        "parent": "BASE",
        "share": True,
    },
    {
        "id": "GUIDE",
        "part": "G136",
        "box": [136, 20, 10],
        "xyz": [0, 0, 11],
        "parent": "BASE",
        "share": False,
    },
    {
        "id": "SLIDE",
        "part": "S40",
        "box": [40, 48, 24],
        "xyz": [-20, 0, 17],
        "parent": "GUIDE",
        "share": True,
    },
]


def assembly_field(prefill=True):
    return field(
        "parts",
        "装配实例 · mm",
        "json",
        SAMPLE,
        **({"from_op": "v209", "from_key": "data.parts"} if prefill else {}),
    )


SPEC = form(
    "装配树与用料表",
    "以零件中心为原点，xyz 为相对父件的平移。box=[宽,高,厚] 或 tube=[外径,内径,长]，轴线沿 Z。share 表示可另审外形。",
    assembly_field(False),
)


def vector(a, low=-10000, high=10000):
    need(type(a) == list and len(a) == 3, "需要三维坐标")
    return [nums(x, low, high) for x in a]


def resolve(parts):
    need(type(parts) == list and 1 <= len(parts) <= 24, "支持 1–24 个实例")
    refs = {}
    geom = {}
    world = {}
    for node in parts:
        need(
            type(node) == dict
            and set(node) <= {"id", "part", "xyz", "parent", "box", "tube", "share"}
            and {"id", "part", "xyz"} <= node.keys(),
            "请填写 id、part、xyz 和形状",
        )
        key = label(node["id"])
        part = label(node["part"])
        need(
            key == node["id"] and part == node["part"] and key not in refs,
            "实例编号重复或名称两端有空格",
        )
        need(type(node.get("share", False)) == bool, "share 必须为布尔值")
        need(("tube" in node) != ("box" in node), "每个实例选一种实体")
        if "tube" in node:
            od, bore, t = vector(node["tube"], 0, 5000)
            need(
                od - bore >= 0.2 and t >= 0.1 and (bore == 0 or bore >= 0.1),
                "管件壁厚、孔或长度无效",
            )
            dims = ("tube", od, bore, t)
        else:
            dims = ("box", *vector(node["box"], 0.1, 5000))
        need(part not in geom or dims == geom[part], "同件号形状不一致 · " + part)
        geom[part] = dims
        refs[key] = node

    def visit(k, stack=()):
        if k in world:
            return world[k]
        need(k in refs, "缺少父件 · " + k)
        need(k not in stack, "存在循环引用 · " + k)
        node = refs[k]
        offset = vector(node["xyz"])
        base = (
            visit(label(node["parent"]), (*stack, k)) if "parent" in node else [0, 0, 0]
        )
        world[k] = [sum(t) for t in zip(base, offset)]
        return world[k]

    out = []
    for k, node in refs.items():
        pos = visit(k)
        kind, a, b, c = geom[node["part"]]
        size = [a, a if kind == "tube" else b, c]
        vol = math.pi * (a * a - b * b) * c / 4 if kind == "tube" else a * b * c
        out.append(
            dict(
                id=k,
                part=node["part"],
                pos=pos,
                size=size,
                kind=kind,
                inner=b if kind == "tube" else 0,
                volume=vol,
                share=node.get("share", False),
            )
        )
    return out


def run(ctx, d):
    items = resolve(d["parts"])
    counts = Counter(i["part"] for i in items)
    rows = [
        {
            "件号": k,
            "数量": v,
            "实例": " · ".join(n["id"] for n in items if n["part"] == k),
            "总体积 mm³": round(sum(n["volume"] for n in items if n["part"] == k), 5),
        }
        for k, v in counts.items()
    ]
    pack = dict(parts=d["parts"], world=items, bom=rows, unit="mm", axis="Z")
    digest = dump(ctx, "assembly.json", pack)
    return dict(
        summary=f"共 {len(items)} 个实例 · {len(rows)} 个件号",
        rows=rows,
        data=dict(parts=d["parts"], sha256=digest, world=items),
    )
