from ..production import *

from .. import cad
from .n034 import recipe
from .n017 import previous

SPEC = spec(
    "STEP 特征回读",
    "逐一核对孔心、轴向、直径、孔底及包围盒。数值容限仅控制模型往返误差。",
    num("epsilon", "回读误差限 mm", 0.0001, 0.000001, 0.01, step=0.000001),
)


def measured(path):
    from .. import cad_kernel as k

    reader = k.STEPControl_Reader()
    need(
        reader.ReadFile(str(path)) == k.IFSelect_RetDone
        and reader.TransferRoots() == 1,
        "无法独立读取实体",
    )
    sh = reader.OneShape()
    out = []
    for face, s in k._faces(sh):
        if s.GetType() == k.GeomAbs_Cylinder:
            cyl = s.Cylinder()
            axis = cyl.Axis()
            x, y, _ = axis.Location().Coord()
            box = k._bounds(face)
            a, b, c = axis.Direction().Coord()
            out.append(
                dict(
                    x=x,
                    y=y,
                    d=2 * cyl.Radius(),
                    z=box[2],
                    depth=box[5] - box[2],
                    tilt=math.hypot(a, b),
                    internal=face.Orientation() == k.TopAbs_REVERSED,
                )
            )
    return out, k._bounds(sh)


def inspect(r, actual, box, eps):
    pool = list(actual)
    rows = []
    need(len(pool) == len(r["features"]), "孔或轴段数量不同")
    for t in r["features"]:
        choices = [u for u in pool if u["internal"] == t["internal"]]
        need(choices, "内外表面类型不一致")

        def errors(u):
            return {k: abs(u[k] - t[k]) for k in ("x", "y", "d", "z", "depth")}

        a = min(choices, key=lambda u: max(errors(u).values()))
        pool.remove(a)
        delta = errors(a)
        delta["center"] = math.hypot(delta["x"], delta["y"])
        rows.append(
            dict(
                id=t["id"],
                **a,
                delta=delta,
                passed=max(delta.values()) <= eps and a["tilt"] < 1e-8,
            )
        )
    error = max(abs(a - b) for a, b in zip(box, r["bounds"], strict=True))
    return rows, error, error <= eps and all(u["passed"] for u in rows)


def run(ctx, d):
    r = recipe(ctx)
    a = previous(ctx, "n034")
    need(a["recipe"] == r["id"], "实体版本已过期")
    path = ctx.file("n034", "part.step")
    with cad._LOCK:
        obs, box = measured(path)
    rows, error, ok = inspect(r, obs, box, real(d["epsilon"], 1e-6, 0.01))
    out = dict(
        recipe=r["id"],
        step=a["report"]["step_sha256"],
        measurements=rows,
        box=box,
        bounds_error_mm=error,
        passed=ok,
        epsilon=d["epsilon"],
        manufacturing_approved=False,
    )
    dump(ctx, "inspection.json", out)
    return result(
        "几何回读一致" if ok else "隔离 · 几何不符",
        [
            dict(
                特征=a["id"],
                最大偏差=max(a["delta"].values()),
                轴向偏差=a["tilt"],
                一致=a["passed"],
            )
            for a in rows
        ],
        **out,
    )
