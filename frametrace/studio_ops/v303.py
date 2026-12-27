import tempfile
from pathlib import Path

from PIL import Image

from .v300 import SPEC as RAIL
from .v300 import digest, dump, number, rail, spec, val
from .v301 import base, invoke, look

SPEC = spec(
    "多角度棚拍组图",
    "每个角度制作一张 1280 × 720 静帧。与环绕轨道相互独立，适合同光同焦复核。",
    *look,
    dict(key="angles", label="方位角 °，最多 6 个", type="json", default=[-38, 0, 38]),
    number("pitch", "仰角 °", 12, -60, 60),
)


def cameras(p, d):
    angles = d["angles"]
    if not isinstance(angles, list) or not 2 <= len(angles) <= 6:
        raise ValueError("输入两到六个角度")
    opts = {f["key"]: f["default"] for f in RAIL["fields"]}
    result = []
    for n, a in enumerate(angles):
        opts.update(
            frames=2, a=val(a, -175, 175), pitch=val(d["pitch"], -60, 60), start=4.5
        )
        result.append(rail(p, opts)["track"][0] | dict(frame=n))
    if len(set(angles)) != len(angles):
        raise ValueError("出现重复角度")
    return result


def run(ctx, d):
    recipe = base(ctx, d, cameras(ctx.project.params, d))
    rows = []
    with tempfile.TemporaryDirectory(dir=ctx.out) as tmp:
        folder = Path(tmp)
        invoke(ctx, recipe, folder, render=True)
        for n, a in enumerate(d["angles"], 1):
            shot = folder / f"view_{n:04d}.png"
            if not shot.is_file():
                raise ValueError("棚拍缺图")
            with Image.open(shot) as im:
                if im.size != (1280, 720):
                    raise ValueError("画幅不一致")
                im.verify()
            rows.append(
                {"方位 °": a, "文件": shot.name, "SHA-256": digest(shot.read_bytes())}
            )
            shot.replace(ctx.out / shot.name)
    dump(ctx.out, "views.json", dict(**recipe, views=rows))
    return dict(summary=f"{len(rows)} 个角度已核验", rows=rows, data=recipe)
