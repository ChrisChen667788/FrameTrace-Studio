"""101–110. Reconcile source drawings, dimensions and material requirements."""

import math
import re
from collections import defaultdict
from decimal import Decimal

from .core import Feature, Result
from .industry_common import (
    array,
    check,
    graph,
    integer,
    number,
    positive,
    rows,
    text,
    vector,
    worksheet,
)


def register(d):
    grouped = defaultdict(dict)
    for r in rows(d["sheets"], "part revision page pages unit"):
        ident = text(r["part"])
        rev = integer(r["revision"], "版次", 0)
        n = integer(r["pages"], "总页数", 1, 500)
        page = integer(r["page"], "页码", 1, n)
        unit = text(r["unit"])
        check(unit in ("mm", "in"), "仅接受 mm 或 in")
        record = grouped[ident].setdefault(
            rev, {"pages": n, "unit": unit, "seen": set()}
        )
        check(
            record["pages"] == n and record["unit"] == unit,
            "同图号同版次的张数或单位冲突",
        )
        check(page not in record["seen"], "页码重复")
        record["seen"].add(page)
    result = []
    for part, revisions in grouped.items():
        latest = max(revisions)
        active = revisions[latest]
        missing = sorted(set(range(1, active["pages"] + 1)) - active["seen"])
        result.append(
            {
                "part": part,
                "revision": latest,
                "unit": active["unit"],
                "missing": missing,
                "superseded": sorted(set(revisions) - {latest}),
            }
        )
    incomplete = sum(bool(x["missing"]) for x in result)
    return Result(
        f"{len(result)} 个图号，最新版缺页 {incomplete} 组",
        {"drawings": result},
        ["缺页图纸不可用旧版本补齐"] if incomplete else [],
    )


UNITS = {"mm": Decimal(1), "in": Decimal("25.4")}
SPEC = re.compile(
    r"([0-9]{1,6}(?:\.[0-9]{1,6})?)\s*(?:±|\+/-)\s*([0-9]{1,6}(?:\.[0-9]{1,6})?)\s*(mm|in)"
)


def dimension(s):
    match = SPEC.fullmatch(text(s, "公差标注"))
    check(match, "使用 25 ± 0.1 mm 或 1 +/- 0.01 in 格式")
    n, t = [Decimal(k) * UNITS[match[3]] for k in match.groups()[:2]]
    check(n > t, "标称尺寸须大于偏差")
    return n, t


def dimensions(d):
    items = []
    for r in rows(d["labels"], "id callout", key="id"):
        n, t = dimension(r["callout"])
        items.append([r["id"], float(n), float(n - t), float(n + t)])
    return Result(
        f"规范化 {len(items)} 条双向对称公差",
        {"mm": items},
        files={
            "dimensions.csv": worksheet(
                ["特征", "标称 mm", "下限 mm", "上限 mm"], items
            )
        },
    )


def scale(d):
    measures = []
    for r in rows(d["anchors"], "start end mm", 2):
        dist = math.dist(vector(r["start"], 2), vector(r["end"], 2))
        check(dist >= 1, "标尺像素端点过近")
        measures.append((dist, positive(r["mm"], "已知长度")))
    ratio = sum(px * mm for px, mm in measures) / sum(px**2 for px, _ in measures)
    residual = [px * ratio - mm for px, mm in measures]
    tol = number(d["tolerance"], "残差限值", 0)
    check(max(map(abs, residual)) <= tol + 1e-9, "标尺间不一致，应按视图区分别标定")
    return Result(
        f"同视图每像素约 {ratio:.6g} mm",
        {"mm_per_px": ratio, "residual_mm": residual},
        ["只适用于同一正投影视图，不外推其他视图"],
    )


def explode(d):
    root = text(d["root"])
    demand = {root: integer(d["sets"], "套数")}
    edges = defaultdict(dict)
    parts = {root: []}
    for r in rows(d["links"], "parent child qty"):
        a, b = text(r["parent"]), text(r["child"])
        check(b not in edges[a], "重复的父子组合")
        edges[a][b] = integer(r["qty"])
        parts.setdefault(a, [])
        parts.setdefault(b, []).append(a)
    check(not parts[root], "顶层件不能再作子件")
    for part in graph(parts, parts):
        check(part in demand, "存在与顶层件无关的零件")
        for child, mult in edges[part].items():
            demand[child] = demand.get(child, 0) + mult * demand[part]
            check(demand[child] <= 10**12, "展开数量超出上限")
    leaves = {k: n for k, n in demand.items() if not edges[k]}
    return Result(
        f"采购明细 {len(leaves)} 种，共 {sum(leaves.values())} 件",
        {"demand": demand, "leaves": leaves},
        files={"purchase.csv": worksheet(["零件号", "数量"], leaves.items())},
    )


def bars(d):
    length = Decimal(str(positive(d["stock"], "母材长度")))
    kerf = Decimal(str(number(d["kerf"], "切缝", 0)))
    cuts = []
    for r in rows(d["parts"], "id length qty", key="id"):
        n = integer(r["qty"], high=500)
        check(n + len(cuts) <= 500, "一次最多计算 500 件")
        size = Decimal(str(positive(r["length"], "切件长度")))
        check(size + kerf <= length, "某件含切缝超过母材")
        cuts.extend([(size, r["id"])] * n)
    bins = []
    for size, part in sorted(cuts, reverse=True):
        target = next((b for b in bins if b[0] >= size + kerf), None)
        if target is None:
            target = [length, []]
            bins.append(target)
        target[0] -= size + kerf
        target[1].append(part)
    waste = sum(b[0] for b in bins)
    return Result(
        f"按长件优先需要 {len(bins)} 根母材",
        {
            "bars": [{"remaining_mm": float(n), "parts": p} for n, p in bins],
            "trim_mm": float(waste),
            "kerf_mm": float(len(cuts) * kerf),
        },
        ["每件计一次切缝，未预留夹持量，结果不保证全局最优"],
    )


def changes(d):
    def index(data):
        items = {}
        for r in rows(data, "id revision qty material", key="id"):
            items[r["id"]] = {
                "revision": text(r["revision"]),
                "qty": integer(r["qty"]),
                "material": text(r["material"]),
            }
        return items

    a, b = index(d["before"]), index(d["after"])
    delta = []
    for k in sorted(set(a) | set(b)):
        old, new = a.get(k, {}), b.get(k, {})
        if old == new:
            continue
        delta.append(
            {
                "id": k,
                "before": old,
                "after": new,
                "qty_delta": new.get("qty", 0) - old.get("qty", 0),
                "changed": [
                    v
                    for v in ("revision", "qty", "material")
                    if old.get(v) != new.get(v)
                ],
            }
        )
    return Result(f"{len(delta)} 个零件发生变更", {"changes": delta})


def align(d):
    pairs = rows(d["pairs"], "scan drawing", 2)
    src = [complex(*vector(x["scan"], 2)) for x in pairs]
    dst = [complex(*vector(x["drawing"], 2)) for x in pairs]
    a, b = sum(src) / len(src), sum(dst) / len(dst)
    corr = sum((x - a).conjugate() * (y - b) for x, y in zip(src, dst, strict=True))
    check(abs(corr) > 1e-8, "基准点退化，无法定向")
    rot = corr / abs(corr)
    shift = b - rot * a
    err = [abs(x * rot + shift - y) for x, y in zip(src, dst, strict=True)]
    check(
        max(err) <= number(d["tolerance"], "允许偏差", 0) + 1e-9,
        "刚性变换残差超限，请核对比例与镜像",
    )
    angle = math.degrees(math.atan2(rot.imag, rot.real))
    return Result(
        f"按基准点旋转 {angle:.3f}° 后平移",
        {
            "degrees": angle,
            "shift_mm": [shift.real, shift.imag],
            "errors_mm": err,
            "matrix": [
                [rot.real, -rot.imag, shift.real],
                [rot.imag, rot.real, shift.imag],
                [0, 0, 1],
            ],
        },
    )


def pitch(d):
    pts = [vector(p, 2) for p in array(d["centers"], "孔心", 3, 128)]
    n = len(pts)
    check(len({tuple(x) for x in pts}) == n, "孔心重合")
    mx, my = [sum(v) / n for v in zip(*pts, strict=True)]
    centered = [(x - mx, y - my) for x, y in pts]
    xx = sum(x * x for x, y in centered)
    yy = sum(y * y for x, y in centered)
    xy = sum(x * y for x, y in centered)
    det = xx * yy - xy * xy
    check(det > 1e-10 * (xx + yy) ** 2, "孔心共线或接近共线")
    bx = sum(x * (x * x + y * y) for x, y in centered) / 2
    by = sum(y * (x * x + y * y) for x, y in centered) / 2
    u = mx + (bx * yy - by * xy) / det
    v = my + (by * xx - bx * xy) / det
    radii = [math.hypot(x - u, y - v) for x, y in pts]
    check(min(radii) > 1e-8, "存在中心孔，请仅选择圆周孔")
    radius = sum(radii) / n
    angles = sorted(math.degrees(math.atan2(y - v, x - u)) % 360 for x, y in pts)
    deviation = [
        b - a - 360 / n
        for a, b in zip(angles, angles[1:] + [angles[0] + 360], strict=True)
    ]
    return Result(
        f"拟合分度圆直径 {2 * radius:.4g} mm",
        {
            "center_mm": [u, v],
            "pcd_mm": radius * 2,
            "radial_error_mm": [r - radius for r in radii],
            "pitch_error_deg": deviation,
        },
        ["代数圆拟合，需核对漏孔、非等距设计及异常点"],
    )


def stack(d):
    nominal = Decimal(0)
    spread = Decimal(0)
    contributors = []
    for r in rows(d["chain"], "id sign dimension", key="id"):
        n, t = dimension(r["dimension"])
        sign = integer(r["sign"], "方向", -1, 1)
        check(sign != 0, "方向只能为 1 或 -1")
        nominal += n * sign
        spread += t
        contributors.append([r["id"], float(t)])
    low, high = nominal - spread, nominal + spread
    return Result(
        f"封闭环最坏区间 {low} 至 {high} mm",
        {
            "low_mm": float(low),
            "high_mm": float(high),
            "nominal_mm": float(nominal),
            "by_contribution": sorted(contributors, key=lambda x: -x[1]),
        },
        ["存在负间隙可能"] if low < 0 else [],
    )


def inspect(d):
    measures = []
    for r in rows(d["readings"], "id spec measured uncertainty", key="id"):
        n, t = dimension(r["spec"])
        x = Decimal(str(positive(r["measured"], "读数")))
        u = Decimal(str(number(r["uncertainty"], "测量不确定度", 0)))
        state = (
            "越界"
            if abs(x - n) - u > t
            else ("区间内" if abs(x - n) + u <= t else "需复测")
        )
        measures.append([r["id"], float(x - n), state])
    pending = sum(a[2] != "区间内" for a in measures)
    return Result(
        f"{pending} 处需要核查",
        {"readings": measures},
        ["仅作公差区间预检，不构成制造认证"],
        files={"inspection.csv": worksheet(["特征", "偏差 mm", "区间判断"], measures)},
    )


def features():
    return [
        Feature(
            101,
            "图纸版次与缺页",
            "按图号锁定最高数值版次，旧版缺页不得代补",
            {
                "sheets": (
                    "逐页登记",
                    [
                        {
                            "part": "A",
                            "revision": 2,
                            "page": 1,
                            "pages": 2,
                            "unit": "mm",
                        },
                        {
                            "part": "A",
                            "revision": 2,
                            "page": 2,
                            "pages": 2,
                            "unit": "mm",
                        },
                    ],
                )
            },
            register,
            "每个图号列明最新版和缺页编号",
            "同一版页码重复时拒绝",
        ),
        Feature(
            102,
            "尺寸公差规范化",
            "从双向对称的 mm 或 in 标注生成统一毫米表",
            {
                "labels": (
                    "特征与标注",
                    [
                        {"id": "D1", "callout": "1 ± 0.01 in"},
                        {"id": "D2", "callout": "8 ± 0.2 mm"},
                    ],
                )
            },
            dimensions,
            "按 25.4 换算上下限并导出 CSV",
            "缺单位或偏差大于标称值时拒绝",
        ),
        Feature(
            103,
            "同视图多标尺定标",
            "用通过原点的最小二乘拟合像素比例，检查每根标尺",
            {
                "anchors": (
                    "起止像素及实长",
                    [
                        {"start": [0, 0], "end": [100, 0], "mm": 20},
                        {"start": [0, 0], "end": [0, 50], "mm": 10},
                    ],
                ),
                "tolerance": ("最大残差 mm", 0.1),
            },
            scale,
            "给出毫米每像素和逐标尺误差",
            "相互矛盾的比例不得通过",
        ),
        Feature(
            104,
            "多层 BOM 展开",
            "按套数汇总共享子件，导出末级采购表",
            {
                "root": ("总成号", "A"),
                "sets": ("套数", 3),
                "links": (
                    "父子关系及用量",
                    [
                        {"parent": "A", "child": "B", "qty": 2},
                        {"parent": "B", "child": "C", "qty": 4},
                        {"parent": "A", "child": "C", "qty": 1},
                    ],
                ),
            },
            explode,
            "共享件 C 汇总为 27 件",
            "循环、孤岛及重复边拒绝",
        ),
        Feature(
            105,
            "棒材切件排样",
            "按长件优先分配切缝与余料",
            {
                "stock": ("母材长 mm", 6000),
                "kerf": ("每件切缝 mm", 3),
                "parts": (
                    "零件长度与数量",
                    [
                        {"id": "套", "length": 2997, "qty": 2},
                        {"id": "轴", "length": 2000, "qty": 3},
                    ],
                ),
            },
            bars,
            "逐根列出零件及剩余量，材料收支闭合",
            "含切缝超过母材时拒绝",
        ),
        Feature(
            106,
            "用料变更追踪",
            "逐件比较料号、版次、材料和数量，保留旧值",
            {
                "before": (
                    "变更前",
                    [{"id": "P01", "revision": "A", "qty": 2, "material": "钢"}],
                ),
                "after": (
                    "变更后",
                    [{"id": "P01", "revision": "B", "qty": 1, "material": "铜"}],
                ),
            },
            changes,
            "换料与数量变更分别标识",
            "同一清单重复料号时拒绝",
        ),
        Feature(
            107,
            "图纸基准配准",
            "用成对标志点求二维刚性变换，不引入缩放",
            {
                "pairs": (
                    "扫描与图纸坐标 mm",
                    [
                        {"scan": [0, 0], "drawing": [3, 4]},
                        {"scan": [20, 0], "drawing": [3, 24]},
                    ],
                ),
                "tolerance": ("误差限值 mm", 0.01),
            },
            align,
            "样例旋转 90 度并平移 [3,4]",
            "退化或超差点集拒绝",
        ),
        Feature(
            108,
            "反求孔系分度圆",
            "从测得孔心拟合圆心、节圆和等分偏差",
            {"centers": ("圆周孔心 XY mm", [[50, 0], [0, 50], [-50, 0], [0, -50]])},
            pitch,
            "给出逐孔半径偏差和按角度排序的间隔误差",
            "共线或重复孔心拒绝",
        ),
        Feature(
            109,
            "封闭环尺寸链",
            "按正负方向累加名义尺寸，以最坏组合传播公差",
            {
                "chain": (
                    "构成环",
                    [
                        {"id": "座", "sign": 1, "dimension": "20 ± 0.2 mm"},
                        {"id": "轴", "sign": -1, "dimension": "19.5 ± 0.1 mm"},
                    ],
                )
            },
            stack,
            "样例间隙范围 0.2 至 0.8 mm",
            "零方向拒绝，负下限提示风险",
        ),
        Feature(
            110,
            "实测尺寸区间复核",
            "将毫米实测值及其不确定区间与图纸公差比较",
            {
                "readings": (
                    "读数、半宽与图纸规格",
                    [
                        {
                            "id": "D1",
                            "spec": "50 ± 0.1 mm",
                            "measured": 50.08,
                            "uncertainty": 0.03,
                        }
                    ],
                )
            },
            inspect,
            "交叠边界判需复测，导出偏差表",
            "不确定度为负时拒绝",
        ),
    ]
