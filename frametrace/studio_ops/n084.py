from ..production import spec, text, num, toggle, upload, need, result, dump, real
from . import v504
from .v500 import transaction, code

SPEC = spec(
    "回片实读与合格成本",
    "要求本地账本已实付或确认免费。逐轨实读，完整解码，核对技术审核编号，计算本单每分钟成本。",
    text("order", "原单号", "ARK-001"),
    text("sha", "预期 SHA-256"),
    upload("movie", "原回片", ".mp4"),
    num("seconds", "目标秒数", 60, 0.1, 120),
    num("minimum", "最低宽度", 1280, 16, 4096, step=1),
    toggle("audio", "需有声轨", True),
    text("sign", "技术复核单号"),
)


def run(ctx, d):
    order = code(d["order"])
    sign = code(d["sign"])
    with transaction(ctx) as db:
        need(
            db.execute("select 1 from sqlite_master where name='ft8_cost'").fetchone(),
            "请先完成核账",
        )
        row = db.execute(
            "select paid,receipt from ft8_cost where pid=? and rev=? and bid=?",
            (ctx.pid, ctx.v, order),
        ).fetchone()
        need(row and row["receipt"], "费用仍待核")
    checked = v504.run(
        ctx,
        dict(
            order=order,
            sha=d["sha"],
            minimum=d["minimum"],
            seconds=d["seconds"],
            tolerance=0.1,
            audio=d["audio"],
            movie=d["movie"],
        ),
    )
    duration = real(checked["data"]["seconds"], 0.01, 120)
    actual = round(row["paid"] * 60 / duration, 2)
    info = dict(
        order=order,
        seconds=duration,
        sign=sign,
        cents=row["paid"],
        per_minute=actual,
        sha256=d["sha"],
    )
    from ..enterprise8.meter import outcome

    with transaction(ctx) as db:
        outcome(db, ctx.pid, ctx.v, order, True, sign, duration, d["sha"])
    dump(ctx, "yield.json", info)
    return result(
        f"实读 {duration:.2f} 秒 · {actual} 分/分钟",
        [dict(工单=order, 技术复核=sign, 成本分=row["paid"])],
        ["技术单号需由负责人独立复核。单笔费用不含其他失败工单。"],
        **info,
    )
