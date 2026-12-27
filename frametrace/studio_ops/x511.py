"""Read-only service receipt inspection for the local workspace operator."""

import json
import re
import sqlite3
import unicodedata

from ..enterprise8 import collab as c
from ..production import dump, fingerprint, need, result, spec, text
from .v500 import code, transaction

SPEC = spec(
    "企业节点 · 回片验真",
    "按团队查看双向 TLS 节点，复算每单源修订及回片摘要。非回环连接也需要另行核实物理设备。",
    text("tenant", "组织团队代号", "Studio"),
    text("batch", "分镜批次代号 · 留空显示全部", ""),
)


def _snapshot(ctx, d, *, validate=False):
    key = (code(d["tenant"]), ctx.pid, ctx.v)
    batch = code(d["batch"]) if d.get("batch", "").strip() else ""
    with transaction(ctx) as db:
        c.install(db)
        p = c.check_project(db, key)
        source = fingerprint(p.model_dump())
        jobs = db.execute(
            """select j.job,j.state,j.sha,j.kind,j.source,j.size,s.sid,s.frames,s.batch,
            r.version,r.source as origin,r.sha as receipt,r.certificate,r.loopback,r.stamp
            from team86_jobs j left join fleet86_segments s using (tenant,pid,v,job)
            left join fleet86_receipts r using (tenant,pid,v,job)
            where j.tenant=? and j.pid=? and j.v=? and j.actor_key like 'oauth:%' and (?='' or s.batch=?)
            order by j.rowid desc limit 201""",
            (*key, batch, batch),
        ).fetchall()
        evidence = []
        nodes = set()
        hashes = set()
        warnings = [
            "节点证书数量无法证明物理机数量。此处只核对服务端台账和文件，仍需企业联测及独立验收。"
        ]
        if len(jobs) > 200:
            warnings.append("仅列最近 200 单。可按分镜批次过滤。")
        for job in jobs[:200]:
            data = dict(job)
            valid = False
            need(data["source"] == source, "工程已更换，请核对修订")
            if data["certificate"]:
                nodes.add(data["certificate"])
                obj = db.execute(
                    "select body from team86_objects where tenant=? and pid=? and v=? and sha=?",
                    (*key, data["sha"]),
                ).fetchone()
                valid = bool(
                    obj
                    and data["origin"] == source
                    and data["sha"] == data["receipt"] == c.sha(obj[0])
                    and len(obj[0]) == data["size"]
                )
                if not valid:
                    warnings.append(f"工单 {data['job']} 回片与台账不符，暂停使用")
                hashes.add(data["sha"])
            data["verified"] = valid
            evidence.append(data)
        c.guard_sources(db, p, hashes)
        document = {
            "items": evidence,
            "source": source,
            "tenant": key[0],
            "project": ctx.pid,
            "revision": ctx.v,
            "batch": batch,
            "truncated": len(jobs) > 200,
            "physical_machines_verified": False,
            "production": False,
        }
        if validate:
            _links(db, key, p, document)
    return document, nodes, hashes, warnings


def run(ctx, d):
    document, nodes, hashes, warnings = _snapshot(ctx, d)
    evidence = document["items"]
    checked = sum(item["verified"] for item in evidence)
    dump(ctx, "node-receipts.json", document)
    return result(
        f"回片一致 {checked} / {len(evidence)} · 节点证书 {len(nodes)} · 物理设备待核",
        [
            {
                "工单": r["job"],
                "状态": r["state"],
                "分镜": r["sid"] or "整单",
                "帧数": r["frames"] or "—",
                "节点": (r["certificate"] or "—")[:10],
                "链路": {1: "回环", 0: "非回环"}.get(r["loopback"], "—"),
                "摘要": "一致"
                if r["verified"]
                else "不符"
                if r["certificate"]
                else "待回片",
            }
            for r in evidence
        ],
        warnings,
        verified=checked,
        credentials=len(nodes),
        physical_machines_verified=False,
        source_hashes=sorted(hashes),
    )


def _links(db, key, project, doc):
    """Verify authoritative rows, including the commit's transport flags and actor."""
    items = doc["items"]
    need(not doc["truncated"] and 2 <= len(items) <= 200, "节点回片缺失或台账截断")
    need(len({r["job"] for r in items}) == len(items), "回片工单重复")
    need(
        db.execute(
            "select 1 from fleet86_scopes where tenant=? and pid=?", key[:2]
        ).fetchone(),
        "未绑定组织团队",
    )
    if doc["batch"]:
        expected = dict(c.split.plan(project))
        need(
            len(items) == len(expected)
            and {r["sid"]: r["frames"] for r in items} == expected,
            "分镜不完整或帧计划变化",
        )
    commits = {}
    prior = ""
    for record in db.execute(
        """select pid,tenant,rev,actor,action,payload,prev,at,digest
            from ft8_log where tenant=? and pid=? order by seq""",
        key[:2],
    ):
        need(
            record["prev"] == prior
            and fingerprint(tuple(record[:8])) == record["digest"],
            "审计事件不连续或摘要不符",
        )
        prior = record["digest"]
        if record["rev"] == key[2] and record["action"] == "collab.commit":
            body = json.loads(record["payload"])
            name = body["job"]
            need(name not in commits, "重复回片事件")
            commits[name] = (record["actor"], body)
    for row in items:
        need(
            row["verified"]
            and row["state"] in ("review", "signed")
            and row["loopback"] == 0
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", row["certificate"]),
            "仅可验证非回环、已收妥且未退回的节点回片",
        )
        job = c.job(db, key, row["job"])
        c.valid_actor(db, key, job)
        if job["state"] == "signed":
            need(
                set(c.approvals(db, key, job)) >= {"engineering", "appearance"},
                "复审失效",
            )
        record = db.execute(
            """select holder from fleet86_receipts where tenant=? and pid=? and v=? and job=? and version=?""",
            (*key, row["job"], row["version"]),
        ).fetchone()
        need(
            record
            and record[0].startswith("oauth:")
            and job["version"] > row["version"],
            "节点租约或版本不符",
        )
        worker = c.member(db, key, record[0])
        expected_event = {
            "job": row["job"],
            "source": doc["source"],
            "sha": row["sha"],
            "submitter": job["actor"],
            "certificate": row["certificate"],
            "loopback": False,
            "version": row["version"],
        }
        need(
            worker["role"] == "worker"
            and row["job"] in commits
            and commits[row["job"]][0] == worker["name"]
            and fingerprint(commits[row["job"]][1]) == fingerprint(expected_event),
            "回片与节点身份或服务端提交审计不符",
        )


def _verify(ctx, tenant, batch, nodes, original=None):
    try:
        need(
            code(tenant) == tenant and (batch == "" or code(batch) == batch),
            "组织或批次代号无效",
        )
        need(
            type(nodes) is dict and 2 <= len(nodes) <= 200, "至少提供两个节点的设备登记"
        )
        devices = set()
        for asset in nodes.values():
            need(code(asset) == asset, "设备代号无效")
            devices.add(unicodedata.normalize("NFKC", asset).casefold())
        need(len(devices) >= 2, "至少两台不同物理设备")
        current, certificates, _, _ = _snapshot(
            ctx, {"tenant": tenant, "batch": batch}, validate=True
        )
        need(certificates == set(nodes), "设备登记与节点证书不符")
        digest = fingerprint(current)
        need(
            original is None or fingerprint(original) == digest,
            "签收清单与服务端台账不符",
        )
        return {
            "tenant": tenant,
            "jobs": {
                "batch": batch,
                "count": len(current["items"]),
                "digest": fingerprint([digest, nodes]),
            },
            "nodes": dict(nodes),
        }
    except (
        KeyError,
        TypeError,
        AttributeError,
        sqlite3.Error,
        OSError,
        IndexError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("缺少节点原始记录、授权或设备代号") from exc


def validate_delivery(ctx, doc, second):
    """Return compact repeatable checks. Independent asset ownership needs a human signer."""
    need(type(doc) is dict and type(second) is dict, "需提交节点清单和设备登记表")
    return _verify(ctx, doc.get("tenant"), doc.get("batch"), second.get("nodes"), doc)


def recheck(ctx, details):
    need(
        type(details) is dict and type(details.get("jobs")) is dict,
        "需提供签核时的节点复核摘要",
    )
    fresh = _verify(
        ctx, details.get("tenant"), details["jobs"].get("batch"), details.get("nodes")
    )
    need(fingerprint(details) == fingerprint(fresh), "节点台账、修订或回片发生变化")
    return fresh
