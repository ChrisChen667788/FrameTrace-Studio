from ..production import *

"""Rectify four fiducials, check an independent fifth, then sample a gauge."""
import io
from PIL import Image, ImageDraw, ImageChops
from .n017 import previous
from .n043 import read

SPEC = spec(
    "机位校正与盲区抽检",
    "先在 n042 确定标尺。上传表盘 PNG 的四个对应点及独立中心标记，矫正透视后检查读数、高光与批准色块。空图为合成示例。",
    upload("photo", "表盘 PNG", ".png", False),
    grid(
        "quad", "对应标定图四角，左上起顺时针", [[0, 0], [900, 0], [900, 900], [0, 900]]
    ),
    grid("center", "独立中心像素 XY", [450, 450]),
    num("residual", "允许中心残差 px", 2, 0.01, 100, step=0.01),
    grid("blind", "盲区，矫正后坐标 [左,上,右,下]", []),
    grid(
        "color",
        "品牌色抽查区与 sRGB 目标",
        dict(box=[0, 0, 20, 20], rgb=[17, 26, 36], limit=6),
    ),
    grid("curve", "同机位实测示值→参考值，留空不补偿", []),
    num("tolerance", "读数误差限", 0.45, 0, 100, step=0.01),
    num("glare", "高光上限 %", 3, 0, 100, step=0.1),
    kind="cad",
)


def xy(p):
    need(type(p) == list and len(p) == 2, "坐标需两个数")
    return [real(v, -100000, 100000) for v in p]


def rectify(points, w, h):
    need(type(points) == list and len(points) == 4, "需要四角")
    p = list(map(xy, points))
    for i, (x, y) in enumerate(p):
        a, b = p[i - 1]
        u, v = p[(i + 1) % 4]
        need(
            0 <= x <= w and 0 <= y <= h and (x - a) * (v - y) - (y - b) * (u - x) > 1,
            "四角须在画幅内顺时针构成凸四边形",
        )
    mat = []
    for (X, Y), (u, v) in zip([(0, 0), (900, 0), (900, 900), (0, 900)], p):
        mat.append([X, Y, 1, 0, 0, 0, -X * u, -Y * u, u])
        mat.append([0, 0, 0, X, Y, 1, -X * v, -Y * v, v])
    for j in range(8):
        k = max(range(j, 8), key=lambda i: abs(mat[i][j]))
        mat[j], mat[k] = mat[k], mat[j]
        pivot = mat[j][j]
        need(abs(pivot) > 1e-10, "机位标记病态")
        mat[j] = [v / pivot for v in mat[j]]
        for i, row in enumerate(mat):
            if i != j:
                mat[i] = [a - row[j] * b for a, b in zip(row, mat[j])]
    return [row[-1] for row in mat]


def rect(row):
    need(
        type(row) == list
        and len(row) == 4
        and all(type(i) == int for i in row)
        and 0 <= row[0] < row[2] <= 900
        and 0 <= row[1] < row[3] <= 900,
        "区域越界",
    )
    return tuple(row)


def correct(curve, v):
    if not curve:
        return v
    knots = list(map(xy, seq(curve, 40)))
    need(
        len(knots) > 1
        and all(x < u and y < w for (x, y), (u, w) in zip(knots, knots[1:])),
        "补偿点应严格递增",
    )
    if v is None:
        return None
    for (x, y), (u, w) in zip(knots, knots[1:]):
        if x <= v <= u:
            return y + (w - y) * (v - x) / (u - x)
    raise ValueError("示值超过标定范围，禁止外推")


def run(ctx, d):
    a = previous(ctx, "n042")
    raw = (
        d.get("photo")
        if d.get("photo") is not None
        else ctx.file("n042", "macro.png").read_bytes()
    )
    with Image.open(io.BytesIO(raw)) as im:
        need(
            im.format == "PNG"
            and im.width * im.height <= 15000000
            and im.mode == "RGB"
            and "transparency" not in im.info,
            "限不透明 RGB PNG",
        )
        co = rectify(d["quad"], *im.size)
        residual = math.dist(
            xy(d["center"]),
            [
                ((co[j] + co[j + 1]) * 450 + co[j + 2]) / ((co[6] + co[7]) * 450 + 1)
                for j in (0, 3)
            ],
        )
        need(residual <= d["residual"], "独立中心与四角标定不符")
        aligned = im.transform(
            (900, 900),
            Image.Transform.PERSPECTIVE,
            co,
            resample=Image.Resampling.BICUBIC,
        )
    aligned.save(ctx.out / "rectified.png")
    with Image.open(ctx.file("n042", "macro-mask.png")) as mask:
        blind = Image.new("L", aligned.size)
        need(type(d["blind"]) == list and len(d["blind"]) <= 100, "盲区格式错误")
        for rec in d["blind"]:
            x, y, u, v = rect(rec)
            ImageDraw.Draw(blind).rectangle((x, y, u - 1, v - 1), fill=255)
        blocked = ImageChops.multiply(blind, mask).histogram()[255]
        Image.composite(Image.new("RGB", aligned.size, "#ef5f4c"), aligned, blind).save(
            ctx.out / "blind.png"
        )
        value, glare = read(aligned, mask, a["views"]["macro"], a["settings"])
    corrected = correct(d["curve"], value)
    color = d["color"]
    rgb = color["rgb"]
    need(
        type(rgb) == list
        and len(rgb) == 3
        and all(type(v) == int and 0 <= v <= 255 for v in rgb),
        "无效目标颜色",
    )
    from PIL.ImageStat import Stat

    observed = Stat(aligned.crop(rect(color["box"]))).mean
    error = math.dist(observed, rgb)
    ok = (
        corrected is not None
        and abs(corrected - a["settings"]["value"]) <= d["tolerance"]
        and glare <= d["glare"]
        and blocked == 0
        and error <= real(color["limit"], 0, 442)
    )
    out = dict(
        reference=fingerprint(a),
        synthetic=d.get("photo") is None,
        image_sha256=hashlib.sha256(raw).hexdigest(),
        input={k: v for k, v in d.items() if k not in ("photo", "photo_name")},
        homography=co,
        residual_px=residual,
        blocked_px=blocked,
        reading=value,
        corrected=corrected,
        glare_pct=glare,
        observed_rgb=observed,
        rgb_distance=error,
        passed=ok,
    )
    dump(ctx, "registration.json", out)
    return result(
        "抽样通过" if ok else "隔离 · 机位、读数或遮挡异常",
        [
            dict(
                中心残差=residual,
                遮挡像素=blocked,
                校正读数=corrected,
                色差_RGB=error,
                高光比例=glare,
            )
        ],
        ["平面透视与同机位查表不代替曲面折射建模。RGB 均值不等于色度仪读数。"],
        **out,
    )
