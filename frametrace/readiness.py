"""Build-specific evidence review, separate from project roles and test summaries."""

from .production import fingerprint, need, compact
from .receipts import encode, check_digest, strict, validate, registry, sha, subject
from .studio_ops.n097 import digest
from .studio_ops.v500 import transaction

# Roles are project-specific entries in the independent administrator's registry.
GATES = {
    "cad": (
        "复杂图纸",
        "图纸真值集",
        "重建差异报告",
        "多视图、自由曲面、装配图、缺标拒判和实测误差",
        "x215",
    ),
    "lab": (
        "制造精度",
        "计量报告",
        "有效校准与授权",
        "证书、基准、全特性与不确定度由计量机构核准",
        "x214",
    ),
    "edit": (
        "剪辑接管",
        "交接工程清单",
        "成片实测记录",
        "独立编辑换机重开，多轨改稿、回放与出片逐帧复验",
        "x406",
    ),
    "fleet": (
        "分布式渲染",
        "节点回片清单",
        "设备与断网记录",
        "不同物理资产、故障转移、回片完整性和节点撤权",
        "x511",
    ),
    "identity": (
        "企业身份",
        "企业联测记录",
        "身份源审计日志",
        "企业身份源、双租户三角色和撤权测试",
        "x511",
    ),
    "finance": (
        "真实费用",
        "核销结果",
        "原始供应商明细",
        "供应商原始扣款与双签净额相符，退款与失败费用已复核",
        "x506",
    ),
    "mine": (
        "矿业设备",
        "交付物清单",
        "客户验收单",
        "滤扇原图、实物、装配运动和仪表效果均已由客户复验",
        "n098",
    ),
    "power": (
        "电力设备",
        "交付物清单",
        "客户验收单",
        "原画质改稿、有声全课与独立复建",
        "n098",
    ),
    "bank": (
        "信用卡业务",
        "交付物清单",
        "客户验收单",
        "脱敏事件、真实岗位、跨日时点和练习隔离",
        "n098",
    ),
    "pilot": (
        "分层试用",
        "试点判分",
        "独立试用记录",
        "三组各五人，含失败和协助记录",
        "n097",
    ),
    "blind": (
        "火山同题",
        "揭盲报告",
        "原始评审记录清单",
        "同题同预算、双评委、保留失败并复核 28 项指标",
        "n099",
    ),
    "release": (
        "发行审查",
        "全量工单复核",
        "许可和撤回方案",
        "200 项逐项复核，授权、物料、回滚和法律审查",
        "n100",
    ),
}


def schema(db):
    db.execute("""create table if not exists review_log(
        seq integer primary key,pid text,rev int,build text,kind text,issued int,
        payload text,envelope text,unique(pid,rev,build,kind,issued))""")


def binding(ctx, build, kind):
    op = GATES[kind][-1]
    if op not in {"n097", "n098", "n099", "n100"}:
        return ""
    previous = ctx.latest(op)
    info = previous.get("data", {}) if previous else {}
    need(
        info.get("build") == build and info.get("passed") is True,
        "当前构建须先通过 " + op + " 的本机核对",
    )
    if op == "n100":
        return info["basis"]
    return fingerprint(previous)


def preflight(ctx, kind, doc, second, build):
    evidence = {}
    if kind == "cad":
        from .studio_ops.x215 import evaluate
        from .geometry_next.multiview import demo

        actual = evaluate(doc)
        need(
            strict(second) == dict(actual, demo=False)
            and not any(x["sha256"] == sha(demo()) for x in actual["cases"]),
            "真值包不符或含演示图纸",
        )
        m = actual["metrics"]
        need(
            m["eligible"]
            and m["minutes_recorded"] == m["count"]
            and not (m["missed"] or m["false_accepts"]),
            "复杂图样缺工时、漏检或误收",
        )

    if kind == "lab":
        item = strict(doc)
        need(
            item["trace"]["certificate_sha256"] == sha(second)
            and item["sample"] is False
            and item["within"] is True
            and item["report"]
            and all(row["state"] == "within" for row in item["report"].values()),
            "只接受外部量测且全部在限内的 x214 报告",
        )
    elif kind == "fleet":
        jobs = strict(doc)["items"]
        need(
            jobs
            and all(
                j["verified"] is True and j["loopback"] == 0 and j["certificate"]
                for j in jobs
            )
            and len({j["certificate"] for j in jobs}) >= 2,
            "至少两个非回环证书节点，均须有验真的回片",
        )
        from .studio_ops.x511 import validate_delivery

        evidence = validate_delivery(ctx, strict(doc), strict(second))
    elif kind == "finance":
        receipt = strict(doc)
        need(
            receipt.get("posted") is True
            and receipt["source"] == sha(second)
            and any(r["净额"] > 0 for r in receipt["entries"]),
            "缺实扣或原始账单不匹配",
        )
        evidence = {"audit": digest(receipt["audit"])}
        check_finance(ctx, evidence["audit"], sha(doc), sha(second))
    elif kind == "blind":
        from .panel import tally

        r = strict(doc)
        need(r == tally(ctx, build, second), "揭盲报告或评委签名错误")
        need(
            r["type"] == "ft-panel/1"
            and len(r["judges"]) >= 2
            and len(set(r["judges"])) == len(r["judges"])
            and r["records"] == sha(second)
            and {x["id"] for x in r["cases"]} >= {"Mine", "Heat", "Bank"}
            and all(x["valid"] is True and x["median"] >= 0 for x in r["cases"]),
            "缺双评委揭盲报告、同题回片或完整记录",
        )
        votes = strict(second)
        pairs = ctx.latest("n099")["data"]["pairs"]
        for row in votes["host"]["private"].values():
            rec = row["records"]
            need(
                fingerprint(
                    [rec["local"]["input"], rec["local"]["sha"], rec["volcano"]["sha"]]
                )
                in pairs,
                "28 项核对没有覆盖同一题目与原始成片",
            )
        evidence = {"judges": [v["signature"] for v in votes["votes"]]}
    elif kind == "release":
        items = strict(doc)["items"]
        need(
            len(items) == 200
            and {x["id"] for x in items} == {f"T{i:03}" for i in range(1, 201)}
            and all(x["accepted"] is True and digest(x["proof"]) for x in items),
            "全部工单须有独立通过记录及证据指纹",
        )
    elif kind == "pilot":
        need(
            strict(doc)["passed"] is True
            and sha(ctx.file("n097", "pilot.json").read_bytes()) == sha(doc),
            "缺试点通过记录",
        )
    return evidence


def check_finance(ctx, batchid, first, source):
    with ctx.store.tx() as db:
        need(
            db.execute(
                "select 1 from sqlite_master where name='supplier_audit'"
            ).fetchone(),
            "本机无签核记录",
        )
        row = db.execute(
            "select request,review from supplier_audit where pid=? and v=? and batch=?",
            (ctx.pid, ctx.v, batchid),
        ).fetchone()
        need(row, "缺财务签核")
        req, sigs = map(strict, row)
        detail = req["detail"]
        need(
            req == subject(ctx, "settlement", detail)
            and len(sigs) == 2
            and sha(encode([req, sigs])) == batchid
            and detail["source"] == source,
            "原始核账依据不符",
        )
        keys = registry(ctx)
        persons = {
            validate(keys, req, sig, role)
            for sig, role in zip(sigs, ["operator", "finance"])
        }
        need(len(persons) == 2, "经办和财务应独立")
        entries = []
        for x in detail["batch"]:
            events = dict(
                db.execute(
                    "select tx,details from supplier_lines where pid=? and v=? and provider=? and account=? and remote=? and job=? and asset=?",
                    (
                        ctx.pid,
                        ctx.v,
                        x["provider"],
                        x["account"],
                        x["remote"],
                        x["job"],
                        x["asset"],
                    ),
                )
            )
            need(
                events and {k: strict(v) for k, v in events.items()} == x["events"],
                "流水有变更或退款，请按最新账单重核",
            )
            if x["provider"] == "ark":
                paid = db.execute(
                    "select paid from ft8_cost where pid=? and rev=? and bid=?",
                    (ctx.pid, ctx.v, x["job"]),
                ).fetchone()
                need(paid and paid[0] == x["net"], "委托费用不符")
            entries.append(
                dict(
                    渠道=x["provider"],
                    单号=x["job"],
                    流水=len(events),
                    净额=x["net"],
                    单位=x["unit"],
                )
            )
        import json

        original = dict(entries=entries, posted=True, source=source, audit=batchid)
        need(
            sha(json.dumps(original, indent=2, ensure_ascii=False).encode()) == first,
            "核销结果已变更",
        )
        return persons


def verify_inner(ctx, kind, data, person):
    proof = data["proof"]
    others = set()
    if kind == "finance":
        others = check_finance(ctx, proof["audit"], data["first"], data["second"])
    elif kind == "fleet":
        from .studio_ops.x511 import recheck

        recheck(ctx, proof)
    elif kind == "blind":
        keys = registry(ctx)
        others = {check_digest(keys, e["digest"], e, "judge") for e in proof["judges"]}
        need(len(others) == len(proof["judges"]) >= 2, "评委已变化")
    need(person not in others, "签发人不能自行核准")
    return others


def make(ctx, kind, build, decision, doc, second):
    need(kind in GATES and decision in ("通过", "退回"), "未知类别或签收动作")
    build = digest(build)
    need(doc and second and sha(doc) != sha(second), "请提交两份独立原件")
    basis = ""
    evidence = {}
    if decision == "通过":
        evidence = preflight(ctx, kind, doc, second, build)
        basis = binding(ctx, build, kind)
    return subject(
        ctx,
        kind,
        dict(
            build=build,
            decision=decision,
            proof=evidence,
            basis=basis,
            first=sha(doc),
            second=sha(second),
            criterion=GATES[kind][3],
        ),
    )


def record(ctx, payload, envelope):
    kind = payload["kind"]
    build = payload["detail"]["build"]
    person = validate(
        registry(ctx), payload, envelope, "audit" if kind == "finance" else kind
    )
    if payload["detail"]["decision"] == "通过":
        verify_inner(ctx, kind, payload["detail"], person)
    with transaction(ctx) as db:
        schema(db)
        last = db.execute(
            "select issued,envelope from review_log where pid=? and rev=? and build=? and kind=? order by issued desc limit 1",
            (ctx.pid, ctx.v, build, kind),
        ).fetchone()
        if last:
            if strict(last[1]) == envelope:
                return False
            need(
                envelope["issued"] > last[0], "已存在更新或同一秒的决定，不得重放旧签收"
            )
        db.execute(
            "insert into review_log(pid,rev,build,kind,issued,payload,envelope) values(?,?,?,?,?,?,?)",
            (
                ctx.pid,
                ctx.v,
                build,
                kind,
                envelope["issued"],
                compact(payload),
                compact(envelope),
            ),
        )
    return True


def report(ctx, build, basis=None):
    digest(build)
    entries = {}
    if getattr(ctx, "store", None):
        with transaction(ctx) as db:
            schema(db)
            for k, p, e in db.execute(
                "select kind,payload,envelope from review_log where pid=? and rev=? and build=? order by issued",
                (ctx.pid, ctx.v, build),
            ):
                entries[k] = (strict(p), strict(e))
    rows = []
    seen = set()
    for k, (name, a, b, criteria, op) in GATES.items():
        status = "缺回执"
        if k in entries:
            payload, env = entries[k]
            try:
                data = payload["detail"]
                need(
                    data["build"] == build
                    and payload == subject(ctx, k, data)
                    and data["criterion"] == criteria,
                    "签收范围不符",
                )
                person = validate(
                    registry(ctx), payload, env, "audit" if k == "finance" else k
                )
                need(data["decision"] == "通过", "已退回")
                inner = verify_inner(ctx, k, data, person)
                need(not seen.intersection(inner), "评委或财务角色重复")
                seen.update(inner)
                need(person not in seen, "签发人职责重复")
                expected = basis if k == "release" and basis else binding(ctx, build, k)
                need(data["basis"] == expected, "依据已变更")
                status = "已复核"
                seen.add(person)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                status = str(exc) if isinstance(exc, ValueError) else "签发资料不可用"
        rows.append(
            dict(
                项目=name,
                通过=status == "已复核",
                状态=status,
                依据=f"{a} · {b}",
                工具=op,
            )
        )
    return rows
