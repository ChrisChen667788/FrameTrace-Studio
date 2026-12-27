"""Customer-free, allow-listed design tokens. Store no copy in the template."""

from .n047 import current
from .n045 import *
from . import n045
from .v114 import check
from ..media import _font, _fonts
from PIL import Image, ImageDraw, __version__ as pil_version, features


def environment():
    return dict(
        renderer="FT.overlay.2",
        pillow=pil_version,
        freetype=features.version("freetype2"),
        raqm=features.version("raqm"),
        fonts=[
            dict(file=Path(path).name, digest=digest(Path(path)), index=idx)
            for path, idx in _fonts()
        ],
    )


THEME = dict(
    bg="#0C1D2B", fg="#F2F6FA", accent="#76F6D0", size=38, bold=True, layout="横排"
)
SPEC = spec(
    "无内容课程母版",
    "只交换设计参数，不导入上一门课的正文。可用导出的样式 JSON 替换下表。文件摘要变化也会重新检查。",
    grid("tokens", "样式 · size 为像素，layout 可填 横排 或 堆叠", THEME),
    kind="film",
)


def edit(ctx):
    return (
        current(ctx, "最新编辑")
        if ctx.latest("n045")
        else n045.build(ctx, defaults(n045.SPEC))
    )


def identity(t):
    need(
        set(t) == set(THEME)
        and t["layout"] in ["横排", "堆叠"]
        and type(t["bold"]) == bool,
        "请检查母版键名、布局和字重",
    )
    whole(t["size"], 26, 68)
    for key in ("fg", "accent"):
        check(t["bg"], t[key])
    return fingerprint([t, environment()])


def run(ctx, d):
    t = d["tokens"]
    h = identity(t)
    old = (ctx.latest("n049") or {}).get("data", {})
    keys = [k for k in THEME if old.get("tokens", {}).get(k) != t[k]]
    cuts = edit(ctx)["cuts"]
    ids = [r["id"] for r in cuts] if h != old.get("hash") else []
    dump(ctx, "theme.json", t)
    im = Image.new("RGB", (960, 280), t["bg"])
    p = ImageDraw.Draw(im)
    p.text((40, 48), "A   /   01      热平衡", t["accent"], _font(t["size"], t["bold"]))
    p.text((40, 158), "Q   =   U × A × ΔT", t["fg"], _font(t["size"]))
    im.save(ctx.out / "specimen.png")
    dump(ctx, "engine.json", environment())
    for name, bg, fg, accent in [
        ("light", "#f7f9fa", "#172533", "#12645a"),
        ("dark", THEME["bg"], THEME["fg"], THEME["accent"]),
    ]:
        swatch = Image.new("RGB", (720, 200), bg)
        draw = ImageDraw.Draw(swatch)
        draw.rounded_rectangle((20, 20, 700, 180), 8, outline=accent, width=2)
        draw.text((48, 44), "镜头   /   01   ·   审核中", accent, _font(24, True))
        draw.text((48, 96), "Q  =  U × A × ΔT", fg, _font(40, True))
        swatch.save(ctx.out / (name + ".png"))
    return result(
        f"需重检 {len(ids)} 镜",
        [{"镜号": i, "更改": "、".join(keys) or "字体"} for i in ids],
        tokens=t,
        hash=h,
        affected=ids,
    )
