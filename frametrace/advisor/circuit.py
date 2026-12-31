"""Directed material flows. Validate a forward DAG before drawing any return edge."""

from __future__ import annotations

import re
from collections import Counter, deque
from hashlib import sha256
from html import escape
from math import ceil
from unicodedata import east_asian_width

from ..production import need

KINDS = {"main": "主线", "recycle": "返料"}
COLORS = {"main": "#66e1c6", "recycle": "#ffbf73"}


def _route(adj, start, end):
    """A return is justified by actual forward edges, never another return."""
    queue = deque([start])
    previous = {start: None}
    while queue:
        current = queue.popleft()
        if current == end:
            route = []
            while current is not None:
                route.append(current)
                current = previous[current]
            return route[::-1]
        for item in adj[current]:
            if item not in previous:
                previous[item] = current
                queue.append(item)
    return []


def analyze(data):
    need(
        type(data) is dict and set(data) == {"stages", *KINDS}, "需提供工序、主线与返料"
    )
    stages = data["stages"]
    need(type(stages) is list and 2 <= len(stages) <= 100, "请提供 2 至 100 个工序")
    need(
        all(type(v) is str and re.fullmatch(r"\w[\w-]{0,63}", v) for v in stages),
        "请使用脱敏工序代号",
    )
    rank = {v: i for i, v in enumerate(stages)}
    need(len(rank) == len(stages), "主线阶段重复")
    adj = {k: [] for k in rank}
    wrong, duplicates, loops, broken, paths = [], [], [], [], []
    seen = set()
    for kind, lo, hi in (("main", 1, 500), ("recycle", 0, 100)):
        edges = data[kind]
        need(
            type(edges) is list and lo <= len(edges) <= hi,
            f"{KINDS[kind]}需 {lo} 至 {hi} 条连接",
        )
        for i, pair in enumerate(edges, 1):
            need(
                type(pair) is list
                and len(pair) == 2
                and all(type(v) is str and v in rank for v in pair)
                and pair[0] != pair[1],
                f"{KINDS[kind]}第 {i} 条 · 设备不存在或自身回流",
            )
            a, b = pair
            if (a, b) in seen:
                duplicates.append([a, b])
            seen.add((a, b))
            if kind == "main":
                if rank[a] >= rank[b]:
                    wrong.append([a, b])
                else:
                    adj[a].append(b)
            else:
                path = _route(adj, b, a)
                if path:
                    loops.append([a, b])
                    paths.append({"from": a, "to": b, "main": path})
                else:
                    broken.append([a, b])

    reach = {}
    for node in reversed(stages):
        reach[node] = {node}
        for child in adj[node]:
            reach[node].update(reach[child])
    targets = {b for edges in adj.values() for b in edges}
    orphan = [v for v in stages if not adj[v] and v not in targets]
    unreachable = [v for v in stages if v not in reach[stages[0]]]
    dead = [v for v in stages if stages[-1] not in reach[v]]
    disconnected = [v for v in stages if v in dead or v in unreachable]
    return {
        "ok": bool(loops) and not (wrong or disconnected or broken or duplicates),
        "missing_recycle": not data["recycle"],
        "wrong_direction": wrong,
        "disconnected": disconnected,
        "unreachable": unreachable,
        "no_exit": dead,
        "isolated": orphan,
        "valid_loops": loops,
        "broken_loops": broken,
        "duplicate_edges": duplicates,
        "return_paths": paths,
    }


def cues(data, captions=None):
    """The path id is stable across unrelated edits, including edge list reordering."""
    need(analyze(data)["ok"], "请修正主线、连通性、重边或返料闭路后再出图")
    if captions is None:
        captions = {}
    edges = {tuple(pair) for k in KINDS for pair in data[k]}
    need(
        type(captions) is dict and captions.keys() <= edges,
        "有标注指向旧连线，请重新绑定流股",
    )
    items = []
    returns = Counter(a for a, _ in data["recycle"])
    for kind, title in KINDS.items():
        for i, (a, b) in enumerate(data[kind], 1):
            # The line number follows the order in the return editor. Only
            # ambiguous senders need it. The path id remains endpoint-based.
            label = f"{title} {i}" if kind == "recycle" and returns[a] > 1 else ""
            caption = captions.get((a, b))
            if (a, b) in captions:
                need(
                    type(caption) is str
                    and 0 < len(caption) <= 120
                    and caption.isprintable()
                    and caption == caption.strip(),
                    "流股标注须为 1 至 120 个单行可见字符",
                )
            note = f" · {caption}" if caption else ""
            verb = "送往" if kind == "main" else "返回"
            key = kind + "-" + sha256(f"{a}\n{b}".encode()).hexdigest()[:16]
            items.append(
                {
                    "key": key,
                    "kind": kind,
                    "from": a,
                    "to": b,
                    **({"line_label": label} if label else {}),
                    "spoken": (f"{label}，" if label else "")
                    + f"物料由 {a} {verb} {b}"
                    + (f"，{caption}" if caption else "")
                    + "。",
                    "screen": f"{label or title} · {a} → {b}{note}",
                }
            )
    return items


def _wrap(text, columns):
    # Allow for full-width glyphs without truncating names or numbers.
    line = ""
    length = 0
    for char in text:
        size = (
            2
            if east_asian_width(char) in "WFA" or char in "MWmw" or char.isupper()
            else 1
        )
        if length + size > columns:
            yield line
            line = ""
            length = 0
        line += char
        length += size
    if line:
        yield line


def _layout(stages, items):
    """Serpentine rows. Route skips above a row and returns below it.

    Inter-row branches have their own outer gutter. Attachments have separate
    ports, so no line follows another into an unrelated process node.
    """
    n = len(stages)
    cols = min(n, 6)
    rows = ceil(n / cols)
    if rows > 1:
        cols = ceil(n / rows)
    labels = {v: list(_wrap(v, 12)) for v in stages}
    rank = {v: i for i, v in enumerate(stages)}
    row = {v: i // cols for v, i in rank.items()}
    col = {
        v: (i % cols if not row[v] % 2 else cols - 1 - i % cols)
        for v, i in rank.items()
    }
    lanes = Counter()
    degree = Counter()
    cross = Counter()
    buses = {}
    for item in items:
        a, b, k = item["from"], item["to"], item["kind"]
        if k == "main" and rank[a] + 1 == rank[b]:
            continue
        side = -1 if k == "main" else 1
        ports = []
        for v in (a, b):
            degree[v, side] += 1
            ports.append(degree[v, side])
        levels = {}
        for r in dict.fromkeys([row[a], row[b]]):
            levels[r] = lanes[r, side]
            lanes[r, side] += 1
        gutter = 0
        if row[a] != row[b]:
            right = col[a] + col[b] >= cols - 1
            cross[right] += 1
            gutter = cross[right] * (1 if right else -1)
        buses[a, b] = side, ports, levels, gutter

    box = max(152, 48 + 32 * ceil(max(degree.values(), default=0) / 2))
    height = 56 + 24 * max(map(len, labels.values()))
    grid = cols * (box + 74) - 74
    width = max(790, grid + 120 + 18 * sum(cross.values()))
    margin = (width - grid) // 2 + 9 * (cross[False] - cross[True])
    y = 136
    anchors = {}
    for r in range(rows):
        y += 18 * lanes[r, -1] + (18 if lanes[r, -1] else 0)
        for v in stages[r * cols : (r + 1) * cols]:
            anchors[v] = (margin + col[v] * (box + 74), y)
        y += height + 18 * lanes[r, 1] + (18 if lanes[r, 1] else 0) + 66
    paths = {}
    for item in items:
        a, b = item["from"], item["to"]
        x1, y1 = anchors[a]
        x2, y2 = anchors[b]
        if (a, b) not in buses:
            if y1 != y2:
                path = f"M{x1 + box // 2} {y1 + height} V{y2 - 5}"
            else:
                u, v = (x1 + box, x2 - 5) if x1 < x2 else (x1, x2 + box + 5)
                path = f"M{u} {y1 + height // 2} H{v}"
        else:
            side, ports, levels, gutter = buses[a, b]

            def port(x, j):
                return x + box // 2 + 16 * ((j + 1) // 2) * (1 if j % 2 else -1)

            x1, x2 = port(x1, ports[0]), port(x2, ports[1])
            if side > 0:
                y1 += height
                y2 += height
            top = y1 + side * (34 + 18 * levels[row[a]])
            bottom = y2 + side * (34 + 18 * levels[row[b]])
            path = f"M{x1} {y1} V{top}"
            if gutter:
                xg = margin + (grid + 18 if gutter > 0 else -18) + 18 * gutter
                path += f" H{xg} V{bottom}"
            path += f" H{x2} V{y2 + side * 5}"
        paths[item["key"]] = path
    return width, y - 16, box, height, labels, anchors, paths


def _text(x, y, value, size=15, color="#ecf5f9", bold=False, align="start"):
    weight = "600" if bold else "400"
    return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{align}" font-weight="{weight}" fill="{color}">{escape(value)}</text>'


def _legend(items, captions, width, top, material):
    """Never round the bound amount. Return links also remain legible without motion."""
    shown = [
        r for r in items if r["kind"] == "recycle" or (r["from"], r["to"]) in captions
    ]
    content = [
        f'<g id="legend"><path stroke="#2c4051" d="M40 {top} H{width - 40}"/>',
        _text(42, top + 34, "线路索引", 16, bold=True),
        _text(135, top + 34, "返料与已标注的主线", 14, "#a9becf"),
    ]
    y = top + 69
    if material is not None:
        # A standalone SVG must not look identical across different runs of the
        # same equipment. Render only approved fields of the recomputed sheet.
        columns = (width - 120) // 11
        for text in (
            f"内审 · 核算边界 {material['boundary']} · 来源 {material['basis'][:16]}",
            f"工况 {material['condition']}",
            f"{material['start']} 至 {material['end']}",
        ):
            for line in _wrap(text, columns):
                content.append(_text(42, y, line, 15, "#a9becf"))
                y += 23
        y += 8
    for r in shown:
        color = COLORS[r["kind"]]
        content.append(
            f'<g data-edge="{r["key"]}"><circle cx="49" cy="{y - 5}" r="4" fill="{color}"/>'
        )
        for line in _wrap(r["screen"], (width - 120) // 11):
            content.append(_text(66, y, line, 16, color))
            y += 24
        content.append("</g>")
        y += 7
    content.append("</g>")
    return y + 14, "".join(content)


def render(data, captions=None, *, animated=True, theme="graphite", material=None):
    """Self-contained, script-free SVG. Only the animated variant has moving strokes."""
    need(theme in ("graphite", "midnight"), "请选择石墨或午夜配色")
    background = "#1a2127" if theme == "graphite" else "#08132a"
    need(type(animated) is bool, "请选择静态图或动效图")
    items = cues(data, captions)
    stages = data["stages"]
    w, legend_top, bw, bh, labels, anchors, paths = _layout(stages, items)
    h, legend = _legend(items, captions or {}, w, legend_top, material)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="system-ui, sans-serif" role="img" aria-labelledby="title desc">',
        '<title id="title">工艺回路 · 主线与返料</title>',
        '<desc id="desc">'
        + escape(" ".join(item["spoken"] for item in items))
        + "</desc>",
        "<defs>",
    ]
    for k, color in COLORS.items():
        svg.append(
            f'<marker id="tip-{k}" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="14" refX="12" refY="7" orient="auto"><polygon points="0,0 12,7 0,14 3,7" fill="{color}"/></marker>'
        )
    if animated:
        svg.append(
            "<style>@keyframes ft-pulse{to{stroke-dashoffset:-36}}#motion use{animation:ft-pulse 1s linear infinite}@media(prefers-reduced-motion:reduce){#motion{display:none}#motion use{animation:none}}</style>"
        )
    svg.extend(
        [
            "</defs>",
            f'<rect width="{w}" height="{h}" fill="{background}"/>',
            '<g id="heading">',
            _text(42, 51, "工艺回路", 25, bold=True),
            _text(
                42,
                81,
                f"{len(stages)} 道工序   /   方向示意 · 速度不代表流量",
                15,
                "#a9becf",
            ),
        ]
    )
    for k, x in [("main", w - 342), ("recycle", w - 183)]:
        svg.append(
            f'<path stroke="{COLORS[k]}" stroke-width="3" d="M{x} 59 h36" marker-end="url(#tip-{k})"/>'
        )
        svg.append(
            _text(x + 51, 65, f"{KINDS[k]}  {len(data[k])}", 16, COLORS[k], True)
        )
    svg.append(f'<path d="M40 106 H{w - 40}" stroke="#2c4051"/></g>')
    for k in KINDS:
        svg.append(
            f'<g id="{k}" fill="none" stroke="{COLORS[k]}" stroke-width="3" stroke-linejoin="round" marker-end="url(#tip-{k})">'
        )
        for item in items:
            if item["kind"] != k:
                continue
            key = item["key"]
            svg.append(
                f'<path id="{key}" data-from="{item["from"]}" data-to="{item["to"]}" data-kind="{k}" d="{paths[key]}"><title>{escape(item["screen"])}</title></path>'
            )
        svg.append("</g>")
    if animated:
        svg.append(
            '<g id="motion" aria-hidden="true" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-dasharray="7 29">'
        )
        svg.extend(f'<use xlink:href="#{key}"/>' for key in paths)
        svg.append("</g>")
    svg.append('<g id="nodes">')
    for i, v in enumerate(stages):
        x, y = anchors[v]
        role = "入口" if i == 0 else "出口" if i == len(stages) - 1 else "工序"
        color = COLORS["main"] if role != "工序" else "#a9becf"
        svg.append(
            f'<g id="stage-{i + 1}" data-stage="{v}" transform="translate({x} {y})"><rect width="{bw}" height="{bh}" rx="10" fill="#152a3b" stroke="{color if role != "工序" else "#38556b"}"/>'
        )
        svg.append(_text(16, 26, role, 13, color))
        svg.append(_text(bw - 16, 26, f"{i + 1:02}", 13, color, True, "end"))
        for j, line in enumerate(labels[v]):
            svg.append(_text(bw // 2, 58 + j * 24, line, 18, bold=True, align="middle"))
        svg.append("</g>")
    return "".join([*svg, "</g>", legend, "</svg>"])
