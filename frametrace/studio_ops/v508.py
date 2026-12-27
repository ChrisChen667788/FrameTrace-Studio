from ..production import *
from .v507 import setup, PLUGIN
from PIL import Image, ImageDraw
from ..media import _font

SPEC = spec(
    "离线扩展渲染",
    "请先在 5.7 启用本项目的图表扩展。显式传入数值和单位。",
    text("title", "图名", "工位耗时示意"),
    text("unit", "单位", "s"),
    grid(
        "series",
        "项目与数值",
        [
            dict(name="定位", value=12),
            dict(name="确认", value=8),
            dict(name="复位", value=4),
        ],
    ),
)


def run(ctx, d):
    with ctx.store.tx() as db:
        setup(db)
        row = db.execute(
            "select * from studio_extension where pid=? and plugin=?", (ctx.pid, PLUGIN)
        ).fetchone()
        need(
            row
            and row["enabled"]
            and row["version"] == "1.0"
            and json.loads(row["permissions"]) == ["plot.png"],
            "本项目扩展未授权或已停用",
        )
    pts = [
        (expect(x["name"], 12), real(x["value"], 0, 1e6)) for x in seq(d["series"], 12)
    ]
    peak = max(v for _, v in pts)
    need(
        peak > 0 and len(set(k for k, v in pts)) == len(pts),
        "至少一项为正，项目不能重名",
    )
    unit = expect(d["unit"], 8)
    im = Image.new("RGB", (1280, 200 + 76 * len(pts)), "#12232c")
    p = ImageDraw.Draw(im)
    p.text((60, 52), expect(d["title"], 26), "#e4f2f7", _font(40, True))
    for i, (k, v) in enumerate(pts):
        y = 145 + i * 76
        p.text((60, y), k, "#adc5ca", _font(24))
        if v:
            p.rounded_rectangle(
                (370, y, 370 + round(590 * v / peak), y + 30),
                min(5, round(285 * v / peak)),
                "#73ddcc",
            )
        p.text((995, y), f"{v:g} {unit}", "#e4f2f7", _font(22))
    im.save(ctx.out / "plot.png")
    return result(
        f"{len(pts)} 项 · 最大值 {peak:g} {unit}",
        [{"项目": k, "数值": v, "单位": unit} for k, v in pts],
        plugin=PLUGIN,
        input_digest=fingerprint(d),
    )
