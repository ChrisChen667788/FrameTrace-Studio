from ..production import *
from .x208 import verify
from .x206 import loaded

SPEC = spec(
    "外部坐标与镜像错轴复核",
    "上传逐帧实测外部标记，格式参照 x208 markers.json。每实例依次记录原点和沿正 XYZ 各 10 mm 的世界坐标。",
    upload("observed", "外部测点 JSON", ".json"),
    num("tol", "每标记限值 mm", 0.001, 0.00001, 0.25, step=0.00001),
    kind="cad",
)


def run(ctx, d):
    _, b, m = loaded(ctx)
    raw = d["observed"]
    doc = json.loads(raw)
    need(type(doc) == dict and len(raw) <= 5_000_000, "测点结构无效")
    checks = verify(doc.get("markers"), b["frames"], real(d["tol"], 0.00001, 0.25))
    failed = [r for r in checks if not r["passed"]]
    out = dict(
        source=m["id"],
        input_sha256=hashlib.sha256(raw).hexdigest(),
        tol=d["tol"],
        suspects=sorted({f["key"] for f in failed}),
        failed=len(failed),
        total=len(checks),
    )
    dump(ctx, "frame-audit.json", dict(**out, checks=checks))
    return result(
        "坐标标记通过" if not failed else f"{len(failed)} 个实例帧异常 · 已隔离",
        [
            dict(
                实例=r["key"],
                帧=r["frame"],
                镜像=r["mirror"],
                错轴=r["axis_mismatch"],
                最大偏差_mm=max(r["deltas_mm"]),
            )
            for r in failed[:80]
        ],
        **out,
    )
