from .n049 import *
from ..media import _font
from ..cinema_ink import stroke, draw_ink

SPEC = spec(
    "公式与流程逐项揭示",
    "直接编辑公式或流程，每个条目按独立帧入场。定位到草剪中的镜头。画布 1280 × 720。",
    text("cut", "镜号", "C001"),
    option("kind", "样式", "公式", "流程", "参数表", "手写标注"),
    grid("ink", "手写标注 · 可粘贴时间线对象轨的 ink 笔迹数组", []),
    grid("items", "条目", ["Q", "=", "U", "×", "A", "×", "ΔT"]),
    num("in", "首帧", 0, 0, 1439, step=1),
    num("gap", "间隔帧", 6, 1, 72, step=1),
    num("y", "顶边像素", 120, 0, 720, step=1),
    kind="film",
)


def theme(ctx):
    t = latest(ctx, "n049")["tokens"] if ctx.latest("n049") else THEME
    return t, identity(t)


def compile_overlay(ctx, d):
    doc = edit(ctx)
    t, h = theme(ctx)
    c = next((c for c in doc["cuts"] if c["id"] == d["cut"]), None)
    need(c, "找不到该镜号")
    f = _font(t["size"], t["bold"])
    ink = d.get("ink", [])
    need(
        type(ink) is list and len(ink) <= 32 and (not ink or d["kind"] == "手写标注"),
        "时序笔迹仅用于手写标注，每镜限 32 笔",
    )
    strokes = [stroke(s, c["frames"]) for s in ink]
    items = [] if strokes else [expect(s, 64) for s in seq(d["items"], 24)]
    if d["kind"] == "流程":
        items = [
            s + ("   →" if i + 1 < len(items) else "") for i, s in enumerate(items)
        ]
    if d["kind"] == "参数表":
        need(all(s.count("|") == 1 for s in items), "参数表每行填 参数|值")
        items = [s.replace("|", "      ") for s in items]
    boxes = []
    x = 72
    y = whole(d["y"], 0, 720)
    for i, s in enumerate(items):
        a = whole(d["in"], 0, 1439) + i * whole(d["gap"], 1, 72)
        need(a < c["frames"], f"第 {a} 帧超出镜长")
        w = math.ceil(f.getlength(s)) + 32
        hh = t["size"] + 32
        boxes.append(dict(text=s, rect=[x, y, x + w, y + hh], start=a))
        if t["layout"] == "横排" and d["kind"] != "参数表":
            x += w + 6
        else:
            y += hh + 6
    for j, s in enumerate(strokes, 1):
        xx, yy = zip(*s["points"])
        r = (s["width"] + 1) // 2
        boxes.append(
            dict(
                text=f"笔迹 {j}",
                rect=[min(xx) - r, min(yy) - r, max(xx) + r + 1, max(yy) + r + 1],
                start=s["start"],
            )
        )
    return dict(
        ink=strokes,
        narration=c["shot"]["narration"],
        caption=c["shot"].get("caption") or c["shot"]["narration"],
        boxes=boxes,
        kind=d["kind"],
        evidence=fingerprint(doc["claims"][c["claim"]]),
        style=t,
        theme=h,
        edit=fingerprint(doc),
        offset=c["start"],
        cut=c["id"],
        frames=c["frames"],
    )


def draw(doc, i):
    t = doc["style"]
    im = Image.new("RGBA", (1280, 720))
    if doc.get("ink"):
        return draw_ink(im, doc["ink"], i)
    p = ImageDraw.Draw(im)
    f = _font(t["size"], t["bold"])
    for j, b in enumerate(doc["boxes"]):
        if i < b["start"]:
            continue
        x, y, r, z = b["rect"]
        p.rounded_rectangle((x, y, r, z), 8, t["bg"])
        p.text(
            (x + 16, (y + z) // 2),
            b["text"],
            t["accent"] if j == 0 else t["fg"],
            f,
            anchor="lm",
        )
        if doc.get("kind") == "手写标注":
            amount = round(48 * min(1, (i - b["start"] + 1) / 12))
            p.line(
                [
                    (x + 8 + (r - x - 16) * k / 48, z - 5 + 2 * math.sin(k / 4))
                    for k in range(amount + 1)
                ],
                t["accent"],
                3,
            )
            continue
        p.line(
            (
                x + 8,
                z - 3,
                x + 8 + round((r - x - 16) * min(1, (i - b["start"] + 1) / 6)),
                z - 3,
            ),
            t["accent"],
            2,
        )
    return im


def run(ctx, d):
    o = compile_overlay(ctx, d)
    draw(o, o["frames"] - 1).save(ctx.out / "overlay.png")
    dump(ctx, "overlay.json", o)
    return result(
        f"{d['cut']} · {len(o['boxes'])} 项",
        [{"符号": b["text"], "入帧": b["start"] + o["offset"]} for b in o["boxes"]],
        overlay=o,
    )
