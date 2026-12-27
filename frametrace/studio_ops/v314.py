from PIL import ImageChops, ImageDraw, ImageOps

from .v300 import digest, dump, number, spec, val, vec
from .v312 import photo, picture

SPEC = spec(
    "局部材质差异图",
    "固定机位与分辨率后比较。使用归一化的左、上、右、下界定义允许变化区，阈值针对 RGB 最大通道绝对差。",
    photo("base", "基准图"),
    photo("candidate", "候选图"),
    dict(
        key="box", label="允许修改范围", type="json", default=[0.25, 0.25, 0.75, 0.75]
    ),
    number("limit", "通道阈值", 10, 0, 254, True),
)


def rect(box, size):
    l, t, r, b = vec(box, 4, 1)
    w, h = size
    if not 0 <= l < r <= 1 or not 0 <= t < b <= 1:
        raise ValueError("左上必须小于右下，范围须在 0 到 1")
    result = (round(l * w), round(t * h), round(r * w), round(b * h))
    if result[0] >= result[2] or result[1] >= result[3]:
        raise ValueError("像素范围过小")
    return result


def diff(a, b, limit):
    if a.size != b.size:
        raise ValueError("画幅不匹配")
    r, g, b = ImageChops.difference(a, b).split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    val(limit, 0, 254, True)
    return mx, mx.point(lambda x: 255 if x > limit else 0)


def run(ctx, d):
    a, b = picture(d["base"]), picture(d["candidate"])
    mx, binary = diff(a, b, d["limit"])
    box = rect(d["box"], a.size)
    heat = ImageOps.colorize(mx, "#17242c", "#ff7544", "#efb654", midpoint=50)
    ImageDraw.Draw(heat).rectangle(box, outline="#81efdf", width=2)
    heat.save(ctx.out / "difference.png")
    count = binary.histogram()[255]
    binary.paste(0, box)
    outside = binary.histogram()[255]
    data = dict(
        changed=count,
        outside=outside,
        box=box,
        base=digest(d["base"]),
        candidate=digest(d["candidate"]),
    )
    dump(ctx.out, "comparison.json", data)
    return dict(
        summary=f"共 {count} 像素变化，越界 {outside} 像素",
        warnings=["区域外发生变化，请复核机位与标注"] if outside else [],
        data=data,
    )
