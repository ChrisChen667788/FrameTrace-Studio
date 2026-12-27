from .n074 import *

SPEC = spec(
    "Sequencer 离线交接包",
    "按剪切点划分相机段，导出 Movie Render Queue 建议参数、回读空表与轴标参考。工程默认禁止执行。",
    text("name", "序列名", "FT_Assembly"),
    toggle("mesh", "附本版已核验 GLB"),
    kind="cad",
)


def ranges(doc, name):
    need(re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,47}", name), "请使用英文字母开头的序列名")
    stops = doc["cuts"] + [doc["end_exclusive"]]
    need(
        doc["start"] == stops[0] and all(a < b for a, b in zip(stops, stops[1:])),
        "切点异常",
    )
    return [
        dict(
            actor=f"{name}_Cam{i + 1:02}",
            start=a,
            end_exclusive=b,
            source_frame=a - stops[0],
            interpolation="linear",
            channels=["Transform", "CurrentFocalLength", "ManualFocusDistance"],
        )
        for i, (a, b) in enumerate(zip(stops, stops[1:]))
    ]


def projection(ctx, doc):
    qa = latest(ctx, "n074")
    p = ctx.file("n074", "projection.json")
    need(qa["source"] == fingerprint(doc) and qa["sha256"] == digest(p), "请重算标定点")
    return qa, p


def run(ctx, d):
    doc = xdoc(ctx)
    qa, p = projection(ctx, doc)
    w = qa["width"]
    spec = dict(
        name=d["name"],
        sequence=ranges(doc, d["name"]),
        queue=dict(
            format="EXR",
            resolution=[w, w * 9 // 16],
            fps=24,
            overscan=0,
            temporal_samples=1,
        ),
        execute=False,
        verified=False,
        asset=doc["mesh"],
        projection=qa["sha256"],
    )
    dump(ctx, "sequencer.json", spec)
    with (ctx.out / "observations.csv").open("w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["frame", "point", "x", "y"])
        for row in json.loads(p.read_bytes()):
            wr.writerow([row["frame"], row["point"], "", ""])
    with zipfile.ZipFile(
        ctx.out / "handoff.zip", "w", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for k in ("sequencer.json", "observations.csv"):
            z.write(ctx.out / k, k)
        for k in ("cine-camera.csv", "exchange.json"):
            z.write(ctx.file("n073", k), k)
        z.write(p, "projection.json")
        if d["mesh"]:
            mesh = ctx.root / "model.glb"
            need(
                mesh.is_file()
                and not mesh.is_symlink()
                and digest(mesh) == doc["mesh"],
                "模型摘要不符",
            )
            z.write(mesh, "model.glb")
        z.writestr(
            "README.txt",
            "按 exchange.json 的坐标约定绑定 CineCameraActor。按半开区间创建 Camera Cuts，避免首尾重帧。回填 observations.csv 的屏幕坐标（左上原点，像素）。本包不含可执行插件或 UE 实测结论。",
        )
    return result(
        "已生成禁用执行的摄影交接包",
        sha256=digest(ctx.out / "handoff.zip"),
        projection=qa["sha256"],
        ue_verified=False,
    )
