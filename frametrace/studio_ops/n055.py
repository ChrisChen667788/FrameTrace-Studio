from .n054 import *

SPEC = spec(
    "跟焦棚拍与可编辑工程",
    "运行本机 Blender，交付带相机关键帧的工程与预览。先检查焦点和遮挡。长轨道可选区间，单次最多 144 帧。",
    *v301.look,
    num("start", "首帧", 0, 0, 1439, step=1),
    num("count", "帧数（0 至尾）", 0, 0, 144, step=1),
    option("size", "横向分辨率", "960", "640", "1280"),
    num("samples", "采样", 3, 2, 24, step=1),
    kind="cad",
)


def window(rig, check, d):
    need(check["rig"] == rig["sha256"], "机位已变化，请重做遮挡检查")
    tr = rig["rig"]["track"]
    a = whole(d["start"], 0, len(tr) - 1)
    b = a + whole(d["count"] or len(tr) - a, 1, min(144, len(tr) - a))
    need(
        check["clear"]
        and check["trace"][0]["frame"] <= a
        and check["trace"][-1]["frame"] >= b - 1,
        "拍摄段需要无告警的逐帧检查",
    )
    return tr[a:b]


def run(ctx, d):
    rig, check = latest(ctx, "n053"), latest(ctx, "n054")
    tr = window(rig, check, d)
    recipe = v301.base(ctx, d, tr)
    need(recipe["mesh_sha256"] == check["mesh"], "网格已变化")
    need(d["size"] in ["640", "960", "1280"], "请选画幅")
    w = int(d["size"])
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        folder = Path(t)
        v301.invoke(
            ctx,
            recipe,
            folder,
            width=w,
            samples=whole(d["samples"], 2, 24),
            render=True,
            export=True,
        )
        (folder / "camera.blend").replace(ctx.out / "camera.blend")
        v302.video(folder, ctx.out / "shot.mp4", len(tr), w)
    dump(ctx, "shoot.json", dict(recipe=recipe, settings=d))
    return result(
        f"Cycles · {w} px · {len(tr)} 帧",
        count=len(tr),
        start=d["start"],
        width=w,
        trace=fingerprint(check),
        sha256=digest(ctx.out / "shot.mp4"),
    )
