"""Engineering handoff materials made from explicit survey and inventory tables."""

import math
from itertools import pairwise
from xml.sax.saxutils import escape

from ..production_lab.industry_common import (
    check,
    integer,
    number,
    positive,
    rows,
    svg,
    text,
    vector,
    worksheet,
)
from .base import Result, Task


def tags(d):
    register = {
        r["id"]: text(r["service"]) for r in rows(d["register"], "id service", key="id")
    }
    seen = set()
    found = set()
    ledger = []
    for r in rows(d["sheets"], "sheet tag service"):
        sheet, tag, service = text(r["sheet"]), text(r["tag"]), text(r["service"])
        check((sheet, tag) not in seen, "同页重复登记位号")
        seen.add((sheet, tag))
        found.add(tag)
        state = (
            "未入册"
            if tag not in register
            else "用途冲突"
            if register[tag] != service
            else "相符"
        )
        ledger.append([tag, sheet, service, register.get(tag), state])
    for k, v in register.items():
        if k not in found:
            ledger.append([k, None, None, v, "未见图页"])
    count = sum(r[-1] != "相符" for r in ledger)
    return Result(
        f"图册对照发现 {count} 项差异",
        {"items": ledger, "issues": count},
        files={
            "tags.csv": worksheet(
                ["位号", "图页", "图上用途", "台账用途", "状态"], ledger
            )
        },
    )


def strands(d):
    links = {}
    for r in rows(d["cores"], "id start end", key="id"):
        a, b = text(r["start"]), text(r["end"])
        check(a != b, "两端不能为同一端子")
        links.setdefault(a, []).append((r["id"], b))
        links.setdefault(b, []).append((r["id"], a))
    source, target = text(d["source"]), text(d["target"])
    check(source in links and source != target, "起点未知或起止相同")
    node = source
    path = []
    visited = set()
    while True:
        if node in visited:
            status = "环路"
            break
        visited.add(node)
        options = [(k, end) for k, end in links[node] if not path or k != path[-1][0]]
        if len(options) > 1:
            status = "分叉"
            break
        if node == target:
            status = "到达" if not options else "终点另有延伸"
            break
        if not options:
            status = "中途断开"
            break
        tag, end = options[0]
        path.append([tag, node, end])
        node = end
    return Result(
        f"{status} · 停于 {node}",
        {"status": status, "stop": node, "path": path},
        ["按无向线芯记录逐段追踪，只供文档核对，未验证现场通断。"],
        {"trace.csv": worksheet(["线芯", "从", "到"], path)},
    )


def spools(d):
    start = number(d["origin"])
    items = rows(d["pieces"], "id mm", 2, key="id")
    seams = rows(d["joints"], "id gap", len(items) - 1, len(items) - 1, "id")
    marks = []
    x = start
    for (left, right), seam in zip(pairwise(items), seams, strict=True):
        x += positive(left["mm"])
        gap = number(seam["gap"], "间隔", 0)
        marks.append([seam["id"], left["id"], right["id"], x, x + gap, x + gap / 2])
        x += gap
    x += positive(items[-1]["mm"])
    return Result(
        f"展开终点里程 {x:g} mm",
        {"end_mm": x, "span_mm": x - start, "joints": marks},
        ["按图上展开顺序累积，间隔独立于成品段长，未计变形。"],
        {
            "station.csv": worksheet(
                ["接头", "前件", "后件", "前端面 mm", "后端面 mm", "中心里程 mm"], marks
            )
        },
    )


def ports(d):
    def read(p):
        xyz = vector(p["center"])
        v = vector(p["normal"])
        length = math.hypot(*v)
        check(length > 1e-8, "端面法向量为零")
        return xyz, [x / length for x in v]

    first, second = rows(d["ports"], "id center normal", 2, 2, "id")
    a, u = read(first)
    b, v = read(second)
    delta = [y - x for x, y in zip(a, b, strict=True)]
    axial = math.fsum(x * y for x, y in zip(delta, u, strict=True))
    radial = math.hypot(*(x - axial * y for x, y in zip(delta, u, strict=True)))
    c = -math.fsum(x * y for x, y in zip(u, v, strict=True))
    angle = math.degrees(math.acos(max(-1, min(1, c))))
    return Result(
        f"横向偏移 {radial:.6g} mm，法向偏角 {angle:.6g}°",
        {"axial_mm": axial, "radial_mm": radial, "opposition_error_deg": angle},
        ["以第一端面向外法向为轴，两个外法向反向时偏角为零。"],
    )


def signal(d):
    low, high = vector(d["scale"], 2)
    check(low != high, "量程两端不能相同")
    unit = text(d["unit"])
    data = []
    for r in rows(d["samples"], "id ma"):
        raw = number(r["ma"], "记录电流", -1000, 1000)
        data.append(
            [
                text(r["id"]),
                raw,
                low + (raw - 4) * (high - low) / 16 if 4 <= raw <= 20 else None,
                unit,
                "范围内" if 4 <= raw <= 20 else "超量程",
            ]
        )
    return Result(
        f"有 {sum(x[2] is None for x in data)} 条记录超出映射范围",
        {"samples": data},
        ["只转换已记录的 4–20 mA 线性量，超界不外推。"],
        {
            "translation.csv": worksheet(
                ["时点", "读数 mA", "换算值", "单位", "状态"], data
            )
        },
    )


def coverage(d):
    length = positive(d["length"])
    spans = []
    for r in rows(d["records"], "id start end", key="id"):
        a, b = number(r["start"]), number(r["end"])
        check(0 <= a < b <= length, "检视范围越界")
        spans.append((a, b))
    front = total = 0
    missing = []
    for a, b in sorted(spans):
        total += b - a
        if front < a:
            missing.append([front, a])
        front = max(front, b)
    if front < length:
        missing.append([front, length])
    covered = length - math.fsum(b - a for a, b in missing)
    return Result(
        f"记录覆盖 {100 * covered / length:.5g}%，空白 {len(missing)} 段",
        {
            "coverage_pct": 100 * covered / length,
            "unseen_mm": missing,
            "excess_mm": max(0, total - covered),
        },
        ["按展开里程合并记录，重叠不重复计入。覆盖不表示检验结论。"],
        {
            "gaps.csv": worksheet(
                ["起点 mm", "终点 mm", "未覆盖长度 mm"],
                [[a, b, b - a] for a, b in missing],
            )
        },
    )


def hysteresis(d):
    def branch(key):
        seq = rows(d[key], "reference observed", 2)
        values = {}
        for r in seq:
            ref = number(r["reference"])
            check(ref not in values, "单程参考点重复")
            values[ref] = number(r["observed"])
        check(
            list(values) == sorted(values, reverse=key == "fall"), "各程参考点次序错误"
        )
        return values

    up, down = branch("rise"), branch("fall")
    check(up.keys() == down.keys(), "往返参考点不一致")
    data = [[k, v - k, down[k] - k, abs(v - down[k])] for k, v in up.items()]
    worst = max(data, key=lambda r: r[3])
    return Result(
        f"最大往返差 {worst[3]:.6g}",
        {
            "worst_reference": worst[0],
            "max_hysteresis": worst[3],
            "max_abs_error": max(abs(x) for r in data for x in r[1:3]),
            "errors": data,
        },
        ["各列使用相同工程单位，保留方向误差与往返差，不签发校准结论。"],
        {"loop.csv": worksheet(["参考值", "升程偏差", "降程偏差", "往返差"], data)},
    )


def survey(d):
    z = number(d["start"])
    end = number(d["end"])
    levels = []
    for r in rows(d["legs"], "id distance dz", key="id"):
        levels.append([r["id"], positive(r["distance"]), number(r["dz"])])
    length = math.fsum(r[1] for r in levels)
    misclosure = z + math.fsum(r[2] for r in levels) - end
    output = []
    for key, dist, dz in levels:
        corr = -misclosure * dist / length
        z += dz + corr
        output.append([key, dz, corr, z])
    return Result(
        f"原始闭合差 {misclosure:.6g} m",
        {"misclosure_m": misclosure, "levels": output},
        ["仅按测段长度比例分配闭合差，原始高差与改正数并列保留。"],
        {
            "levels.csv": worksheet(
                ["测段", "实测高差 m", "改正 m", "调整后高程 m"], output
            )
        },
    )


def kits(d):
    units = integer(d["request"], "套数")
    data = []
    available = []
    for r in rows(d["stock"], "id each on_hand reserved", key="id"):
        per = integer(r["each"], "每套用量")
        count = integer(r["on_hand"], "账面数量", 0, 10**7)
        left = count - integer(r["reserved"], "预留量", 0, count)
        available.append(left // per)
        data.append(
            [r["id"], left, per * units, max(0, per * units - left), left // per]
        )
    cap = min(available)
    return Result(
        f"未预留库存可齐套 {cap} 套",
        {
            "capacity": cap,
            "fulfillable": min(cap, units),
            "limits": [r[0] for r in data if r[4] == cap],
            "pick": data,
        },
        files={
            "kits.csv": worksheet(["料号", "可用", "需求", "缺量", "可配套数"], data)
        },
    )


def redline(d):
    w, h = [positive(x) for x in vector(d["page"], 2)]
    rects = []
    marks = []
    for i, r in enumerate(rows(d["issues"], "id rect note", most=60, key="id"), 1):
        x, y, a, b = vector(r["rect"], 4)
        check(
            x >= 0 and y >= 0 and min(a, b) > 0 and x + a <= w and y + b <= h,
            "标记矩形越过图纸",
        )
        note = text(r["note"], "批注", 180)
        marks.append([i, r["id"], x, y, a, b, note])
        size = min(a, b, w / 30, h / 30) / 2
        rects.append(
            f'<g><title>{escape(r["id"] + " " + note)}</title><rect x="{x}" y="{y}" width="{a}" height="{b}" fill="#f16a23" fill-opacity=".12" stroke="#be3532" stroke-width="{size / 10}"/><text x="{x + size / 8}" y="{y + size}" font-size="{size}" fill="#8c1515">{i}</text></g>'
        )
    return Result(
        f"已生成 {len(marks)} 处复核标记",
        {"marks": marks, "page": [w, h]},
        ["原点为左上，Y 向下。请按原图同一视口叠加透明图层，完整批注见 CSV。"],
        {
            "overlay.svg": svg(f"0 0 {w} {h}", "".join(rects)),
            "issues.csv": worksheet(
                ["序号", "问题号", "左", "上", "宽", "高", "批注"], marks
            ),
        },
    )


def features():
    return [
        Task(
            291,
            "图页位号与台账对照",
            "联查图纸及设备台账，列出失配用途和两端漏项",
            {
                "register": (
                    "位号和登记用途",
                    [{"id": "M1", "service": "输送"}, {"id": "M2", "service": "计量"}],
                ),
                "sheets": (
                    "图页、位号和图上用途",
                    [
                        {"sheet": "P1", "tag": "M1", "service": "输送"},
                        {"sheet": "P2", "tag": "M3", "service": "取样"},
                    ],
                ),
            },
            tags,
            "同一位号可跨页追溯，未绘设备仍单列",
            "同页重复登记同一位号拒绝",
        ),
        Task(
            292,
            "线芯端子连续追图",
            "循无向线芯表追踪指定起终端，遇分叉或断点停止",
            {
                "source": ("起点", "A"),
                "target": ("预期终点", "C"),
                "cores": (
                    "线号和两端唯一端子名",
                    [
                        {"id": "W2", "start": "C", "end": "B"},
                        {"id": "W1", "start": "A", "end": "B"},
                    ],
                ),
            },
            strands,
            "反向登记的线芯可按追图方向还原",
            "线芯两端相同拒绝",
        ),
        Task(
            293,
            "预制段接头里程表",
            "按成品段长和接头间隔列出两端面及中心里程",
            {
                "origin": ("起始里程 mm", 200),
                "pieces": (
                    "顺序段号和成品长 mm",
                    [{"id": "P1", "mm": 800}, {"id": "P2", "mm": 600}],
                ),
                "joints": ("顺序接头号和间隔 mm", [{"id": "J1", "gap": 4}]),
            },
            spools,
            "终点包含每个接头间隔一次",
            "接头数与段数不匹配拒绝",
        ),
        Task(
            294,
            "交接端面姿态差",
            "将中心偏移分解到首端法向及平面内并核对两外法向",
            {
                "ports": (
                    "端号、中心 XYZ mm 和外法向",
                    [
                        {"id": "甲", "center": [0, 0, 0], "normal": [0, 0, 2]},
                        {"id": "乙", "center": [3, 4, 2], "normal": [0, 0, -1]},
                    ],
                )
            },
            ports,
            "法向单位化后求轴向距离、横向距离和反向偏角",
            "零法向拒绝",
        ),
        Task(
            295,
            "模拟量记录还原",
            "按给定 4 mA 和 20 mA 端点恢复历史工程值",
            {
                "scale": ("两个端点对应工程值", [10, 110]),
                "unit": ("工程单位", "mm"),
                "samples": (
                    "时点和历史电流 mA",
                    [{"id": "T1", "ma": 12}, {"id": "T2", "ma": 21}],
                ),
            },
            signal,
            "越界留空，反向量程保留方向",
            "端点工程值相同拒绝",
        ),
        Task(
            296,
            "检视里程漏段定位",
            "按同一展开轴合并检视记录，导出未覆盖区间与重复长度",
            {
                "length": ("全长 mm", 100),
                "records": (
                    "记录号和起止里程 mm",
                    [
                        {"id": "A", "start": 10, "end": 50},
                        {"id": "B", "start": 30, "end": 90},
                    ],
                ),
            },
            coverage,
            "首尾空白与中途漏段均列出",
            "记录越过全长拒绝",
        ),
        Task(
            297,
            "仪表往返示值差",
            "对齐升降两程相同参考点，保留方向偏差与最大往返差",
            {
                "rise": (
                    "升程参考与示值",
                    [
                        {"reference": 0, "observed": 0.1},
                        {"reference": 10, "observed": 10.2},
                    ],
                ),
                "fall": (
                    "降程参考与示值",
                    [
                        {"reference": 10, "observed": 10.1},
                        {"reference": 0, "observed": 0.4},
                    ],
                ),
            },
            hysteresis,
            "最大绝对示值误差与最大往返差分列",
            "往返参考点不一致拒绝",
        ),
        Task(
            298,
            "水准记录闭合复算",
            "按已知起止高程核对高差，按段长分配改正量",
            {
                "start": ("起点高程 m", 100),
                "end": ("终点高程 m", 103),
                "legs": (
                    "测段、长度 m 和实测高差 m",
                    [
                        {"id": "A", "distance": 100, "dz": 1.02},
                        {"id": "B", "distance": 300, "dz": 2.02},
                    ],
                ),
            },
            survey,
            "各段改正数之和抵消原始闭合差",
            "测段长度为零拒绝",
        ),
        Task(
            299,
            "随机备件齐套核对",
            "扣除既有预留后计算可交套数、限制料号和逐项缺量",
            {
                "request": ("交接需求套数", 5),
                "stock": (
                    "料号、每套用量、库存与预留数",
                    [
                        {"id": "A", "each": 3, "on_hand": 16, "reserved": 4},
                        {"id": "B", "each": 2, "on_hand": 10, "reserved": 0},
                    ],
                ),
            },
            kits,
            "按整件向下取整，所有同等限制项均保留",
            "预留量超过库存拒绝",
        ),
        Task(
            300,
            "图纸复核透明标记层",
            "将原图像素坐标中的问题矩形映射到同视口 SVG 与批注清单",
            {
                "page": ("图页宽高 px", [1600, 900]),
                "issues": (
                    "问题号、左上角及宽高 px 和批注",
                    [
                        {"id": "R01", "rect": [80, 60, 350, 160], "note": "核对分图号"},
                        {
                            "id": "R02",
                            "rect": [1200, 700, 300, 140],
                            "note": "复核修订栏",
                        },
                    ],
                ),
            },
            redline,
            "图层编号与清单逐条对应，文字只在提示与清单中出现",
            "图框外标记拒绝",
        ),
    ]
