"""Cumulative supplier statements. No outgoing requests, currency conversions or estimates."""

import csv, io, re, sqlite3
from collections import defaultdict
from ..production import spec, option, upload, need, result, dump, seq, compact
from ..receipts import encode
from ..receipts import registry, subject, validate, sha, strict, identifier
from ..enterprise8 import meter
from .v500 import transaction
from .n097 import digest

SPEC = spec(
    "核销台 · 账单与退款",
    "先试算，交经办与财务在独立终端对同一请求签名。实扣和退款按流水累计。方舟核准后回写原预占，Studio 积分独立记账。",
    option("mode", "本次动作", "仅试算", "双签入账"),
    upload("orders", "订单清单 · JSON", ".json"),
    upload("statement", "标准账单 · UTF-8 CSV", ".csv"),
    upload("source", "供应商原始明细 · 只留摘要", ".csv,.pdf,.json,.xlsx"),
    upload("author", "经办签名", ".json", False),
    upload("review", "财务签名", ".json", False),
)

HEADER = "provider,account,remote,transaction,action,units,unit,reference".split(",")
UNITS = {
    "ark": "CNY-fen",
    "tripo-studio": "credit",
    "tripo-api": "credit",
    "minimax": "CNY-fen",
}


def remote_id(x):
    need(
        isinstance(x, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", x),
        "供应商订单编号不符",
    )
    return x


def key(x):
    return (
        identifier(x["provider"]),
        identifier(x["account"]),
        remote_id(x["remote"]),
    )


def read(orders, statement):
    matches = {}
    for x in seq(strict(orders), 2000):
        k = key(x)
        need(k[0] in UNITS and k not in matches, "订单渠道或远程单号重复")
        matches[k] = (identifier(x["job"]), digest(x["sha256"]))
    need(
        len({(k[0], v[0]) for k, v in matches.items()}) == len(matches), "本地订单重复"
    )
    need(0 < len(statement) <= 4_000_000, "账单超过 4 MB")
    reader = csv.DictReader(
        io.StringIO(statement.decode("utf-8-sig"), newline=""), strict=True
    )
    need(reader.fieldnames == HEADER, "账单表头不匹配，检查核销说明")
    records = defaultdict(dict)
    tx = set()
    try:
        for n, r in enumerate(reader, 1):
            need(
                n <= 10000
                and set(r) == set(HEADER)
                and all(type(x) is str for x in r.values()),
                "账单列数或条数有误",
            )
            k = key(r)
            item = identifier(r["transaction"])
            need(
                k in matches and r["unit"] == UNITS[k[0]],
                "未知订单、账号或计量单位不一致",
            )
            need((*k[:2], item) not in tx, "同一流水不可重复")
            tx.add((*k[:2], item))
            need(
                re.fullmatch(r"0|[1-9][0-9]{0,8}", r["units"]), "只接受整数分或整数积分"
            )
            amount = int(r["units"])
            act = r["action"]
            need(
                act in ("charge", "refund", "waiver")
                and (amount == 0) == (act == "waiver"),
                "不合法的扣费类型或金额",
            )
            ref = r["reference"]
            if act == "refund":
                identifier(ref)
            else:
                need(not ref, "扣费行不应引用其他流水")
            records[k][item] = (act, amount, ref)
    except csv.Error as exc:
        raise ValueError("账单 CSV 格式有误") from exc
    need(set(records) == set(matches), "存在未出账订单，拒绝部分入账")
    batch = []
    for k, events in sorted(records.items()):
        base = [i for i, t in events.items() if t[0] != "refund"]
        need(
            len(base) == 1
            and all(t[2] == base[0] for t in events.values() if t[0] == "refund"),
            "每单须有一笔原始扣费或豁免，退款必须指向原扣费",
        )
        paid = events[base[0]][1] - sum(
            t[1] for t in events.values() if t[0] == "refund"
        )
        need(paid >= 0, "累计退款超过实扣")
        job, asset = matches[k]
        batch.append(
            dict(
                provider=k[0],
                account=k[1],
                remote=k[2],
                job=job,
                asset=asset,
                unit=UNITS[k[0]],
                net=paid,
                events=events,
            )
        )
    return batch


def submit(ctx, db, request, batch, signatures):
    keys = registry(ctx)
    a, b = [
        validate(keys, request, strict(raw), role)
        for role, raw in zip(("operator", "finance"), signatures)
    ]
    need(a != b, "同一人不能兼任经办和复核")
    meter.schema(db)
    db.execute(
        """create table if not exists supplier_lines(provider text,account text,tx text,remote text,pid text,v integer,job text,asset text,details text,batch text,primary key(provider,account,tx))"""
    )
    db.execute(
        """create table if not exists supplier_audit(batch text primary key,pid text,v int,request text,review text,created text default current_timestamp)"""
    )
    batchid = sha(encode([request, [strict(s) for s in signatures]]))
    existing = db.execute(
        "select 1 from supplier_audit where batch=?", (batchid,)
    ).fetchone()
    changed = 0
    for x in batch:
        p, acct, remote = key(x)
        bid = x["job"]
        identity = (remote, ctx.pid, ctx.v, bid, x["asset"])
        previous = {}
        for row in db.execute(
            "select remote,pid,v,job,asset,tx,details,account from supplier_lines where provider=? and ((account=? and remote=?) or (pid=? and job=?))",
            (p, acct, remote, ctx.pid, bid),
        ):
            need(
                tuple(row[:5]) == identity and row[7] == acct,
                "远程单号、本地订单或资产已绑定另一笔记录",
            )
            previous[row[5]] = row[6]
        events = {k: compact(v) for k, v in x["events"].items()}
        need(previous.items() <= events.items(), "历史流水被删除或改写，请导入累计账单")
        if previous == events:
            continue
        need(not existing, "审批号已占用")
        for tx, details in events.items():
            if tx in previous:
                continue
            try:
                db.execute(
                    "insert into supplier_lines values(?,?,?,?,?,?,?,?,?,?)",
                    (p, acct, tx, *identity, details, batchid),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("该账号的账单流水已被其他订单使用") from exc
            changed += 1
        if p != "ark":
            continue
        raw = db.execute(
            """select sid,ack.digest from ack join bridge86 on order_id=bid where pid=? and rev=? and bid=? and ack.state='accepted' and dispatch='accepted' and ack.digest=bridge86.digest""",
            (ctx.pid, ctx.v, bid),
        ).fetchone()
        need(raw and tuple(raw) == (remote, x["asset"]), "方舟会话或原委托摘要不匹配")
        r = meter.status(db, ctx.pid, bid)
        receipt = "FT-" + sha(compact([p, acct, remote]).encode())[:40]
        net = x["net"]
        if not previous:
            need(
                r["state"] == "确认受理" and net <= r["held"],
                "工单不在受理状态或超过预占，请转争议复核",
            )
            for person in (a, b):
                meter.reconcile(
                    db,
                    ctx.pid,
                    ctx.v,
                    dict(
                        order=bid,
                        receipt=receipt,
                        operator=person,
                        amount=net,
                        proof=batchid[:40],
                    ),
                )
        else:
            need(r["receipt"] == receipt and 0 <= net < r["paid"], "原扣费状态不一致")
            db.execute(
                "update ft8_cost set paid=?,state=? where pid=? and bid=?",
                (net, "部分退款" if net else "全额退款", ctx.pid, bid),
            )
            db.execute(
                "update bill86 set amount=?,proof=?,author=?,checked=? where pid=? and bid=?",
                (net, batchid[:40], a, b, ctx.pid, bid),
            )
    if not existing:
        db.execute(
            "insert into supplier_audit(batch,pid,v,request,review) values(?,?,?,?,?)",
            (
                batchid,
                ctx.pid,
                ctx.v,
                compact(request),
                compact([strict(s) for s in signatures]),
            ),
        )
    return changed, batchid


def run(ctx, d):
    batch = read(d["orders"], d["statement"])
    need(d["source"] and len(d["source"]) > 10, "缺供应商原件")
    req = subject(
        ctx,
        "settlement",
        dict(
            orders=sha(d["orders"]),
            statement=sha(d["statement"]),
            source=sha(d["source"]),
            batch=batch,
        ),
    )
    applied = d["mode"] == "双签入账"
    if applied:
        need(d.get("author") and d.get("review"), "须有经办与财务两份签名")
        with transaction(ctx) as db:
            n, batchid = submit(ctx, db, req, batch, [d["author"], d["review"]])
    else:
        dump(ctx, "request.json", req)
    rows = [
        dict(
            渠道=x["provider"],
            单号=x["job"],
            流水=len(x["events"]),
            净额=x["net"],
            单位=x["unit"],
        )
        for x in batch
    ]
    summary = (
        f"双签核对 {len(rows)} 单 · 新增 {n} 条流水"
        if applied
        else f"试算 {len(rows)} 单 · 未入账"
    )
    dump(
        ctx,
        "balances.json",
        dict(
            entries=rows,
            posted=applied,
            source=req["detail"]["source"],
            audit=batchid if applied else None,
        ),
    )
    return result(
        summary,
        rows,
        [
            "须由经办和财务核对原件真伪、账号与转换口径。只回写已绑定方舟委托，其他渠道为独立台账。"
        ],
        posted=applied,
        source=req["detail"]["source"],
        count=len(rows),
    )
