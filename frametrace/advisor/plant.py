"""Industrial advisor actions. Units are explicit; all inputs and outputs are data only."""

import hashlib
import itertools
import json
import math
import re
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from functools import wraps

ACTIONS = {}
_UNITS = {"m": 1000, "cm": 10, "mm": 1, "um": 0.001, "μm": 0.001, "in": 25.4}


def _need(ok, note):
    if not ok:
        raise ValueError(note)


def _num(v, lo=-1e9, hi=1e9):
    _need(
        type(v) in (int, float) and lo <= v <= hi and math.isfinite(v), "数值超出范围"
    )
    return v


def _positive(v):
    return _num(v, 1e-9)


def _int(v, lo=0, hi=1_000_000):
    _need(type(v) is int and lo <= v <= hi, "整数超出范围")
    return v


def _items(v, maxlen=300, minimum=1):
    _need(type(v) is list and minimum <= len(v) <= maxlen, "记录条数不符")
    return v


def _id(s):
    _need(type(s) is str and re.fullmatch(r"[\w][\w-]{0,63}", s), "请使用脱敏代号")
    return s


def _digest(s):
    _need(
        type(s) is str and re.fullmatch("[0-9a-f]{64}", s), "摘要应为 64 位小写十六进制"
    )
    return s


def _vector(v, n=3):
    return tuple(_num(p) for p in _items(v, n, n))


def _table(rows, key="id", limit=300):
    index = {}
    for item in _items(rows, limit):
        k = _id(item[key])
        _need(k not in index, "记录代号重复")
        index[k] = item
    return index


def _diff(a, b):
    return [x - y for x, y in zip(a, b)]


def _dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [
        a[(k + 1) % 3] * b[(k + 2) % 3] - a[(k + 2) % 3] * b[(k + 1) % 3]
        for k in range(3)
    ]


def _out(ok=True, **values):
    return {"ok": bool(ok), "manufacturing_approved": False, **values}


def _action(title, hint, tags, upstream, example):
    def add(fn):
        @wraps(fn)
        def run(d):
            _need(
                isinstance(d, dict) and set(d) == set(example),
                "请按示例提供完整参数，不能增加未声明参数",
            )
            try:
                return fn(d)
            except (KeyError, TypeError, IndexError, ArithmeticError) as exc:
                raise ValueError("子记录格式、字段或计算条件不符") from exc

        ACTIONS[fn.__name__] = {
            "title": title,
            "hint": hint,
            "tags": tags.split(),
            "upstream": upstream.split(),
            "requires": list(example),
            "example": example,
            "run": run,
        }
        return run

    return add


@_action(
    "设备主张与证据分级",
    "按同一设备、修订和依据校核实装、内部结构与工况，不把同型图当成现场证据。",
    "矿山设备 实装证据 设备认定 内部结构 采购核查 同型参考",
    "n021 n023",
    {
        "equipment": "P01",
        "revision": "R2",
        "sources": [
            {"id": "photo", "kind": "site", "equipment": "P01", "revision": "R2"},
            {"id": "ref", "kind": "analogue", "equipment": "P01", "revision": "R2"},
        ],
        "claims": [
            {"id": "casing", "claim": "exterior", "refs": ["photo"]},
            {"id": "rotor", "claim": "principle", "refs": ["ref"]},
        ],
    },
)
def plant_evidence(d):
    target = (_id(d["equipment"]), _id(d["revision"]))
    policy = {
        "exterior": {"site", "asbuilt"},
        "installed": {"acceptance", "nameplate"},
        "internal": {"asbuilt", "inspection"},
        "parameter": {"measurement", "nameplate"},
        "principle": {"analogue", "asbuilt", "inspection"},
    }
    pool = _table(d["sources"])
    for r in pool.values():
        _id(r["equipment"])
        _id(r["revision"])
        _need(r["kind"] in set.union(*policy.values()), "未知证据等级")
    checked = []
    for key, c in _table(d["claims"]).items():
        allowed = policy[c["claim"]]
        refs = [_id(k) for k in _items(c["refs"], 50)]
        valid = [
            k
            for k in refs
            if k in pool
            and (pool[k]["equipment"], pool[k]["revision"]) == target
            and pool[k]["kind"] in allowed
        ]
        checked.append(
            {
                "id": key,
                "accepted": valid,
                "rejected": sorted(set(refs) - set(valid)),
                "illustrative": c["claim"] == "principle",
            }
        )
    return _out(
        all(r["accepted"] and not r["rejected"] for r in checked), claims=checked
    )


@_action(
    "现场参考图同号消歧",
    "按编号与内容摘要去重，不以第一张同名照片替代异图。",
    "现场照片 照片编号 同名照片 对照图 参考图",
    "x210 n021",
    {
        "wanted": ["cam_03", "CAM_07"],
        "photos": [
            {"id": "CAM_03", "sha256": "a" * 64},
            {"id": "cam_03", "sha256": "a" * 64},
            {"id": "cam_07", "sha256": "b" * 64},
        ],
    },
)
def plant_photos(d):
    index = defaultdict(set)
    records = _items(d["photos"], 5000)
    for r in records:
        index[_id(r["id"]).casefold()].add(_digest(r["sha256"]))
    ids = [_id(v).casefold() for v in _items(d["wanted"], 500)]
    _need(len(set(ids)) == len(ids), "请求编号重复")
    assigned = {k: next(iter(index[k])) for k in ids if len(index[k]) == 1}
    return _out(
        len(assigned) == len(ids),
        matched=assigned,
        missing=[k for k in ids if not index[k]],
        conflicts=[k for k in ids if len(index[k]) > 1],
        deduplicated=len(records) - sum(map(len, index.values())),
    )


@_action(
    "现场模型比例复核",
    "用多个已知基准计算每轴尺度偏差，分离统一单位错误和非均匀缩放。",
    "现场模型 比例校核 单位错配 非均匀缩放 毫米",
    "x209 n030",
    {
        "model_unit": "m",
        "tolerance_mm": 0.1,
        "baselines": [
            {"axis": "X", "model": 1.2, "drawing": 1200, "unit": "mm"},
            {"axis": "Y", "model": 0.8, "drawing": 80, "unit": "cm"},
            {"axis": "Z", "model": 2, "drawing": 2, "unit": "m"},
        ],
    },
)
def plant_scale(d):
    tol = Decimal(str(_num(d["tolerance_mm"], 0)))
    scales = defaultdict(list)
    errors = []
    for row in _items(d["baselines"]):
        model = Decimal(str(_positive(row["model"]))) * Decimal(
            str(_UNITS[d["model_unit"]])
        )
        nominal = Decimal(str(_positive(row["drawing"]))) * Decimal(
            str(_UNITS[row["unit"]])
        )
        axis = row["axis"]
        _need(axis in ("X", "Y", "Z"), "需 XYZ 坐标轴")
        scales[axis].append(float(nominal / model))
        errors.append(model - nominal)
    absent = sorted(set("XYZ") - set(scales))
    factors = [x for group in scales.values() for x in group]
    return _out(
        not absent and max(map(abs, errors)) <= tol,
        errors_mm=[float(e) for e in errors],
        missing=absent,
        factors=dict(scales),
        scale_spread=max(factors) - min(factors),
    )


def _oriented(pts, faces):
    edges = defaultdict(list)
    faces_seen = set()
    adjacent = defaultdict(list)
    rings = defaultdict(lambda: defaultdict(set))
    for fi, f in enumerate(faces):
        a, b, c = f
        key = tuple(sorted(f))
        _need(len(set(f)) == 3 and key not in faces_seen, "重面或退化索引")
        faces_seen.add(key)
        _need(
            math.hypot(*_cross(_diff(pts[b], pts[a]), _diff(pts[c], pts[a]))) > 0,
            "退化三角面",
        )
        for u, v, w in [(a, b, c), (b, c, a), (c, a, b)]:
            edges[min(u, v), max(u, v)].append((fi, u < v))
            rings[u][v].add(w)
            rings[u][w].add(v)
    _need(len(rings) == len(pts), "存在孤立顶点")
    for ring in rings.values():
        todo = [next(iter(ring))]
        visited = set()
        while todo:
            v = todo.pop()
            if v not in visited:
                visited.add(v)
                todo.extend(ring[v] - visited)
        _need(len(visited) == len(ring), "顶点邻域存在多个独立扇区")
    conflicts = 0
    for pair in edges.values():
        _need(len(pair) == 2, "开边或非流形边，拒绝自动补面")
        (a, l), (b, r) = pair
        adjacent[a].append((b, l == r))
        adjacent[b].append((a, l == r))
        conflicts += int(l == r)
    flips = {0: False}
    stack = [0]
    while stack:
        i = stack.pop()
        for j, parity in adjacent[i]:
            bit = parity ^ flips[i]
            if j in flips:
                _need(bit == flips[j], "面不可定向")
            else:
                flips[j] = bit
                stack.append(j)
    _need(len(flips) == len(faces), "多壳或嵌套壳需工程师辨识")
    ref = pts[0]
    relative = [_diff(p, ref) for p in pts]
    volume = (
        math.fsum(
            _dot(relative[a], _cross(relative[b], relative[c]))
            * (-1 if flips[i] else 1)
            for i, (a, b, c) in enumerate(faces)
        )
        / 6
    )
    extent = max(map(abs, (v for p in relative for v in p)))
    _need(abs(volume) > extent**3 * 1e-14, "体积过小或退化")
    changed = [i for i, f in flips.items() if f != (volume < 0)]
    result = [list(f) for f in faces]
    for i in changed:
        a, b, c = result[i]
        result[i] = [a, c, b]
    return result, sorted(changed), abs(volume), conflicts


@_action(
    "闭合单壳网格无损纠向",
    "对毫米坐标三角网格只改绕序。退化、开边、多壳或非流形结构必须退回，未判断自相交。",
    "三角网格 面绕序 法线反转 滤扇 网格修复 闭合体",
    "x204 x213",
    {
        "points_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
        "triangles": [[0, 1, 2], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
    },
)
def plant_winding(d):
    pts = [_vector(p) for p in _items(d["points_mm"], 10000, 4)]
    faces = [
        [_int(v, 0, len(pts) - 1) for v in _items(f, 3, 3)]
        for f in _items(d["triangles"], 20000, 4)
    ]
    fixed, changed, vol, bad = _oriented(pts, faces)

    def digest(items):
        return hashlib.sha256(
            json.dumps(
                [pts, [sorted(x) for x in items]], separators=(",", ":")
            ).encode()
        ).hexdigest()

    invariant = digest(faces)
    _need(invariant == digest(fixed), "坐标或无向面发生变化")
    return _out(
        triangles=fixed,
        reversed=changed,
        conflicting_edges_before=bad,
        invariant_sha256=invariant,
        algebraic_mm3=vol,
        self_intersection_checked=False,
    )


@_action(
    "导出件基准与镜像鉴别",
    "四个同名非共面点复算六条基线、体积方向和整体偏移，区分镜像与刚体错位。",
    "STEP基准 GLB坐标 镜像方向 交接校验 基准点",
    "x209 x206",
    {
        "reference_mm": [[0, 0, 0], [12, 0, 0], [0, 15, 0], [0, 0, 20]],
        "export_mm": [[0, 0, 0], [12, 0, 0], [0, 15, 0], [0, 0, 20]],
        "tolerance_mm": 0.02,
    },
)
def plant_datum(d):
    src, dst = (
        [_vector(p) for p in _items(d[k], 4, 4)] for k in ["reference_mm", "export_mm"]
    )
    tol = _num(d["tolerance_mm"], 0)

    def sense(pts):
        u, v, w = [_diff(x, pts[0]) for x in pts[1:]]
        determinant = _dot(u, _cross(v, w))
        _need(
            abs(determinant) > max(math.dist(x, pts[0]) for x in pts) ** 3 * 1e-10,
            "四点基准退化",
        )
        return determinant > 0

    mirrored = sense(src) != sense(dst)
    span = max(
        abs(math.dist(src[i], src[j]) - math.dist(dst[i], dst[j]))
        for i in range(4)
        for j in range(i)
    )
    shift = [math.dist(a, b) for a, b in zip(src, dst)]
    return _out(
        not mirrored and max(shift) <= tol and span <= tol,
        mirrored=mirrored,
        max_span_error_mm=span,
        offset_mm=shift,
    )


@_action(
    "离线工程依赖闭包",
    "从入口遍历外链与贴图，已打包资源随库核对，弱引用只列为来源提示。",
    "Blender归档 外链丢失 贴图缺失 弱引用 独立重开",
    "n020 n048",
    {
        "root": "main",
        "assets": [
            {
                "id": "main",
                "links": ["material"],
                "weak": ["old"],
                "embedded": ["normal"],
            },
            {"id": "material", "links": [], "weak": [], "embedded": []},
        ],
        "verified": ["main", "material"],
    },
)
def plant_archive(d):
    files = _table(d["assets"], limit=2000)
    seen = set()
    packed = []
    advisory = set()
    verified = {_id(z) for z in _items(d["verified"], 2000, 0)}
    stack = [_id(d["root"])]
    missing = set()
    while stack:
        k = stack.pop()
        if k in seen:
            continue
        seen.add(k)
        if k not in verified or k not in files:
            missing.add(k)
        if k not in files:
            continue
        rec = files[k]
        embedded = {_id(i) for i in _items(rec["embedded"], 100, 0)}
        packed.extend([k, v] for v in sorted(embedded))
        advisory.update(_id(i) for i in _items(rec["weak"], 100, 0))
        # A hard reference is never downgraded solely by a matching weak name.
        stack.extend(_id(i) for i in _items(rec["links"], 100, 0))
    return _out(
        not missing,
        missing=sorted(missing),
        packed=packed,
        weak_only=sorted(advisory - seen),
        unreachable=sorted(set(files) - seen),
    )


@_action(
    "矿浆固液双收支",
    "按质量流量和固体质量分数独立核对固、液两相，防止总量平衡掩盖组分错误。",
    "矿浆质量平衡 旋流器收支 固体浓度 分级闭路",
    "n026 n023",
    {
        "streams": [
            {"id": "feed", "direction": "in", "kg_s": 100, "solids_pct": 40},
            {"id": "under", "direction": "out", "kg_s": 40, "solids_pct": 70},
            {"id": "over", "direction": "out", "kg_s": 60, "solids_pct": 20},
        ],
        "tolerance_kg_s": 0.01,
    },
)
def plant_slurry(d):
    rows = _table(d["streams"])
    signs = {"in": 1, "out": -1}
    _need(
        {r["direction"] for r in rows.values()} == set(signs),
        "至少应有一个入口和一个出口",
    )
    residual = [Decimal(0), Decimal(0)]
    for r in rows.values():
        mass = Decimal(str(_positive(r["kg_s"]))) * signs[r["direction"]]
        solids = Decimal(str(_num(r["solids_pct"], 0, 100))) / 100
        residual[0] += mass * solids
        residual[1] += mass * (1 - solids)
    limit = Decimal(str(_num(d["tolerance_kg_s"], 0)))
    return _out(
        max(map(abs, residual)) <= limit,
        solid_residual_kg_s=float(residual[0]),
        liquid_residual_kg_s=float(residual[1]),
        assumption="稳态，系统无积累",
    )


@_action(
    "工艺主线与返料闭路",
    "从给定流程表核验有向主线可达性及每条返料边能否回到原设备。",
    "磨矿分级 返料闭路 工艺顺序 底流返磨 溢流",
    "n026 n037",
    {
        "stages": ["mill", "separator", "mix", "float"],
        "main": [["mill", "separator"], ["separator", "mix"], ["mix", "float"]],
        "recycle": [["separator", "mill"]],
    },
)
def plant_circuit(d):
    stages = [_id(v) for v in _items(d["stages"], 100, 2)]
    rank = {v: i for i, v in enumerate(stages)}
    _need(len(rank) == len(stages), "主线阶段重复")
    adj = {k: set() for k in rank}
    wrong = []

    def edge(pair):
        a, b = _items(pair, 2, 2)
        _need(_id(a) in rank and _id(b) in rank and a != b, "设备不存在或自身回流")
        return a, b

    for pair in _items(d["main"], 500):
        a, b = edge(pair)
        if rank[a] >= rank[b]:
            wrong.append([a, b])
        else:
            adj[a].add(b)
    downstream = {}
    for a in reversed(stages):
        downstream[a] = set(adj[a])
        for b in adj[a]:
            downstream[a].update(downstream[b])
    disconnected = [
        k
        for k in stages
        if (k != stages[0] and k not in downstream[stages[0]])
        or (k != stages[-1] and stages[-1] not in downstream[k])
    ]
    loops = []
    broken = []
    for p in _items(d["recycle"], 100, 0):
        a, b = edge(p)
        (loops if a in downstream[b] else broken).append([a, b])
    return _out(
        bool(loops) and not (wrong or disconnected or broken),
        missing_recycle=not d["recycle"],
        wrong_direction=wrong,
        disconnected=disconnected,
        valid_loops=loops,
        broken_loops=broken,
    )


@_action(
    "设备剖面交环提取",
    "用法向与平面标量切开单壳三角网格，按共享边串起闭环。切过顶点时提示调整切面。",
    "设备剖切 剖面交线 半剖 旋流器剖面 截面",
    "n034 x204",
    dict(**ACTIONS["plant_winding"]["example"], normal=[0, 0, 1], offset_mm=4),
)
def plant_section(d):
    mesh = {k: d[k] for k in ("points_mm", "triangles")}
    faces = plant_winding(mesh)["triangles"]
    points = mesh["points_mm"]
    n = _vector(d["normal"])
    norm = _positive(math.hypot(*n))
    offset = _num(d["offset_mm"])
    dist = [_dot(n, p) / norm - offset for p in points]
    _need(min(map(abs, dist)) > 1e-8, "切面经过顶点，请偏移切面后重试")
    positions = {}
    neighbors = defaultdict(list)
    for face in faces:
        crossings = []
        for i, j in zip(face, face[1:] + face[:1]):
            if (dist[i] > 0) == (dist[j] > 0):
                continue
            edge = tuple(sorted((i, j)))
            if edge not in positions:
                t = dist[i] / (dist[i] - dist[j])
                positions[edge] = [
                    a + (b - a) * t for a, b in zip(points[i], points[j])
                ]
            crossings.append(edge)
        if crossings:
            a, b = crossings
            neighbors[a].append(b)
            neighbors[b].append(a)
    _need(all(len(v) == 2 for v in neighbors.values()), "剖切线不闭合")
    remaining = set(positions)
    loops = []
    for start in sorted(positions):
        if start not in remaining:
            continue
        k = start
        previous = None
        path = []
        while k in remaining:
            remaining.remove(k)
            path.append(positions[k])
            a, b = neighbors[k]
            previous, k = k, b if a == previous else a
        _need(k == start and len(path) >= 3, "剖面拓扑不确定")
        path.append(path[0])
        loops.append(
            {
                "points_mm": path,
                "perimeter_mm": math.fsum(
                    math.dist(a, b) for a, b in itertools.pairwise(path)
                ),
            }
        )
    return _out(bool(loops), loops=loops)


@_action(
    "单粒示踪弧长重排",
    "沿已确认的分支折线按路程匀速定帧，校验同一粒子起止口与路径，保留弯折到达时刻。",
    "单粒示踪 旋流器 流线 矿浆路径 粒子动画",
    "n026 n038",
    {
        "particle": "G1",
        "ports": ["feed", "under"],
        "path": [
            {"id": "feed", "p": [0, 0, 0]},
            {"id": "turn", "p": [3, 0, 0]},
            {"id": "under", "p": [3, 4, 0]},
        ],
        "first": 12,
        "last": 19,
    },
)
def plant_trace(d):
    particle = _id(d["particle"])
    a, b = [_id(x) for x in _items(d["ports"], 2, 2)]
    path = _table(d["path"])
    keys = list(path)
    _need(a != b and keys[0] == a and keys[-1] == b, "给定端口与路线不符")
    first = _int(d["first"])
    last = _int(d["last"], first + 1, first + 3000)
    pts = [_vector(row["p"]) for row in path.values()]
    lengths = [0.0]
    for x, y in itertools.pairwise(pts):
        length = math.dist(x, y)
        _need(
            length > 0 and lengths[-1] + length > lengths[-1],
            "路线包含重合点或精度不足",
        )
        lengths.append(lengths[-1] + length)
    frames = []
    i = 0
    for frame in range(first, last + 1):
        s = (frame - first) / (last - first) * lengths[-1]
        while lengths[i + 1] < s:
            i += 1
        t = (s - lengths[i]) / (lengths[i + 1] - lengths[i])
        p = [x + (y - x) * t for x, y in zip(pts[i], pts[i + 1])]
        frames.append([frame, *(pts[-1] if frame == last else p)])
    return _out(
        particle=particle,
        frames_xyz=frames,
        port_frames={
            k: first + (last - first) * s / lengths[-1] for k, s in zip(keys, lengths)
        },
        simulation=False,
    )


@_action(
    "筛上筛下标注复算",
    "按指定理想筛孔判定教学颗粒去向。临界尺寸交给审稿人，分路汇总质量。",
    "筛分语义 筛上物 筛下物 振动筛 破碎筛分",
    "n026 n023",
    {
        "aperture_mm": 8,
        "guard_mm": 0.2,
        "grains": [
            {"id": "A", "size_mm": 10, "mass_g": 5, "branch": "over"},
            {"id": "B", "size_mm": 3, "mass_g": 2, "branch": "under"},
        ],
    },
)
def plant_screen(d):
    aperture = Decimal(str(_positive(d["aperture_mm"])))
    guard = Decimal(str(_num(d["guard_mm"], 0)))
    _need(guard < aperture, "临界带超过筛孔")
    mass = {"over": 0.0, "under": 0.0, "review": 0.0}
    wrong = []
    review = []
    for k, r in _table(d["grains"]).items():
        size = Decimal(str(_positive(r["size_mm"])))
        expected = (
            "over"
            if size > aperture + guard
            else "under"
            if size < aperture - guard
            else "review"
        )
        mass[expected] += _positive(r["mass_g"])
        _need(r["branch"] in ("over", "under"), "未知分支")
        if expected == "review":
            review.append(k)
        elif r["branch"] != expected:
            wrong.append({"grain": k, "expected": expected})
    return _out(
        not (wrong or review),
        mass_g=mass,
        mislabeled=wrong,
        review=review,
        assumption="理想筛分教学，未模拟实际通过概率",
    )


@_action(
    "传动链转速与方向",
    "沿无滑差教学传动链传播有向转速，核对齿数比、转向和每帧角增量。",
    "球磨机传动 齿轮转向 齿数比 联轴器 机械动画",
    "n038 x211",
    {
        "motor": "M",
        "rpm": 600,
        "fps": 30,
        "tolerance_rpm": 0.01,
        "links": [
            {
                "parent": "M",
                "id": "A",
                "type": "shaft",
                "driving": 1,
                "driven": 1,
                "observed_rpm": 600,
            },
            {
                "parent": "A",
                "id": "B",
                "type": "external",
                "driving": 20,
                "driven": 100,
                "observed_rpm": -120,
            },
        ],
    },
)
def plant_drive(d):
    motor = _id(d["motor"])
    fps = _positive(d["fps"])
    tol = _num(d["tolerance_rpm"], 0)
    speed = {motor: Fraction(str(_num(d["rpm"])))}
    remaining = _table(d["links"], limit=50)
    _need(motor not in remaining and speed[motor] != 0, "驱动源重复或静止")
    wrong = []
    while remaining:
        waiting = {}
        for k, r in remaining.items():
            parent = _id(r["parent"])
            if parent not in speed:
                waiting[k] = r
                continue
            source, target = (_int(r[t], 1, 100000) for t in ("driving", "driven"))
            mode = r["type"]
            sign = {"shaft": 1, "external": -1, "internal": 1, "belt": 1}[mode]
            _need(mode != "shaft" or source == target, "同轴传动须为一比一")
            speed[k] = speed[parent] * Fraction(source * sign, target)
            _need(1e-9 <= abs(speed[k]) <= 1e9, "转速超出可表述范围")
            if abs(speed[k] - Fraction(str(_num(r["observed_rpm"])))) > Fraction(
                str(tol)
            ):
                wrong.append(k)
        _need(len(waiting) < len(remaining), "驱动链存在环或缺少上级")
        remaining = waiting
    return _out(
        not wrong,
        mismatched=wrong,
        rpm={k: float(v) for k, v in speed.items()},
        degrees_per_frame={k: float(v) * 6 / fps for k, v in speed.items()},
    )


@_action(
    "圆盘同扇卸饼审片",
    "跟踪同一滤扇，逐段检查教学镜头中的真空、反吹与固定刮刀时序，排除扇区跳变。",
    "圆盘过滤 滤扇跟踪 反吹卸饼 真空脱水 固定刮刀",
    "n026 n038",
    {
        "sector": "F3",
        "phases": [
            {
                "start": 0,
                "end": 24,
                "sector": "F3",
                "phase": "cake",
                "vacuum": True,
                "blow": False,
                "scrape": False,
            },
            {
                "start": 24,
                "end": 36,
                "sector": "F3",
                "phase": "dry",
                "vacuum": True,
                "blow": False,
                "scrape": False,
            },
            {
                "start": 36,
                "end": 38,
                "sector": "F3",
                "phase": "isolate",
                "vacuum": False,
                "blow": False,
                "scrape": False,
            },
            {
                "start": 38,
                "end": 42,
                "sector": "F3",
                "phase": "release",
                "vacuum": False,
                "blow": True,
                "scrape": False,
            },
            {
                "start": 42,
                "end": 48,
                "sector": "F3",
                "phase": "scrape",
                "vacuum": False,
                "blow": False,
                "scrape": True,
            },
            {
                "start": 48,
                "end": 60,
                "sector": "F3",
                "phase": "empty",
                "vacuum": False,
                "blow": False,
                "scrape": False,
            },
        ],
    },
)
def plant_disc(d):
    states = [
        ("cake", True, False, False),
        ("dry", True, False, False),
        ("isolate", False, False, False),
        ("release", False, True, False),
        ("scrape", False, False, True),
        ("empty", False, False, False),
    ]
    sector = _id(d["sector"])
    issues = []
    prev = None
    cue = {}
    for r, expected in zip(_items(d["phases"], 6, 6), states):
        start = _int(r["start"])
        end = _int(r["end"], start + 1)
        flags = tuple(r[k] for k in ("vacuum", "blow", "scrape"))
        _need(all(type(f) is bool for f in flags), "开关须为布尔值")
        checks = {
            "sector": _id(r["sector"]) == sector,
            "timing": prev is None or start == prev,
            "state": (r["phase"], *flags) == expected,
        }
        for k, valid in checks.items():
            if not valid:
                issues.append({"frame": start, "issue": k})
        cue[expected[0]] = start
        prev = end
    return _out(not issues, issues=issues, expected_cues=cue, illustrative=True)


@_action(
    "胶带接力到仓",
    "沿每段胶带和交接停留分别累计时间，复核起讫节点、逐段交接和末帧到仓时刻。",
    "胶带输送 皮带交接 输送机 精矿仓 到达时间",
    "n026 n038",
    {
        "origin": "chute",
        "destination": "bin",
        "start_frame": 10,
        "fps": 24,
        "legs": [
            {
                "id": "belt1",
                "source": "chute",
                "target": "hopper",
                "length_m": 5,
                "speed_m_s": 2,
                "dwell_s": 0.25,
                "arrive_frame": 70,
            },
            {
                "id": "belt2",
                "source": "hopper",
                "target": "bin",
                "length_m": 3,
                "speed_m_s": 1,
                "dwell_s": 0,
                "arrive_frame": 148,
            },
        ],
    },
)
def plant_belt(d):
    fps = Fraction(str(_positive(d["fps"])))
    instant = Fraction(_int(d["start_frame"]))
    node = _id(d["origin"])
    schedule = []
    bad = []
    for k, r in _table(d["legs"]).items():
        _need(
            node == _id(r["source"]) and node != _id(r["target"]),
            "输送链断开或原地回送",
        )
        node = r["target"]
        duration = Fraction(str(_positive(r["length_m"]))) / Fraction(
            str(_positive(r["speed_m_s"]))
        )
        instant += fps * duration
        arrival = math.ceil(instant)
        schedule.append({"id": k, "arrival_frame": arrival})
        if arrival != _int(r["arrive_frame"]):
            bad.append(k)
        instant += fps * Fraction(str(_num(r["dwell_s"], 0)))
    _need(node == _id(d["destination"]), "未接到目标仓")
    return _out(not bad, schedule=schedule, mistimed=bad)


@_action(
    "旋转重复纹样采样",
    "根据转速、重复构件数和抽帧步长计算表观反转、静止或临界混叠风险。",
    "旋转采样 车轮效应 叶片倒转 频闪 视觉混叠",
    "n038 x208",
    {"rpm": 30, "repeats": 8, "fps": 24, "stride": 2},
)
def plant_sampling(d):
    rpm = Fraction(str(_num(d["rpm"])))
    repeats = _int(d["repeats"], 1, 10000)
    _need(rpm != 0, "旋转对象需要非零转速")
    stride = _int(d["stride"], 1, 10000)
    fps = Fraction(str(_positive(d["fps"])))
    threshold = abs(rpm) * repeats * stride / 30
    step = rpm * repeats * stride / (60 * fps)
    wrapped = step - math.floor(step + Fraction(1, 2))
    ambiguous = abs(wrapped) == Fraction(1, 2)
    return _out(
        fps > threshold,
        min_integer_fps=math.floor(threshold) + 1,
        cycles_per_sample=float(step),
        apparent_rpm=None
        if ambiguous
        else float(wrapped * 60 * fps / (repeats * stride)),
        ambiguous=ambiguous,
        stroboscopic=wrapped == 0,
    )


@_action(
    "运动包络连续净距",
    "两球形包络同步分段平移，解析求每段最近时刻，发现两帧之间漏检的穿插。",
    "动态净距 连续碰撞 包络球 装配干涉 帧间穿插",
    "n039 x207",
    {
        "radius_a_mm": 2,
        "radius_b_mm": 1,
        "required_mm": 0.5,
        "keys": [
            {"frame": 0, "a": [-10, 4, 0], "b": [0, 0, 0]},
            {"frame": 12, "a": [10, 4, 0], "b": [0, 0, 0]},
        ],
    },
)
def plant_clearance(d):
    radius = _positive(d["radius_a_mm"]) + _positive(d["radius_b_mm"])
    required = _num(d["required_mm"], 0)
    records = []
    last = None
    for row in _items(d["keys"], 5000, 2):
        frame = _int(row["frame"])
        current = _diff(_vector(row["a"]), _vector(row["b"]))
        if last is not None:
            start, relative = last
            _need(frame > start, "关键帧须严格递增")
            delta = _diff(current, relative)
            sq = _dot(delta, delta)
            t = max(0, min(1, -_dot(relative, delta) / sq)) if sq else 0
            gap = math.hypot(*(x + t * v for x, v in zip(relative, delta))) - radius
            records.append((gap, start + t * (frame - start)))
        last = frame, current
    gap, frame = min(records)
    return _out(
        gap >= required,
        min_gap_mm=gap,
        closest_frame=frame,
        violating_segments=[i for i, (g, _) in enumerate(records) if g < required],
        model="分段直线球包络，未验证实体曲面",
    )


@_action(
    "双机位同件同相",
    "对照外观与剖切视图，按事件号比对局部构件编号、时间码与周期角误差。",
    "双视图 剖切同步 同件同相 机械对照 双机位",
    "n038 x209",
    {
        "exterior": [{"id": "release", "part": "F3", "frame": 42, "deg": 359}],
        "cutaway": [{"id": "release", "part": "F3", "frame": 43, "deg": 1}],
        "tolerance_frames": 1,
        "tolerance_deg": 2,
    },
)
def plant_views(d):
    a = _table(d["exterior"])
    b = _table(d["cutaway"])
    frames = _int(d["tolerance_frames"])
    degrees = _num(d["tolerance_deg"], 0, 180)
    missing = sorted(set(a) - set(b))
    extra = sorted(set(b) - set(a))
    for row in [*a.values(), *b.values()]:
        _id(row["part"])
        _int(row["frame"])
        _num(row["deg"])
    rows = []
    for k, x in a.items():
        if k not in b:
            continue
        y = b[k]
        dt = y["frame"] - x["frame"]
        phase = abs(math.remainder(y["deg"] - x["deg"], 360))
        valid = abs(dt) <= frames and phase <= degrees and x["part"] == y["part"]
        rows.append({"id": k, "dt": dt, "phase_error_deg": phase, "matched": valid})
    return _out(
        not (missing or extra) and all(r["matched"] for r in rows),
        comparison=rows,
        missing=missing,
        extra=extra,
    )


@_action(
    "讲解窗口可见性",
    "把讲解必见物与逐镜可见区间相交、合并，列出被遮挡或缺画面的确切帧段。",
    "逐镜覆盖 镜头覆盖 遮挡检测 讲解时窗 可见区间",
    "n045 n043",
    {
        "cues": [{"id": "transfer", "subject": "blade", "start": 10, "end": 31}],
        "shots": [
            {"id": "wide", "start": 5, "end": 22, "visible": ["blade", "sector"]},
            {"id": "detail", "start": 20, "end": 36, "visible": ["blade"]},
        ],
    },
)
def plant_coverage(d):
    visible = defaultdict(list)

    def bounds(r):
        first = _int(r["start"])
        return first, _int(r["end"], first + 1)

    for r in _table(d["shots"], limit=1000).values():
        interval = bounds(r)
        for part in {_id(s) for s in _items(r["visible"], 100, 0)}:
            visible[part].append(interval)
    for spans in visible.values():
        spans.sort()
    rows = []
    for k, r in _table(d["cues"]).items():
        first, last = bounds(r)
        head = first
        gaps = []
        for start, end in visible[_id(r["subject"])]:
            if start >= last or head >= last:
                break
            if start > head:
                gaps.append([head, start])
            head = max(head, end)
        if head < last:
            gaps.append([head, last])
        covered = last - first - sum(y - x for x, y in gaps)
        rows.append({"id": k, "missing": gaps, "visible_frames": covered})
    return _out(
        all(not r["missing"] for r in rows),
        cues=rows,
        source="人工或上游可见性标记，左闭右开",
    )


@_action(
    "三维资产查重与续查",
    "先按素材摘要与用途查库，再核对历史任务。任务受理不明时禁止重提，所有输出限本地建议。",
    "Tripo资产库 模型复用 续查订单 失联补单 估价",
    "n020 n037",
    {
        "request_sha256": "d" * 64,
        "usage": "visual",
        "library": [
            {
                "id": "shell",
                "request_sha256": "d" * 64,
                "usage": "visual",
                "asset_sha256": "b" * 64,
                "verified_sha256": "b" * 64,
            }
        ],
        "orders": [],
    },
)
def plant_reuse(d):
    key = _digest(d["request_sha256"])
    usage = d["usage"]
    _need(usage in ("visual", "engineering"), "用途未声明")
    matches = []
    corrupt = []
    if _items(d["library"], 1000, 0):
        for k, r in _table(d["library"], limit=1000).items():
            if _digest(r["request_sha256"]) != key or r["usage"] != usage:
                continue
            valid = _digest(r["asset_sha256"]) == _digest(r["verified_sha256"])
            (matches if valid else corrupt).append(k)
    jobs = []
    if _items(d["orders"], 1000, 0):
        for k, r in _table(d["orders"], limit=1000).items():
            if _digest(r["request_sha256"]) != key:
                continue
            _need(
                r["state"] in ("unknown", "accepted", "ready", "rejected", "failed"),
                "未知受理状态",
            )
            if r["state"] != "rejected":
                jobs.append(k)
    if corrupt or len(matches) > 1:
        route = "review_library"
    elif matches:
        route = "inspect_candidate"
    elif jobs:
        route = "reconcile_existing"
    elif usage == "engineering":
        route = "request_drawing"
    else:
        route = "quote_only"
    return _out(
        route == "inspect_candidate",
        route=route,
        candidates=matches,
        hash_mismatch=corrupt,
        reconcile=jobs,
        submit_allowed=False,
        generated_geometry_accepted=False,
    )


@_action(
    "制造转交前置复核",
    "对照同修订图纸、独立复录与测量不确定度保护带，逐项说明是否具备送审条件，始终保留人工签认。",
    "制造复核 图纸精度 公差带 计量不确定度 独立复录 高精度零件",
    "x213 x214 x215",
    {
        "drawing_sha256": "a" * 64,
        "author": "D1",
        "reviewer": "Q1",
        "inspection_sha256": "a" * 64,
        "features": [{"id": "bore", "lower_mm": 20, "upper_mm": 20.05}],
        "readings": [
            {
                "id": "bore",
                "measured_mm": 20.025,
                "uncertainty_mm": 0.01,
                "certificate": "C01",
            }
        ],
    },
)
def plant_review(d):
    same = _digest(d["drawing_sha256"]) == _digest(d["inspection_sha256"])
    independent = _id(d["author"]).casefold() != _id(d["reviewer"]).casefold()
    specs = _table(d["features"])
    measurements = _table(d["readings"])
    missing = sorted(set(specs) - set(measurements))
    extra = sorted(set(measurements) - set(specs))
    rows = []
    for k, s in specs.items():
        low = Decimal(str(_num(s["lower_mm"])))
        high = Decimal(str(_num(s["upper_mm"])))
        _need(low < high, "公差区间无效")
        if k not in measurements:
            continue
        r = measurements[k]
        x = Decimal(str(_num(r["measured_mm"])))
        u = Decimal(str(_positive(r["uncertainty_mm"])))
        margin = min(x - u - low, high - x - u)
        result = (
            "inside"
            if margin >= 0
            else "outside"
            if x + u < low or x - u > high
            else "overlap"
        )
        rows.append(
            {
                "id": k,
                "margin_mm": float(margin),
                "assessment": result,
                "certificate": _id(r["certificate"]),
            }
        )
    ready = (
        independent
        and same
        and not (missing or extra)
        and all(r["assessment"] == "inside" for r in rows)
    )
    return _out(
        ready,
        revision_match=same,
        independent_ids=independent,
        missing=missing,
        extra=extra,
        features=rows,
        ready_for_review=ready,
        certificate_verified=False,
        requires_signoff=True,
    )
