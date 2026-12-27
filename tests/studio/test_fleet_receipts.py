"""Synthetic DB records only, exercising rechecking without asserting any device exists."""

import copy
import json

import pytest

from frametrace.enterprise8 import collab as c
from frametrace.production import fingerprint
from frametrace.studio_ops import x511


@pytest.fixture
def synthetic(dbctx):
    key = ("Studio", dbctx.pid, dbctx.v)
    source = fingerprint(dbctx.project.model_dump())
    roster = {}
    with dbctx.store.tx() as db:
        c.install(db)
        db.execute("insert into fleet86_scopes values(?,?)", key[:2])
        for role, name in [
            ("maker", "maker"),
            ("worker", "nodeA"),
            ("worker", "nodeB"),
        ]:
            db.execute(
                "insert into ft8_member values(?,?,?,?,?,?)",
                (key[1], key[0], name, role, c.now() + 900, "oauth:" + name),
            )
        for suffix in ("A", "B"):
            job = "test" + suffix
            asset = ("fixture-" + suffix).encode()
            digest = c.sha(asset)
            cert = suffix * 43
            worker = "node" + suffix
            roster[cert] = "asset-" + suffix
            db.execute(
                "insert into team86_objects values(?,?,?,?,?)", (*key, digest, asset)
            )
            db.execute(
                "insert into team86_jobs(tenant,pid,v,job,actor,actor_key,source,state,version,sha,size,kind) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *key,
                    job,
                    "maker",
                    "oauth:maker",
                    source,
                    "review",
                    3,
                    digest,
                    len(asset),
                    "cad",
                ),
            )
            db.execute(
                "insert into fleet86_receipts values(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *key,
                    job,
                    2,
                    source,
                    digest,
                    "oauth:" + worker,
                    "test",
                    cert,
                    0,
                    c.now(),
                ),
            )
            c.event(
                db,
                key,
                {"name": worker, "tenant": "Studio"},
                "commit",
                job=job,
                source=source,
                sha=digest,
                submitter="maker",
                certificate=cert,
                loopback=False,
                version=2,
            )
    x511.run(dbctx, {"tenant": key[0]})
    doc = json.loads((dbctx.out / "node-receipts.json").read_bytes())
    return dbctx, doc, {"nodes": roster}


def test_rechecks_and_rejects_missing(synthetic):
    ctx, doc, roster = synthetic
    details = x511.validate_delivery(ctx, doc, roster)
    assert set(details) == {"tenant", "jobs", "nodes"}
    assert x511.recheck(ctx, details) == details
    for bad in (
        None,
        {},
        {"jobs": []},
        {"jobs": {"count": 1}},
        dict(details, nodes={}),
        dict(details, jobs=dict(details["jobs"], count=100)),
    ):
        with pytest.raises(ValueError):
            x511.recheck(ctx, bad)
    same = {"nodes": {"A" * 43: "host", "B" * 43: "HOST"}}
    for rhs in (
        same,
        None,
        {},
        {"nodes": []},
        {"nodes": {"A" * 43: "ok", "B" * 43: " bad"}},
    ):
        with pytest.raises(ValueError):
            x511.validate_delivery(ctx, doc, rhs)
    for lhs in (
        None,
        {},
        dict(doc, items=doc["items"][:1]),
        dict(doc, revision=2),
        dict(doc, project="unrelated"),
        dict(doc, source="b" * 64),
    ):
        with pytest.raises(ValueError):
            x511.validate_delivery(ctx, lhs, roster)
    altered = copy.deepcopy(details)
    altered["nodes"]["A" * 43] = "another"
    with pytest.raises(ValueError):
        x511.recheck(ctx, altered)


@pytest.mark.parametrize(
    "change",
    [
        "update team86_objects set body=x'00'",
        "update team86_jobs set state='returned'",
        "update fleet86_receipts set loopback=1",
        "update fleet86_receipts set holder='oauth:nodeA'",
        "update fleet86_receipts set source='other'",
        "update ft8_member set until=0 where name='nodeB'",
        "delete from ft8_member where name='maker'",
        "delete from ft8_log",
        "update ft8_log set digest='different'",
        "delete from fleet86_scopes",
        "delete from revision",
    ],
)
def test_recheck_blocks_state_change(synthetic, change):
    ctx, doc, roster = synthetic
    details = x511.validate_delivery(ctx, doc, roster)
    with ctx.store.tx() as db:
        db.execute(change)
    with pytest.raises(ValueError):
        x511.recheck(ctx, details)
    with pytest.raises(ValueError):
        x511.validate_delivery(ctx, doc, roster)


def test_release_gate_rechecks_signed_fleet(synthetic, monkeypatch, tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from frametrace import readiness, receipts

    ctx, doc, roster = synthetic
    key = Ed25519PrivateKey.generate()
    directory = tmp_path / "reviewers.json"
    directory.write_bytes(
        receipts.encode(
            {
                "project": ctx.pid,
                "organizations": {"fleet": ["quality"]},
                "keys": [
                    {
                        "id": "fleet-inspector",
                        "person": "reviewer",
                        "org": "quality",
                        "role": "fleet",
                        "enabled": True,
                        "from": c.now() - 5,
                        "until": c.now() + 172800,
                        "public": key.public_key().public_bytes_raw().hex(),
                    }
                ],
            }
        )
    )
    directory.chmod(0o600)
    monkeypatch.setenv("FT_TRUST_FILE", str(directory))
    release = "d" * 64
    payload = readiness.make(
        ctx, "fleet", release, "通过", receipts.encode(doc), receipts.encode(roster)
    )
    envelope = receipts.sign(payload, "fleet-inspector", key, 1)
    assert readiness.record(ctx, payload, envelope)

    def passed():
        return next(
            row["通过"]
            for row in readiness.report(ctx, release)
            if row["项目"] == readiness.GATES["fleet"][0]
        )

    assert passed()
    with ctx.store.tx() as db:
        db.execute("delete from fleet86_receipts where job='testA'")
    assert not passed()
