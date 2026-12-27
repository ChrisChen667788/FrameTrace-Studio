from .n075 import *
import io

SPEC = spec(
    "离线回读差异报告",
    "可选上传已填写的 observations.csv。逐点检查缺项、重复、帧偏移和像素误差。未提交时保留未实测状态。",
    upload("csv", "回读点 CSV", ".csv", False),
    text("receipt", "外部运行记录编号"),
    kind="cad",
)


def diff(rows, raw):
    need(isinstance(raw, bytes) and len(raw) <= 6 * 1024**2, "回读 CSV 超限")
    table = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    need(table.fieldnames == ["frame", "point", "x", "y"], "回读列不匹配")
    ref = {(r["frame"], r["point"]): r["xy"] for r in rows}
    out = []
    for r in table:
        k = int(r["frame"]), r["point"]
        need(k in ref and len(r) == 4, "回读坐标重复或不属于本镜")
        xy = [real(float(r[a])) for a in ("x", "y")]
        delta = math.dist(ref.pop(k), xy)
        out.append(dict(frame=k[0], point=k[1], error=delta))
    need(not ref, "回读数据缺失")
    return sorted(out, key=lambda p: -p["error"])


def run(ctx, d):
    doc = xdoc(ctx)
    qa, p = projection(ctx, doc)
    bundle = latest(ctx, "n075")
    need(bundle["projection"] == qa["sha256"], "交接包已过期")
    rows = []
    receipt = ""
    if d["csv"] is not None:
        receipt = expect(d["receipt"], 100)
        rows = diff(json.loads(p.read_bytes()), d["csv"])
    bad = [r for r in rows if r["error"] > 1]
    status = (
        ("有超差" if bad else "提交数据在误差内")
        if rows
        else "仅数学通过，未提交实机数据"
    )
    doc = dict(
        status=status,
        receipt=receipt,
        count=len(rows),
        failed=len(bad),
        ue_verified=False,
        bundle=bundle["sha256"],
    )
    dump(ctx, "readback.json", doc | {"differences": rows})
    return result(
        status,
        rows[:24],
        ["仅核对提交数据，不验证外部运行真实性。未扫描外置盘，未启动 UE"],
        **doc,
    )
