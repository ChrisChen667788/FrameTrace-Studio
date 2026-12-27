from ..production import *

from .n017 import previous
from itertools import combinations

SPEC = spec(
    "连续碰撞球检查",
    "直线运动求精确二次方程接触区间。转动引起的弧线按弦段估算，明确标注覆盖不足。",
    num("clearance", "额外净距 mm", 0, 0, 100, step=0.1),
)


def motion(ctx):
    a = previous(ctx, "n037")
    b = previous(ctx, "n038")
    need(b["assembly"] == a["id"], "请重新计算姿态")
    return a, b


def sweep(p, q, r):
    delta = [y - x for x, y in zip(p, q)]
    a = sum(v * v for v in delta)
    b = sum(x * v for x, v in zip(p, delta))
    c = sum(x * x for x in p) - r * r
    if a < 1e-22:
        return (0, 1) if c <= 0 else None
    disc = b * b - a * c
    if disc < 0:
        return None
    t = math.sqrt(disc)
    u = max(0, (-b - t) / a)
    v = min(1, (-b + t) / a)
    if u <= v:
        return u, v


def run(ctx, d):
    a, b = motion(ctx)
    need(not b["explode"], "爆炸视图不能用于运动干涉检查")
    frames = b["frames"]
    fps = b["fps"]
    turn = {}
    hits = []
    partial = []
    for item in a["items"]:
        turn[item["id"]] = (
            turn.get(item["parent"], False)
            or item["joint"] == "hinge"
            and item["drive"] != 0
        )
    for l, r in combinations(a["items"], 2):
        pair = [l["id"], r["id"]]
        radius = l["radius"] + r["radius"] + real(d["clearance"], 0, 100)
        arc = any(turn.get(v["parent"], False) for v in (l, r))
        if arc:
            partial.append(pair)
        prev = None
        for j, f in enumerate(frames):
            diff = [x - y for x, y in zip(f[pair[0]]["xyz"], f[pair[1]]["xyz"])]
            if prev is not None:
                t = sweep(prev, diff, radius)
                if t:
                    start = (j - 1 + t[0]) / fps
                    end = (j - 1 + t[1]) / fps
                    if (
                        hits
                        and hits[-1]["pair"] == pair
                        and abs(hits[-1]["end"] - start) < 1e-10
                    ):
                        hits[-1]["end"] = end
                    else:
                        hits.append(
                            dict(
                                pair=pair,
                                start=start,
                                end=end,
                                method="chord" if arc else "linear-exact",
                            )
                        )
            prev = diff
    out = dict(
        motion=b["id"],
        hits=hits,
        incomplete=partial,
        step=1 / fps,
        clearance=d["clearance"],
        solid_test=False,
    )
    dump(ctx, "contacts.json", out)
    return result(
        f"{len(hits)} 个代理接触区间 · {len(partial)} 对弧线覆盖不足",
        hits[:120],
        ["球代理不能替代实体检查，弧线须补检"],
        **out,
    )
