from .v400 import spec, field, number, report, dump
from decimal import Decimal

SPEC = spec(
    "分镜成本复盘",
    "按项目构建回执中的实际复用标记估算。转场仅计相邻画面的新增处理成本，无外部扣款。",
    field("visual", "画面元/秒", 0.8, "number", min=0, max=10000),
    field("sound", "声音元/秒", 0.1, "number", min=0, max=10000),
    field("width", "每个切点单侧处理帧（估算）", 0, "number", min=0, max=24, step=1),
)


def run(ctx, d):
    r = report(ctx)
    v, s = [Decimal(str(number(d[x], 0, 10000, False))) for x in ["visual", "sound"]]
    w = number(d["width"], 0, 24)
    rows = []
    warm = cold = Decimal(0)
    for i, x in enumerate(r["shots"]):
        dur = Decimal(x["frames"]) / 24
        voice = dur * s if r["audio"] else 0
        extra = Decimal((2 * w if i else 0)) * v / 24
        a = dur * v + voice + extra
        b = (
            (0 if x["picture_cached"] else dur * v)
            + (0 if x["audio_cached"] else voice)
            + extra
        )
        warm += b
        cold += a
        rows.append(
            {
                "镜号": x["id"],
                "冷渲元": float(round(a, 4)),
                "本次元": float(round(b, 4)),
                "转场附加元": float(round(extra, 4)),
            }
        )
    data = dict(
        cold=float(round(cold, 4)),
        estimated=float(round(warm, 4)),
        saved=float(round(cold - warm, 4)),
    )
    dump(ctx, "cost.json", dict(totals=data, shots=rows))
    return dict(
        summary=f"预计本次 {warm:.2f} 元 · 节省 {cold - warm:.2f} 元",
        data=data,
        rows=rows,
    )
