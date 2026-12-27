from .v300 import dump, get, spec, sub, vec

SPEC = spec(
    "镜间遮挡扫查",
    "以 CAD 毫米坐标输入遮蔽盒中心 c 和边长 size。只检测相机至目标点之间的代理盒，不代表整机可见性。",
    dict(
        key="boxes",
        label="遮蔽盒",
        type="json",
        default=[dict(c=[-180, 126, 370], size=[60, 140, 90])],
    ),
)


def blocked(eye, at, box):
    if not isinstance(box, dict) or set(box) != {"c", "size"}:
        raise ValueError("需要中心 c 和尺寸 size")
    centre, size = vec(box["c"]), vec(box["size"])
    if min(size) <= 0:
        raise ValueError("边长须为正")
    t0, t1 = 0.0, 1.0
    for p, v, c, s in zip(eye, sub(at, eye), centre, size):
        if abs(v) < 1e-12:
            if abs(p - c) > s / 2:
                return False
        else:
            a, b = sorted([(c - s / 2 - p) / v, (c + s / 2 - p) / v])
            t0 = max(t0, a)
            t1 = min(t1, b)
            if t0 > t1:
                return False
    return t0 < 1 and t1 > 0


def run(ctx, d):
    boxes = d["boxes"]
    if not isinstance(boxes, list) or not 1 <= len(boxes) <= 64:
        raise ValueError("请输入 1 至 64 个遮蔽盒")
    rows = []
    for f in get(ctx)["track"]:
        hit = [i for i, box in enumerate(boxes, 1) if blocked(f["eye"], f["at"], box)]
        if hit:
            rows.append({"帧": f["frame"], "遮挡盒序号": ",".join(map(str, hit))})
    dump(ctx.out, "occlusion.json", rows)
    return dict(
        summary=f"{len(rows)} 帧被代理盒遮挡",
        rows=rows,
        warnings=["请检查光线穿越区段"] if rows else [],
    )
