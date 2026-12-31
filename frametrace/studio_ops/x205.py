from ..production import *

"""Independent probe points in datum-aligned work coordinates. Screening only."""
from .x204 import subject
from .n017 import previous
from ..geometry_next.drawing import demo, decode


def sample():
    out = {}
    for f in decode(demo())[0]["features"]:
        out[f["id"]] = {
            "bottom": f["z"],
            "top": 12,
            "rings": [
                [
                    [f["x"] + dx * f["d"] / 2, f["y"] + dy * f["d"] / 2, z]
                    for dx, dy in [(1, 0), (0, 1), (-1, 0), (0, -1)]
                ]
                for z in [f["z"] + 0.1, 11.9]
            ],
        }
    return out


SPEC = spec(
    "独立测点与形位筛查",
    "输入已标定基准坐标系中的双截面测点、孔底、顶面和板面点。预填为演示数据。限值是本次检验假设，不能代替检验规范。",
    option("source", "来源", "DXF 签认件", "参数树零件"),
    text("basis", "检验依据与坐标基准", "SYNTHETIC-01 / A-B-C"),
    grid("rings", "逐特征底高、顶高、两组同高 XYZ", sample()),
    grid(
        "plane",
        "相对基准面 A 的上表面 XYZ",
        [[3, 3, 12], [96, 3, 12], [27, 59, 12], [66, 60, 12.001]],
    ),
    grid(
        "limits",
        "逐项限值 mm",
        dict(
            position=0.05,
            size=0.02,
            roundness=0.01,
            axis=0.03,
            depth=0.05,
            z=0.05,
            parallel=0.02,
            flat=0.01,
        ),
    ),
    num("guard", "每项测量结果的保护带 mm", 0.002, 0, 2, step=0.001),
    kind="cad",
)


def pts(rows):
    return [[real(x) for x in p] for p in seq(rows, 1000) if need_len(p)]


def need_len(p):
    need(type(p) == list and len(p) == 3, "需要 XYZ 三元组")
    return True


def fit(points, fn):
    n = len(points)
    need(n >= 4 and len(set(map(tuple, points))) >= 4, "至少四个不同测点")
    x, y, z = (sum(v) / n for v in zip(*points))
    a = [(p - x, q - y, fn(p - x, q - y, r - z)) for p, q, r in points]
    xx, yy, xy, xz, yz = (
        sum(u[i] * u[j] for u in a) for i, j in ((0, 0), (1, 1), (0, 1), (0, 2), (1, 2))
    )
    det = xx * yy - xy * xy
    need(det > 1e-10 * (xx + yy) ** 2, "测点共线或病态")
    return x, y, z, (xz * yy - yz * xy) / det, (yz * xx - xz * xy) / det


def ring(rows):
    p = pts(rows)
    x, y, z, a, b = fit(p, lambda u, v, w: (u * u + v * v) / 2)
    cx = x + a
    cy = y + b
    need(all(abs(r - z) < 1e-6 for _, _, r in p), "截面 Z 必须一致")
    angles = sorted(math.atan2(v - cy, u - cx) for u, v, _ in p)
    need(
        max(v - u for u, v in zip(angles, angles[1:] + [angles[0] + math.tau]))
        < math.pi,
        "测点未覆盖整环",
    )
    rr = [math.hypot(u - cx, v - cy) for u, v, _ in p]
    return dict(x=cx, y=cy, z=z, d=2 * sum(rr) / len(rr), roundness=max(rr) - min(rr))


def run(ctx, d):
    r, rows, step, mesh, path = subject(ctx, d["source"])
    proof = previous(ctx, "x204")
    need((proof.get("step"), proof.get("mesh")) == (step, mesh), "网格核对与当前实体版本不符，请用 X204 重新核对本版实体与网格")
    lim = d["limits"]
    guard = real(d["guard"], 0, 2)
    need(
        type(lim) == dict
        and set(lim) == set(defaults(SPEC)["limits"])
        and all(real(v, 0.000001, 100) > 0 for v in lim.values()),
        "限值不完整",
    )
    need(
        type(d["rings"]) == dict and set(d["rings"]) == {u["id"] for u in rows},
        "请录入所有同版特征",
    )
    report = []

    def add(k, vals, cap, detail):
        st = {
            name: "fail"
            if v - guard > cap[name]
            else "uncertain"
            if v + guard > cap[name]
            else "pass"
            for name, v in vals.items()
        }
        report.append(
            dict(
                id=k,
                errors_mm=vals,
                limits_mm={n: cap[n] for n in vals},
                verdict=st,
                details=detail,
                passed=all(v == "pass" for v in st.values()),
            )
        )

    for f in r["features"]:
        o = d["rings"][f["id"]]
        need(
            type(o) == dict
            and set(o) == {"bottom", "top", "rings"}
            and type(o["rings"]) == list
            and len(o["rings"]) == 2,
            "测点结构错误",
        )
        low, high = real(o["bottom"]), real(o["top"])
        p, q = map(ring, o["rings"])
        need(
            low <= p["z"] < q["z"] <= high and q["z"] - p["z"] >= (high - low) * 0.5,
            "测点轴向跨度应不少于一半",
        )

        def center(z):
            return [
                p[k] + (z - p["z"]) * (q[k] - p[k]) / (q["z"] - p["z"])
                for k in ("x", "y")
            ]

        cap = lim | dict(
            size=min(lim["size"], f.get("d_tol", lim["size"])),
            depth=min(lim["depth"], f.get("depth_tol", lim["depth"])),
        )
        vals = dict(
            position=2
            * max(math.dist(center(z), [f["x"], f["y"]]) for z in (low, high)),
            axis=math.dist(center(low), center(high)),
            size=max(abs(a["d"] - f["d"]) for a in (p, q)),
            roundness=max(a["roundness"] for a in (p, q)),
            depth=abs(high - low - f["depth"]),
            z=abs(low - f["z"]),
        )
        add(f["id"], vals, cap, [p, q])
    points = pts(d["plane"])
    x, y, z, a, b = fit(points, lambda u, v, w: w)
    zs = [p[2] for p in points]
    res = [
        (w - z - a * (u - x) - b * (v - y)) / math.sqrt(1 + a * a + b * b)
        for u, v, w in points
    ]
    add(
        "PLANE",
        dict(parallel=max(zs) - min(zs), flat=max(res) - min(res)),
        lim,
        dict(slope_x=a, slope_y=b, samples=len(points)),
    )
    out = dict(
        step=step,
        basis=expect(d["basis"]),
        guard_mm=guard,
        report=report,
        all_within=all(v["passed"] for v in report),
        input_sha256=fingerprint(d),
        manufacturing_approved=False,
    )
    dump(ctx, "probe-input.json", d)
    dump(ctx, "probe-result.json", out)
    return result(
        "抽样落在保护带内" if out["all_within"] else "隔离 · 超限或不确定",
        [
            dict(
                编号=v["id"],
                复核=v["passed"],
                异常=" / ".join(k for k, x in v["verdict"].items() if x != "pass")
                or "无",
            )
            for v in report
        ],
        [
            "只检查有限测点。拟合圆及最小二乘平面不等于最小区域评定，配合与基准系需要计量人员确认。"
        ],
        **out,
    )
