import csv, io
from ..production import spec, upload, grid, text, result, need, dump
from .v500 import code, positive, transaction
from .v502 import schema

SPEC = spec(
    "供应商账单比对",
    "按单一供应商与当前项目对账。CSV 使用 UTF-8、首行 order,paid，金额为整数分。留空则读取下方列表。",
    text("provider", "供应商代号", "LOCAL"),
    upload("file", "供应商 CSV", ".csv", required=False),
    grid("lines", "账单明细，paid 为分", [dict(order="ORDER-01", paid=600)]),
)


def imported(d):
    rows = d["lines"]
    if d.get("file") is not None:
        need(len(d["file"]) <= 300000, "账单过大")
        rows = []
        try:
            source = csv.reader(io.StringIO(d["file"].decode("utf-8-sig")), strict=True)
            need(next(source, None) == ["order", "paid"], "首行须为 order,paid")
            for line in source:
                need(
                    len(line) == 2
                    and line[1].isascii()
                    and line[1].isdecimal()
                    and len(line[1]) <= 10,
                    "请按两列填写请求号和非负整数分",
                )
                rows.append(dict(order=line[0], paid=int(line[1])))
        except (csv.Error, UnicodeError) as e:
            raise ValueError("CSV 编码或内容错误") from e
    need(type(rows) == list and len(rows) <= 5000, "每批最多 5000 项")
    bills = {}
    for r in rows:
        need(type(r) == dict and set(r) == {"order", "paid"}, "每条须含 order 和 paid")
        k = code(r["order"])
        need(k not in bills, "请求号重复 · " + k)
        bills[k] = positive(r["paid"], lo=0)
    return bills


def run(ctx, d):
    provider = code(d["provider"])
    vendor = imported(d)
    rows = []
    with transaction(ctx) as db:
        schema(db)
        account = {
            r["code"]: r
            for r in db.execute(
                "select * from ops_order where pid=? and provider=?",
                (ctx.pid, provider),
            )
        }
    for key in sorted(set(vendor) | set(account)):
        r = account.get(key)
        b = vendor.get(key)
        a = r["paid"] if r and r["state"] != "预占" else None
        if not r:
            kind = "本地缺单"
        elif r["state"] == "预占":
            kind = "本地未结"
        elif b is None:
            kind = "撤单无费用" if r["state"] == "撤单" else "供应商缺单"
        else:
            kind = "金额不符" if b != a else "一致"
        diff = None if a is None or b is None else b - a
        rows.append(
            {
                "请求号": key,
                "状态": kind,
                "本地分": a,
                "账单分": b,
                "账单减本地分": diff,
            }
        )
    bad = sum(row["状态"] not in ("一致", "撤单无费用") for row in rows)
    dump(ctx, "reconciliation.json", dict(provider=provider, rows=rows, disputed=bad))
    return result(
        f"{len(rows)} 笔 · {bad} 笔待核",
        rows[:200],
        ["仅核对本地账本。差额为空表示缺单或尚未结算，未按 0 处理。"],
        disputed=bad,
        total=len(rows),
    )
