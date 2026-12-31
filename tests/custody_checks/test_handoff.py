"""Exercise real local transactions, with only in-process teaching principals."""

import base64
import json
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from frametrace.bank_review.core import code
from frametrace.custody_checks import MEMBERS, examples, offline, run
from frametrace.custody_checks.engine import (
    Denied,
    Session,
    create,
    execute,
    initialize,
    provision_binding,
)

RAW = b"private course example"
TEAM = ("demo", "local")
WRITER = Session(*TEAM, "writer", 1)
OWNER = Session(*TEAM, "owner", 1)


def fixture(n):
    return examples()[n]


def trial(n):
    return run(n, fixture(n))["events"]


def setup_db(db):
    initialize(db)
    create(db, *TEAM, MEMBERS, RAW)


def step(db, record):
    row = dict(record)
    actor = Session(*TEAM, row.pop("actor"), 1)
    at = row.pop("at")
    return execute(db, actor, row, at)


def test_t022_window():
    d = fixture(22)
    out = run(22, d)
    assert out["events"][5]["length"] == 3
    assert out["events"][5]["chunk_sha"] == code(RAW[:3])
    assert out["events"][-1] == {"state": "denied"}
    assert out["audit"]["denied"] == 1 and RAW.decode() not in str(out)


def test_t022_one_download(tmp_path):
    path = tmp_path / "single.db"
    with closing(sqlite3.connect(path)) as db:
        setup_db(db)
        for e in fixture(160)["events"][:-1]:
            step(db, e)

    def fetch(_):
        with closing(sqlite3.connect(path)) as db:
            try:
                return step(db, fixture(160)["events"][-1])["bytes"]
            except Denied:
                return None

    with ThreadPoolExecutor(max_workers=16) as pool:
        reads = list(pool.map(fetch, range(16)))
    assert reads.count(RAW) == 1 and reads.count(None) == 15
    with closing(sqlite3.connect(path)) as db:
        assert (
            db.execute("select count(*) from custody_audit where allowed=0").fetchone()[
                0
            ]
            == 15
        )


def test_t022_no_reactivation():
    d = fixture(22)
    old = d["events"].pop()
    d["events"].append({**fixture(134)["events"][-1], "at": 8})
    d["events"].extend(
        {**v, "at": i} for i, v in enumerate(fixture(160)["events"][:4], 9)
    )
    d["events"].append({**old, "at": 13})
    r = run(22, d)
    assert (
        r["events"][-2]["phase"] == "released" and r["events"][-1]["state"] == "denied"
    )


def test_t023_receipts():
    r = trial(23)
    assert [v["state"] for v in r[-3:]] == ["notified", "lost", "acknowledged"]
    assert all(not v["recalled"] for v in r[-3:])
    d = fixture(23)
    d["events"][-1]["actor"] = "artist"
    assert run(23, d)["events"][-1]["state"] == "denied"
    d = fixture(23)
    del d["events"][-3:-1]
    assert run(23, d)["events"][-1]["state"] == "denied"


def test_t133_evidence():
    assert trial(133)[-1]["state"] == "denied"
    for update in ({"sha": code(b"bad")}, {"epoch": 2}, {"actor": "writer"}):
        d = fixture(133)
        d["events"][1].update(update)
        assert run(133, d)["events"][1] == {"state": "denied"}


def test_t134_state_machine():
    assert [v["phase"] for v in trial(134)] == [
        "pending",
        "returned",
        "pending",
        "pending",
        "pending",
        "released",
        "withdrawn",
        "preview",
    ]
    d = fixture(134)
    d["events"] = [d["events"][5]]
    assert run(134, d)["events"] == [{"state": "denied"}]


def test_t136_overwrite_race(tmp_path):
    path = tmp_path / "race.db"
    with closing(sqlite3.connect(path)) as db:
        setup_db(db)
        for e in fixture(160)["events"][:-1]:
            step(db, e)

    def attempt(i):
        with closing(sqlite3.connect(path)) as db:
            return step(
                db,
                {
                    **fixture(136)["events"][5],
                    "body": base64.b64encode(f"image-{i}".encode()).decode(),
                },
            )

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(attempt, range(8)))
    assert sum(r.get("revision") == 2 for r in rows) == 1
    assert sum(r.get("state") == "fork" for r in rows) == 7
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("select count(*) from custody_blob").fetchone()[0] == 9
        with pytest.raises(Denied):
            step(db, fixture(160)["events"][-1])


def test_t153_isolated_blobs():
    with closing(sqlite3.connect(":memory:")) as db:
        setup_db(db)
        create(db, "other", "local", {"other": "owner"}, b"unique")
        with pytest.raises(Denied):
            execute(db, replace(WRITER, tenant="other"), {"op": "history"}, 1)
        assert execute(db, WRITER, {"op": "history"}, 1)["sha"] == code(RAW)
        assert db.execute("select count(*) from custody_project").fetchone()[0] == 2
        assert (
            db.execute("select body from custody_blob where tenant='other'").fetchone()[
                0
            ]
            == b"unique"
        )


def test_t154_policy_refresh():
    from frametrace.enterprise8.identity import Authorization, Binding, Policy
    from frametrace.production import fingerprint

    r = Binding(
        tenant="demo",
        pid="local",
        name="writer",
        sub="example",
        role="maker",
        client_id="demo",
        cert="a" * 43,
        until=int(time.time()) + 3600,
    )
    policy = Policy(bindings=[r])
    current = [policy]
    principal = SimpleNamespace(
        provider=SimpleNamespace(issuer="demo", rules=lambda: current[0])
    )
    grant = Authorization(principal, r, r.until, fingerprint(policy.model_dump()))
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db)
        create(db, *TEAM, MEMBERS, RAW, organizational=True)
        provision_binding(db, grant)
        with pytest.raises(Denied):
            execute(db, WRITER, {"op": "history"}, 1)
        org = replace(WRITER, authorization=grant)
        assert execute(db, org, {"op": "history"}, 1)["revision"] == 1
        # Current membership pulled between preflight and commit.
        snapshots = iter([policy, Policy(bindings=[])])
        principal.provider.rules = lambda: next(snapshots)
        e = {**fixture(136)["events"][5]}
        del e["actor"], e["at"]
        with pytest.raises(Denied):
            execute(db, org, e, 2)
        assert db.execute("select count(*) from custody_blob").fetchone()[0] == 1
        assert (
            db.execute("select count(*) from custody_audit where allowed=0").fetchone()[
                0
            ]
            == 2
        )


def test_t155_collaboration():
    final = trial(155)[-1]
    assert final["notes"][0]["frame"] == 22 and final["notes"][0]["sha"] == code(RAW)
    assert (
        final["branches"][0]["actor"] == "guest"
        and final["branches"][0]["head"] == final["sha"]
    )
    d = fixture(155)
    d["events"].insert(2, d["events"][1])
    assert run(155, d)["events"][2] == {"state": "denied"}


def test_t156_return():
    result = trial(156)
    assert result[-1]["duplicate"] and not result[-2]["duplicate"]
    for update in ({"actor": "node2"}, {"body": "aGk="}, {"sha": code(b"modified")}):
        d = fixture(156)
        d["events"][-1].update(update)
        assert run(156, d)["events"][-1] == {"state": "denied"}


def test_t157_review_separation():
    out = run(157, fixture(157))
    assert out["events"][2]["state"] == "denied"
    assert out["events"][-1]["phase"] == "released"
    assert out["manufacturing_authorized"] is False
    d = fixture(157)
    d["events"][3]["actor"] = "engineer"
    assert run(157, d)["events"][-1]["state"] == "denied"


def test_t158_lease_recovery(tmp_path):
    path = tmp_path / "lease.db"
    with closing(sqlite3.connect(path)) as db:
        setup_db(db)
    for i, e in enumerate(fixture(158)["events"]):
        with closing(sqlite3.connect(path)) as db:
            if i == 4:
                with pytest.raises(Denied):
                    step(db, e)
            else:
                result = step(db, e)
    assert result["state"] == "received" and not result["duplicate"]
    with closing(sqlite3.connect(path)) as db:
        assert step(db, e)["duplicate"]
    d = fixture(156)
    d["events"].insert(2, {"actor": "owner", "at": 3, "op": "cancel", "job": "J"})
    assert run(158, d)["events"][-2:] == [{"state": "denied"}] * 2


def test_t159_matrix():
    with closing(sqlite3.connect(":memory:")) as db:
        setup_db(db)
        create(db, "other", "local", {"X": "owner"}, RAW)
        for actor in MEMBERS:
            with pytest.raises(Denied):
                execute(db, Session("other", "local", actor, 1), {"op": "history"}, 1)
        for actor in set(MEMBERS) - {"owner"}:
            with pytest.raises(Denied):
                execute(db, Session(*TEAM, actor, 1), {"op": "release"}, 1)
        assert execute(db, OWNER, {"op": "history"}, 1)["read_only"]
        assert (
            db.execute("select count(*) from custody_audit where allowed=0").fetchone()[
                0
            ]
            == 11
        )


def test_t160_cache():
    key = secrets.token_bytes(32)
    grant = {"revision": 1, "sha": code(RAW), "from": 1, "until": 8}
    blob = offline.seal(key, WRITER, "D", grant, RAW)
    assert RAW not in blob

    def read(session=WRITER, device="D", g=grant, now=4, revoked=False):
        return offline.read(
            key, session, device, g, blob, now, last_seen=3, revoked=revoked
        )

    assert read() == RAW
    for change in (
        {"session": OWNER},
        {"device": "D2"},
        {"now": 8},
        {"now": 2},
        {"g": {**grant, "revision": 2}},
        {"revoked": True},
    ):
        with pytest.raises(ValueError):
            read(**change)
    assert trial(160)[-1]["cache_sha"] == code(RAW)


def test_t182_reconfirm():
    r = trial(182)
    assert r[0]["read_only"] and r[0]["revision"] == 1
    assert r[2] == r[4] == {"state": "denied"}
    assert r[3]["revision"] == 2 and r[-1]["revision"] == 2
    d = fixture(182)
    d["events"].insert(2, {**fixture(136)["events"][5], "at": 3})
    assert run(182, d)["events"][4]["state"] == "denied"


@pytest.mark.parametrize("n", sorted(examples()))
def test_rehearsal(n):
    d = fixture(n)
    r = run(n, d)
    assert r["audit"]["attempts"] == len(d["events"])
    assert json.loads(json.dumps(r)) == r
    assert not r["independent_acceptance"] and not r["manufacturing_authorized"]
    with pytest.raises(ValueError):
        run(n, {**d, "endpoint": "not-accepted"})


def test_t153_attached_objects(tmp_path):
    path = tmp_path / "team.db"
    objects = tmp_path / "objects.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("ATTACH DATABASE ? AS objects", (str(objects),))
        setup_db(db)
        step(db, fixture(136)["events"][5])
        assert (
            db.execute("select count(*) from objects.custody_blob").fetchone()[0] == 2
        )
        assert not db.execute(
            "select name from main.sqlite_master where name='custody_blob'"
        ).fetchone()
    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(ValueError):
            initialize(db)
        db.execute("ATTACH DATABASE ? AS objects", (str(objects),))
        initialize(db)
        assert execute(db, WRITER, {"op": "history"}, 10)["revision"] == 2


def test_t155_adopt_branch():
    d = fixture(155)
    decision = {
        "actor": "guest",
        "op": "adopt",
        "at": 7,
        "branch": 1,
        "revision": 2,
        "sha": code(b"revision 2"),
        "fork_sha": code(b"alternative"),
    }
    d["events"].extend([{**decision, "actor": "writer"}, decision, decision])
    rows = run(155, d)["events"]
    assert rows[-3] == rows[-1] == {"state": "denied"}
    assert rows[-2]["revision"] == 3 and rows[-2]["sha"] == decision["fork_sha"]


def test_t157_withdraw_on_disable():
    d = fixture(160)
    d["events"].insert(
        5, {"op": "disable", "recipient": "artist", "at": 6, "actor": "owner"}
    )
    r = run(157, d)
    assert r["events"][-2]["phase"] == "withdrawn"
    assert r["events"][-1] == {"state": "denied"}
