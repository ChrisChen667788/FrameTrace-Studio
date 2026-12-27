from ..production import *

"""Continuous clearance bounds for rigid n038 joint trajectories.
Never declares a motion clear if any interval remains inconclusive."""
from itertools import combinations, product
from .x206 import loaded, reopen
from .n038 import pose
from .v204 import boolean, volume
from ..geometry_next.bodies import transform
from .. import cad

SPEC = spec(
    "实体连续净距与相交复核",
    "逐对连续区间求界。命中记录见证时刻，深度或预算不足标为未覆盖。爆炸演示不能当作机械运动。",
    num("clearance", "附加净距 mm", 0, 0, 100, step=0.001),
    num("depth", "细分深度", 11, 2, 20),
    num("budget", "全局求值次数上限", 800, 8, 8000),
    kind="cad",
)


def velocity(items, body_bounds):
    """Bound rigid point speeds over normalized time by the triangle inequality."""
    index = {x["id"]: x for x in items}
    out = {}
    for key, b in body_bounds.items():
        radius = max(math.hypot(*c) for c in product(*zip(b[:3], b[3:])))
        speed = 0
        node = index[key]
        while node:
            v = abs(node["drive"])
            if node["joint"] == "hinge":
                speed += math.radians(v) * radius
            if node["joint"] == "slider":
                speed += v
                radius += v
            radius += math.hypot(*node["offset"])
            node = index.get(node["parent"])
        out[key] = speed
    return out


def sweep(items, bodies, clearance, depth, budget):
    from .. import cad_kernel as k
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopAbs import TopAbs_SHAPE

    tolerance = {
        i: max(0.000001, ShapeAnalysis_ShapeTolerance().Tolerance(s, 1, TopAbs_SHAPE))
        for i, s in bodies.items()
    }
    speeds = velocity(items, {i: k._bounds(s) for i, s in bodies.items()})
    count = 0
    rows = []
    for first, second in combinations(bodies, 2):
        bound = speeds[first] + speeds[second]
        margin = tolerance[first] + tolerance[second]
        pending = [(0.0, 1.0, 0)]
        unknown = []
        hits = []
        samples = []
        clear = 0.0
        while pending:
            a, b, level = pending.pop()
            if count >= budget:
                unknown.append([a, b, "budget"])
                continue
            count += 1
            t = (a + b) / 2
            poses = pose(items, t)
            u, v = [transform(bodies[key], poses[key]) for key in (first, second)]
            box1, box2 = map(k._bounds, (u, v))
            dist = math.hypot(
                *(
                    max(0, box1[j] - box2[j + 3], box2[j] - box1[j + 3])
                    for j in range(3)
                )
            )
            radius = bound * (b - a) / 2
            method = "aabb"
            vol = 0
            if dist <= clearance + margin + radius:
                query = BRepExtrema_DistShapeShape(u, v)
                if not query.IsDone():
                    unknown.append([a, b, "distance"])
                    continue
                dist = query.Value()
                method = "brep"
                if dist <= margin:
                    vol = volume(boolean(u, v, "common"))
            rec = dict(
                lo=a,
                hi=b,
                t=t,
                distance_mm=dist,
                travel_mm=radius,
                method=method,
                volume_mm3=vol,
            )
            samples.append(rec)
            if dist > clearance + margin + radius:
                clear += b - a
                rec["decision"] = "separated"
            elif vol > 1e-9 or dist < clearance - margin:
                rec["decision"] = "intersection" if vol > 1e-9 else "clearance"
                hits.append(rec)
                unknown.extend([[x, y, "after_witness"] for x, y, _ in pending])
                unknown.append([a, b, "witness_only"])
                break
            elif level >= depth or bound == 0:
                rec["decision"] = "unresolved"
                unknown.append([a, b, "precision_or_contact"])
            else:
                rec["decision"] = "split"
                pending.extend([(t, b, level + 1), (a, t, level + 1)])
        rows.append(
            dict(
                pair=[first, second],
                speed_mm=bound,
                uncertainty_mm=margin,
                clear_fraction=clear,
                witness=hits,
                unknown=unknown,
                samples=samples,
                status="hit" if hits else "uncertain" if unknown else "clear",
            )
        )
    return rows, count


def run(ctx, d):
    a, b, m = loaded(ctx)
    need(not b["explode"], "请关闭爆炸预览，重新计算姿态和装配")
    need(
        len(a["items"]) >= 2 and type(d["depth"]) == type(d["budget"]) == int,
        "至少两个实例，深度与预算应为整数",
    )
    with cad._LOCK:
        rows, n = sweep(
            a["items"],
            reopen(ctx, m),
            real(d["clearance"], 0, 100),
            real(d["depth"], 2, 20),
            real(d["budget"], 8, 8000),
        )
    ok = all(r["status"] == "clear" for r in rows)
    out = dict(
        source=m["id"],
        algorithm="AABB + OCCT distance/common + rigid velocity interval bound 1.0",
        params=d,
        clear=ok,
        evaluations=n,
        duration_s=(len(b["frames"]) - 1) / b["fps"],
        manufacturing_approved=False,
    )
    dump(ctx, "ccd.json", dict(**out, pairs=rows))
    summary = [
        dict(
            pair=r["pair"],
            status=r["status"],
            hit=r["witness"],
            unresolved=len(r["unknown"]),
            clear_fraction=r["clear_fraction"],
        )
        for r in rows
    ]
    return result(
        "全部连续区间分离" if ok else "隔离 · 存在干涉、净距不足或未覆盖区间",
        [
            dict(
                实例=" × ".join(r["pair"]),
                状态=r["status"],
                分离比例=round(r["clear_fraction"], 6),
                未决段=r["unresolved"],
            )
            for r in summary
        ],
        ["按归一时刻 t 计算。数值筛查只适用本驱动模型，不构成连续无碰撞认证。"],
        **out,
        pairs=summary,
    )
