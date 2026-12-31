"""Self-contained SVG overlays. Only XML-escaped text enters user-visible labels."""

import itertools
from html import escape

from .core import Result
from .post_base import card, real, require, schema, seq, whole, word

INK = "#f2f7ff"
MUTE = "#b5c7de"
ACCENT = "#63dfcc"
GOLD = "#ffbf77"
BLUE = "#7bb3ff"
VIOLET = "#c4adff"
RED = "#ff8e95"
PAPER = "#102037"
PALETTE = [ACCENT, BLUE, GOLD, VIOLET, RED]
TITLE = ("标题", "选矿工段 · 演练数据")
UNIT = ("单位", "t/h")
VALUES = (
    "名称与数值",
    [
        {"name": "原料一", "value": 63},
        {"name": "原料二", "value": 42},
        {"name": "原料三", "value": 21},
    ],
)


def txt(x, y, label, size=22, color=INK, anchor="start"):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{escape(str(label))}</text>'


def line(x, y, a, b, color="#3a536e", width=2):
    return f'<line x1="{x}" y1="{y}" x2="{a}" y2="{b}" stroke="{color}" stroke-width="{width}"/>'


def rect(x, y, w, h, color, animate=False, r=4):
    require(w >= -1e-6 and h >= -1e-6, "图形尺寸异常")
    a = (
        f'<animate attributeName="width" from="0" to="{max(0, w)}" dur="0.8s" fill="freeze"/>'
        if animate
        else ""
    )
    return f'<rect x="{x}" y="{y}" width="{max(0, w)}" height="{max(0, h)}" rx="{r}" fill="{color}">{a}</rect>'


def fade(items, delay=0.0):
    return f'<g><animate attributeName="opacity" values="0;0;1" keyTimes="0;{delay + 0.02};1" dur="1s" fill="freeze"/>{items}</g>'


def output(d, slug, body, details, transparent=False):
    title = word(d["title"], 24)
    heading = ""
    if not transparent:
        heading = (
            rect(0, 0, 1280, 720, PAPER, r=0)
            + rect(49, 48, 7, 36, ACCENT)
            + txt(74, 77, title, 33)
        )
        if "unit" in d:
            heading += txt(1220, 74, word(d["unit"], 10), 22, MUTE, "end")
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720" role="img" font-family="PingFang SC, Noto Sans CJK SC, sans-serif"><title>{escape(title)}</title>{heading}{body}</svg>'
    return Result(
        f"已生成 {title} 的 1280 × 720 矢量图层",
        details,
        ["支持 SMIL 的查看器可播放入场动效。静态导入保留最终画面。"],
        {slug + ".svg": svg.encode()},
    )


def values(items, lo=0, hi=9):
    rows = []
    names = set()
    for c in schema(items, "name value", hi=hi):
        name = word(c["name"], 8)
        require(name not in names, "分类名重复")
        names.add(name)
        rows.append((name, real(c["value"], lo, 1e6)))
    return rows


def rank(d):
    rows = sorted(values(d["rows"]), key=lambda t: -t[1])
    top = rows[0][1]
    require(top > 0, "不能用全零数据排名")
    body = ""
    for i, (name, v) in enumerate(rows):
        y = 144 + i * 58
        body += (
            txt(52, y + 20, name)
            + rect(264, y, 764, 22, "#253b53")
            + rect(264, y, 764 * v / top, 22, ACCENT if not i else BLUE, True)
            + txt(1210, y + 20, f"{v:g}", 22, INK, "end")
        )
    return output(d, "rank", body, {"order": [x[0] for x in rows], "max": top})


def trend(d):
    points = [
        (real(x["second"], 0, 86400), real(x["value"]))
        for x in schema(d["points"], "second value", 2, 180)
    ]
    require(
        all(p[0] < q[0] for p, q in itertools.pairwise(points)),
        "时间必须递增",
    )
    lo = min(x[1] for x in points)
    hi = max(x[1] for x in points)
    if hi == lo:
        hi = lo + 1
    x0, x1 = points[0][0], points[-1][0]
    xy = [
        (210 + 970 * (x - x0) / (x1 - x0), 600 - 430 * (y - lo) / (hi - lo))
        for x, y in points
    ]

    def label(n):
        return f"{n:.5g}"

    body = (
        txt(56, 177, label(hi), 20, MUTE)
        + txt(56, 607, label(lo), 20, MUTE)
        + line(210, 600, 1180, 600)
        + line(210, 170, 210, 600)
    )
    path = " ".join(f"{x:.3f},{y:.3f}" for x, y in xy)
    body += f'<polyline points="{path}" fill="none" stroke="{ACCENT}" stroke-width="5" pathLength="1" stroke-dasharray="1 1"><animate attributeName="stroke-dashoffset" from="1" to="0" dur="1.6s" fill="freeze"/></polyline>'
    body += txt(210, 651, f"{x0:g} s", 22, MUTE) + txt(
        1180, 651, f"{x1:g} s", 22, MUTE, "end"
    )
    return output(
        d,
        "trend",
        body,
        {"low": lo, "high": hi, "coordinates": [list(row) for row in xy]},
    )


def stack(d):
    labels = [word(v, 7) for v in seq(d["series"], 2, 4)]
    require(len(set(labels)) == len(labels), "成分名称重复")
    sizes = []
    body = "".join(
        rect(72 + j * 284, 130, 21, 21, PALETTE[j]) + txt(106 + j * 284, 150, v)
        for j, v in enumerate(labels)
    )
    for i, row in enumerate(schema(d["rows"], "name values", hi=6)):
        vals = [real(v, 0, 1e6) for v in seq(row["values"], len(labels), len(labels))]
        total = sum(vals)
        require(total > 0, "组内合计必须为正数")
        shares = [v / total for v in vals]
        sizes.append(shares)
        y = 208 + 76 * i
        x = 260
        body += txt(54, y + 29, word(row["name"], 8))
        for j, f in enumerate(shares):
            w = f * 930
            body += rect(x, y, w, 42, PALETTE[j], True, 0)
            if w >= 84:
                body += txt(x + w / 2, y + 28, f"{f:.1%}", 19, PAPER, "middle")
            x += w
    return output(d, "composition", body, {"shares": sizes, "series": labels})


def waterfall(d):
    start = real(d["initial"], -1e6, 1e6)
    rows = values(d["changes"], -1e6, 6)
    trail = [start]
    for _, v in rows:
        trail.append(trail[-1] + v)
    low = min(0, *trail)
    high = max(0, *trail)
    require(high > low, "所有数据为零")

    def y(v):
        return 580 - 390 * (v - low) / (high - low)

    stride = 1150 / (len(rows) + 2)
    body = line(55, y(0), 1225, y(0))
    bars = (
        [("起点", 0, start, BLUE)]
        + [
            (n, trail[i], trail[i + 1], ACCENT if v >= 0 else RED)
            for i, (n, v) in enumerate(rows)
        ]
        + [("合计", 0, trail[-1], BLUE)]
    )
    for i, (name, a, b, color) in enumerate(bars):
        x = 65 + i * stride
        if i:
            body += line(
                x - stride * 0.23, y(bars[i - 1][2]), x, y(bars[i - 1][2]), MUTE
            )
        top = min(y(a), y(b))
        cap = txt(x + stride * 0.385, top - 14, f"{b - a:.5g}", 18, INK, "middle")
        body += fade(
            rect(x, top, stride * 0.77, abs(y(a) - y(b)), color)
            + cap
            + txt(x + stride * 0.385, 640, word(name, 6), 19, MUTE, "middle"),
            i * 0.1,
        )
    return output(d, "waterfall", body, {"cumulative": trail, "net": trail[-1] - start})


def gantt(d):
    events = []
    for r in schema(d["events"], "name start end", hi=20):
        a = whole(r["start"])
        b = whole(r["end"], a + 1)
        events.append((a, b, word(r["name"], 8)))
    events.sort()
    stop = max(b for _, b, _ in events)
    lo = events[0][0]
    lanes = []
    blocks = []
    body = txt(50, 141, f"F{lo}", 21, MUTE) + txt(
        1230, 141, f"F{stop}", 21, MUTE, "end"
    )
    for a, b, n in events:
        j = next((i for i, e in enumerate(lanes) if e <= a), len(lanes))
        if j == len(lanes):
            lanes.append(0)
        require(j < 8, "重叠事件超过八层")
        lanes[j] = b
        w = (b - a) * 1170 / (stop - lo)
        x = 54 + (a - lo) * 1170 / (stop - lo)
        y = 178 + 62 * j
        require(w >= 1, "事件过短，请放大范围")
        body += rect(x, y, w, 42, PALETTE[j % 5], True, 1)
        if w >= 20 * len(n) + 15:
            body += txt(x + 8, y + 28, n, 19, PAPER)
        blocks.append({"name": n, "lane": j, "start": a, "end": b})
    return output(d, "schedule", body, {"lanes": len(lanes), "blocks": blocks})


def stream(d):
    left = real(d["input"], 1e-6, 1e6)
    branches = values(d["branches"], 0, 4)
    require(
        abs(left - sum(v for _, v in branches)) <= left * 1e-8, "分流合计与输入不一致"
    )
    y = 194
    body = txt(70, 160, f"输入 {left:g}", 24) + rect(70, 194, 35, 358, MUTE, r=0)
    heights = []
    for i, (n, v) in enumerate(branches):
        h = 358 * v / left
        require(h >= 12, "分支过细，请分级展示")
        heights.append(h)
        right = y + i * 38 - 19 * (len(branches) - 1)
        curve = f"M105 {y} C440 {y} 480 {right} 845 {right} v{h} C480 {right + h} 440 {y + h} 105 {y + h} Z"
        body += fade(
            f'<path d="{curve}" fill="{PALETTE[i]}" fill-opacity="0.78"/>'
            + txt(875, right + h / 2 + 7, f"{n}  {v:g}", 20),
            i * 0.19,
        )
        y += h
    return output(
        d, "streams", body, {"widths_px": heights, "sum": sum(v for _, v in branches)}
    )


def bullet(d):
    maxv = real(d["ceiling"], 1e-6, 1e7)
    body = ""
    delta = []
    for i, r in enumerate(schema(d["rows"], "name actual target", hi=7)):
        a, b = real(r["actual"], 0, maxv), real(r["target"], 0, maxv)
        y = 152 + 70 * i
        delta.append(a - b)
        tx = 265 + b * 717 / maxv
        body += (
            txt(54, y + 18, word(r["name"], 8))
            + rect(265, y, 717, 20, "#243950")
            + rect(265, y, 717 * a / maxv, 20, ACCENT if a >= b else GOLD, True)
        )
        body += line(tx, y - 10, tx, y + 30, INK, 4) + txt(
            1220, y + 18, f"{a:.4g} / {b:.4g}", 19, INK, "end"
        )
    return output(d, "target", body, {"actual_minus_target": delta, "ceiling": maxv})


def envelope(d):
    rows = []
    for r in schema(d["points"], "estimate low high", 2, 240):
        a, b = real(r["low"]), real(r["high"])
        require(a <= b, "区间下限不能高于上限")
        rows.append([a, real(r["estimate"], a, b), b])
    lo = min(p[0] for p in rows)
    hi = max(p[2] for p in rows)
    require(lo < hi, "区间没有跨度")

    def coords(index):
        return [
            f"{220 + 948 * i / (len(rows) - 1):.4f},{596 - 410 * (p[index] - lo) / (hi - lo):.4f}"
            for i, p in enumerate(rows)
        ]

    band = " ".join(coords(0) + coords(2)[::-1])
    mid = " ".join(coords(1))
    body = txt(55, 191, f"{hi:.5g}", 22, MUTE) + txt(55, 601, f"{lo:.5g}", 22, MUTE)
    body += fade(
        f'<polygon points="{band}" fill="{BLUE}" fill-opacity=".32"/><polyline points="{mid}" fill="none" stroke="{ACCENT}" stroke-width="5"/>'
    )
    body += txt(218, 650, "等距样本序号　1", 20, MUTE) + txt(
        1170, 650, str(len(rows)), 20, MUTE, "end"
    )
    return output(
        d,
        "bounds",
        body,
        {"range": [lo, hi], "max_span": max(c - a for a, _, c in rows)},
    )


def lower(d):
    name = word(d["title"], 16)
    subtitle = word(d["subtitle"], 28)
    ms = whole(d["duration_ms"], 80, 3000, "入场毫秒")
    content = (
        rect(58, 515, 744, 142, PAPER, r=12)
        + rect(58, 515, 9, 142, ACCENT)
        + txt(94, 578, name, 36)
        + txt(95, 624, subtitle, 22, MUTE)
    )
    body = f'<g><animateTransform attributeName="transform" type="translate" from="-846 0" to="0 0" dur="{ms}ms" fill="freeze" calcMode="spline" keyTimes="0;1" keySplines=".2 .7 .3 1"/>{content}</g>'
    return output(
        d,
        "lower_third",
        body,
        {"safe_rect": [58, 515, 802, 657], "animation_ms": ms},
        True,
    )


def leaders(d):
    pins = []
    for r in schema(d["labels"], "name x y", hi=18):
        pins.append(
            (
                whole(r["y"], 15, 705, "锚点纵坐标"),
                whole(r["x"], 285, 995, "锚点横坐标"),
                word(r["name"], 8),
            )
        )
    require(len({(x, y) for y, x, _ in pins}) == len(pins), "锚点重复")
    placed = []
    body = ""
    for left in (True, False):
        side = sorted(row for row in pins if (row[1] < 640) == left)
        y0 = 0
        require(len(side) <= 10, "单侧标注超过十个")
        for j, (y, x, label) in enumerate(side):
            yy = min(655 - 62 * (len(side) - j - 1), max(y0 + 62, y))
            y0 = yy
            elbow, stop, box = (270, 238, 26) if left else (1010, 1042, 1042)
            body += fade(
                line(x, y, elbow, yy, ACCENT)
                + line(elbow, yy, stop, yy, ACCENT)
                + rect(box, yy - 22, 212, 44, PAPER)
                + txt(box + 106, yy + 7, label, 20, INK, "middle")
                + f'<circle cx="{x}" cy="{y}" r="6" fill="{ACCENT}"/>',
                j * 0.07,
            )
            placed.append(
                {
                    "label": label,
                    "box": [box, yy - 22, box + 212, yy + 22],
                    "anchor": [x, y],
                }
            )
    return output(d, "leaders", body, {"positions": placed}, True)


def features():
    return [
        card(
            171,
            "条形排名动效",
            "按数值稳定排序，使用同一零基准",
            {"title": TITLE, "unit": UNIT, "rows": VALUES},
            rank,
            "最大项达到满宽，相同数值顺序不变",
            "拒绝负数、重复名称或全零",
        ),
        card(
            172,
            "不等时采样折线",
            "横轴按采样秒数映射，保留停机间隔",
            {
                "title": TITLE,
                "unit": UNIT,
                "points": (
                    "采样时刻与数值",
                    [
                        {"second": 0, "value": 20},
                        {"second": 2, "value": 14},
                        {"second": 10, "value": 32},
                    ],
                ),
            },
            trend,
            "2 秒处在 10 秒全段的五分之一",
            "时间倒序或重合被拒绝",
        ),
        card(
            173,
            "组分占比动画",
            "多组数据分别归一化到 100%",
            {
                "title": TITLE,
                "series": ("成分名", ["固体", "水"]),
                "rows": (
                    "按成分顺序填写数值",
                    [
                        {"name": "入口", "values": [30, 70]},
                        {"name": "出口", "values": [36, 24]},
                    ],
                ),
            },
            stack,
            "分组总和为 1，标签对应列顺序",
            "列数不符或合计为零被拒",
        ),
        card(
            174,
            "增减瀑布图",
            "逐步叠加正负变化并显示终点",
            {
                "title": TITLE,
                "unit": UNIT,
                "initial": ("初始值", 75),
                "changes": (
                    "增减明细",
                    [{"name": "新增", "value": 14}, {"name": "损耗", "value": -19}],
                ),
            },
            waterfall,
            "最终值为 70，支持跨越零线",
            "全零数据拒绝",
        ),
        card(
            175,
            "并行工序排布",
            "为重叠工序分配最少轨道，横轴使用帧号",
            {
                "title": TITLE,
                "events": (
                    "名称、起帧、尾界",
                    [
                        {"name": "进料", "start": 0, "end": 60},
                        {"name": "取样", "start": 24, "end": 36},
                        {"name": "回收", "start": 60, "end": 96},
                    ],
                ),
            },
            gantt,
            "首尾相接的工序可共用一轨",
            "过窄不可见或同时超过八轨会拒绝",
        ),
        card(
            176,
            "分流带宽动画",
            "按一个入口和多个出口的实际量绘制守恒分流",
            {
                "title": TITLE,
                "unit": UNIT,
                "input": ("输入合计", 100),
                "branches": (
                    "输出分支",
                    [{"name": "产品", "value": 36}, {"name": "回流", "value": 64}],
                ),
            },
            stream,
            "分支宽度与数量成正比",
            "分流不闭合时拒绝出图",
        ),
        card(
            177,
            "实测与目标对照",
            "实测进度条配合独立目标刻线",
            {
                "title": TITLE,
                "unit": UNIT,
                "ceiling": ("统一刻度上限", 100),
                "rows": (
                    "实测与目标",
                    [
                        {"name": "一线", "actual": 84, "target": 75},
                        {"name": "二线", "actual": 73, "target": 86},
                    ],
                ),
            },
            bullet,
            "目标位置按公共上限计算，保留负差值",
            "超出标尺范围拒绝",
        ),
        card(
            178,
            "不确定区间带",
            "逐点对照估计与上下界，绘制等距样本包络",
            {
                "title": TITLE,
                "unit": UNIT,
                "points": (
                    "估计和区间",
                    [
                        {"estimate": 30, "low": 27, "high": 34},
                        {"estimate": 24, "low": 20, "high": 28},
                        {"estimate": 38, "low": 34, "high": 40},
                    ],
                ),
            },
            envelope,
            "包络包含全部估计点",
            "上下界倒置或估计越界拒绝",
        ),
        card(
            179,
            "透明讲解字幕条",
            "生成带缓入轨迹的可叠加标题与说明",
            {
                "title": ("主标题", "浮选槽"),
                "subtitle": ("补充说明", "工艺示意 · 参数需经现场核实"),
                "duration_ms": ("入场毫秒", 460),
            },
            lower,
            "入场后文字位于画面下部安全区域",
            "超长文字或异常时长拒绝",
        ),
        card(
            180,
            "零件引线避让",
            "按左右区域排列标注牌并导出透明图层",
            {
                "title": ("图层名", "泵体部件"),
                "labels": (
                    "锚点与名称，1280 × 720 坐标",
                    [
                        {"name": "入口", "x": 302, "y": 220},
                        {"name": "端盖", "x": 418, "y": 225},
                        {"name": "主轴", "x": 880, "y": 430},
                    ],
                ),
            },
            leaders,
            "同侧标注牌不重叠，保留原锚点",
            "重复或位于图外的点不可用",
        ),
    ]
