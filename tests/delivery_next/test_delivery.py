"""Rehearse package, revocation and missing evidence. No acceptance simulated."""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import zipfile
from contextlib import closing
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.delivery_next import examples, gate, lineage, pack, run
from frametrace.handoff_io import inspect_zip, sha
from frametrace.pipeline_registry.guard import digest
from frametrace.runtime_next import examples as runtime_examples


def case(n):
    return examples()[n]


def read(result):
    raw = base64.b64decode(result["artifacts"][0]["base64"], validate=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return raw, {k: z.read(k) for k in z.namelist()}


@pytest.mark.parametrize("contract", ["watch", "edit", "rebuild", "cost"])
def test_97_increment(contract):
    d = case(97)
    d["contract"] = contract
    if contract == "watch":
        d["role"] = "viewer"
    elif contract == "cost":
        d["role"] = "auditor"
        d["permissions"]["ledger"] = d["permissions"]["movie"] | {"asset": "ledger"}
        d["billing"] = runtime_examples()[78] | {"project": d["project"]}
    out = run(97, d)
    raw, files = read(out)
    assert sha(raw) == out["archive"]
    assert set(files) == {"delivery.json", "sha256.json"} | {
        pack.FILES[k] for k in pack.PROFILES[contract]
    }
    assert json.loads(files["sha256.json"]) == {
        f: sha(v) for f, v in files.items() if f != "sha256.json"
    }
    if contract == "cost":
        assert json.loads(files["cost.json"])["difference"] == 0
        assert not any(k.startswith("project") for k in files)
    else:
        with Image.open(io.BytesIO(files["preview.gif"])) as img:
            assert img.n_frames == 12
            for i in range(img.n_frames):
                img.seek(i)
                img.load()
        assert len(json.loads(files["lines.json"])) == 4
    if contract in ("edit", "rebuild"):
        project, assets, _ = inspect_zip(raw)
        assert not assets and len(project.shots) == 4
        with zipfile.ZipFile(io.BytesIO(files["shots.zip"])) as z:
            assert len(z.namelist()) == 4
            assert all(
                json.loads(z.read(s.id + ".json")) == s.model_dump()
                for s in project.shots
            )


def test_97_negative():
    d = case(97)
    for field in ("movie", "recipe", "workspace", "story", "project", "script"):
        for change in ({"revoked": True}, {"licensed": False}, {"until": d["now"]}):
            sample = deepcopy(d)
            sample["permissions"][field].update(change)
            blocked = run(97, sample)
            assert blocked["state"] == "blocked" and not blocked["artifacts"]
    for change in (
        {"project": "wrong"},
        {"role": "viewer"},
        {"revision": 3},
        {"role": "auditor"},
        {"rate": 2},
    ):
        assert not run(97, d | change)["artifacts"]
    d.pop("workspace")
    assert run(97, d)["state"] == "blocked"


def test_97_rollback(tmp_path):
    d = case(97)
    original = run(97, d)
    raw, _ = read(original)
    stable = tmp_path / "stable.zip"
    stable.write_bytes(raw)
    d["expected"] = original["archive"]
    assert run(97, d | {"now": 201})["issues"]
    assert run(97, d | {"workspace": d["workspace"] | {"audio": 71}})["issues"]
    assert read(run(97, d))[0] == stable.read_bytes()


def test_98_increment(tmp_path):
    d = case(98)
    d["source"]["project"] = "CLIENT_PRIVATE"
    for grant in d["source"]["permissions"].values():
        grant.update(
            subject=digest(["CLIENT_PRIVATE", 2, 1, "graphite"]), reference="SECRET_REF"
        )
    d["destinations"] = [f"course{i}" for i in range(24)]
    src = run(97, d["source"])
    raw, _ = read(src)
    with (tmp_path / "copied.zip").open("xb") as handle:
        handle.write(raw)
    project, layout, proof = pack.reopen(
        (tmp_path / "copied.zip").read_bytes(), src["archive"]
    )
    assert proof["revision"] == 2 and layout["audio"] == 35 and len(project.shots) == 4
    result = run(98, d | {"previous": src["archive"]})
    drafts = base64.b64decode(result["artifacts"][0]["base64"], validate=True)
    assert b"CLIENT_PRIVATE" not in drafts and b"SECRET_REF" not in drafts
    assert len(result["drafts"]) == 24
    assert all(
        not r["ready"]
        and not r["materials"]
        and r["needs_input"]
        and r["layout"] == "compact"
        for r in json.loads(drafts)["drafts"]
    )


def test_98_negative():
    d = case(98)
    src = run(97, d["source"])
    raw, files = read(src)
    with pytest.raises(ValueError):
        pack.reopen(raw + b"-corrupt", src["archive"])
    bad = pack._archive(files | {"unexpected.json": b"{}"})
    with pytest.raises(ValueError):
        pack.reopen(bad, sha(bad))
    with pytest.raises(ValueError):
        run(98, d | {"destinations": ["p", "P"]})
    with pytest.raises(ValueError):
        run(98, d | {"destinations": ["UNIT7"]})
    assert run(98, d | {"previous": digest("other")})["state"] == "blocked"


def test_98_rollback():
    d = case(98)
    previous = run(98, d)
    d["source"]["permissions"]["recipe"]["revoked"] = True
    assert not run(98, d)["artifacts"]
    d["source"]["permissions"]["recipe"]["revoked"] = False
    assert previous == run(98, d)


def history(length=100):
    first = case(99)["versions"][0]
    entries = [
        first
        | {
            "revision": i,
            "archive": digest(["package", i]),
            "bill": digest(["invoice", i]),
        }
        for i in range(1, length + 1)
    ]
    return {"project": "unit7", "versions": entries, "events": []}


def event(d, revision, cause):
    return {
        "project": d["project"],
        "revision": revision,
        "event": "E-" + cause,
        "subject": digest([d["project"], d["versions"][revision - 1]]),
        "proof": digest(["incoming", revision, cause]),
        "cause": cause,
    }


def test_99_increment(tmp_path):
    d = history()
    with closing(sqlite3.connect(tmp_path / "revisions.db")) as db:
        current = lineage.track(db, d)
        assert current["latest"] == 100
    with closing(sqlite3.connect(tmp_path / "revisions.db")) as db:
        single = d | {"versions": [d["versions"][-1]]}
        for i in range(1, 101):
            check = lineage.track(db, single | {"inspect": i})
            assert check["origin"] == d["versions"][i - 1] and not check["issuable"]
            assert bool(check["issues"]) == (i < 100)
    d["events"] = [event(d, 3, "refund")]
    assert not run(99, d)["recheck"]
    assert run(99, d | {"inspect": 3})["recheck"] == ["cost", "package"]
    d["events"].append(event(d, 1, "expired"))
    assert run(99, d)["recheck"] == ["package", "rights"]


def test_99_negative():
    d = history(2)
    stale = event(d, 1, "withdraw")
    assert run(99, d | {"claim": stale["subject"]})["issues"]
    for change in ({"project": "other"}, {"revision": 2}, {"subject": digest("wrong")}):
        with pytest.raises(ValueError):
            run(99, d | {"events": [stale | change]})
    with pytest.raises(ValueError):
        run(
            99,
            d
            | {
                "versions": [
                    d["versions"][0],
                    d["versions"][0] | {"skill": digest("replace")},
                ]
            },
        )
    d["events"] = [stale]
    assert "master" in run(99, d)["recheck"]


def test_99_rollback():
    d = history(3)
    with closing(sqlite3.connect(":memory:")) as db:
        initial = lineage.track(db, d)
        stale = event(d, 1, "withdraw")
        bad = stale | {"proof": digest("replacement")}
        with pytest.raises(ValueError):
            lineage.track(db, history(4) | {"events": [stale, bad]})
        assert lineage.track(db, d) == initial
        repeated = lineage.track(db, d | {"events": [stale, stale]})
        assert len(repeated["events"]) == 1
        assert lineage.track(db, d) == repeated


def receipt(d, g="actions", k=None):
    k = k or gate.requirements()[0][g][0]
    return {
        "group": g,
        "item": k,
        "build": d["build"],
        "proof": digest(["pending", g, k]),
        "status": "reported",
    }


def test_100_increment():
    d = case(100)
    out = run(100, d)
    assert out["state"] == "blocked" and out["verified_total"] == 0
    assert out["total"] == 960
    for group, n in {
        "actions": 60,
        "flows": 10,
        "tools": 232,
        "tickets": 200,
        "gates": 12,
        "metrics": 28,
        "baseline": 100,
        "increment": 100,
        "negative": 100,
        "rollback": 100,
    }.items():
        assert out["coverage"][group]["required"] == n
    d["records"] = [receipt(d)]
    trial = run(100, d)
    assert trial["coverage"]["actions"]["reported"] == 1
    assert trial["coverage"]["actions"]["verified"] == 0
    assert not trial["release"] and not trial["published"]


def test_100_negative():
    d = case(100)
    row = receipt(d)
    for records in (
        [row, row],
        [row | {"status": "pass"}],
        [row, receipt(d, "tools") | {"proof": row["proof"]}],
        [
            receipt(d, "devices", "first") | {"device": "A"},
            receipt(d, "devices", "second") | {"device": "a"},
        ],
    ):
        with pytest.raises(ValueError):
            run(100, d | {"records": records})
    for change in (
        {"build": digest("old")},
        {"status": "withdrawn"},
        {"status": "failed"},
    ):
        result = run(100, d | {"records": [row | change]})
        assert not result["release"] and result["coverage"]["actions"]["failed"] == 1
    assert len(run(100, d | {"catalog": digest("different")})["issues"]) > 1


def test_100_rollback():
    d = case(100)
    frozen = deepcopy(d)
    broken = d | {"incidents": [{"kind": "billing", "proof": digest("refund")}]}
    result = run(100, broken)
    assert result["unresolved"] == 1 and not result["release"]
    clean = run(100, d)
    assert not clean["unresolved"] and not clean["release"]
    assert clean["state"] == "blocked" and d == frozen


@pytest.mark.parametrize("n", [97, 98, 99, 100])
def test_delivery_boundaries(n):
    d = case(n)
    snapshot = deepcopy(d)
    result = run(n, d)
    assert not result["independent_acceptance"] and not result["dispatched"]
    assert d == snapshot
    with pytest.raises(ValueError):
        run(n, d | {"cmd": "unsupported"})
