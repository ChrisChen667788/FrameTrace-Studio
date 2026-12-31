"""Offline seat allocation and consensus. No provider or independent human."""

import base64
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from frametrace import art_review as art
from frametrace.app import create_app
from frametrace.art_review.panel import evidence
from frametrace.art_review.scene import SLOTS, WEIGHTS, token
from frametrace.projects import extract
from frametrace.store import Store

from .test_bridge import approval, gateways  # noqa: F401
from .test_scene import grades, scene, submissions


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("panels")
    store = Store(tmp_path, build_samples=False)
    try:
        with TestClient(
            create_app(tmp_path), headers={"x-frametrace": "local"}
        ) as http:
            yield store, http
    finally:
        store.close()


@pytest.fixture
def desk(host):
    store, http = host
    pid = store.create(extract("质检", ["场景一。\n场景二。"]))
    path = store.root / pid / "art-review" / "1"
    prefix = f"/api/director/{pid}/1/"
    result = (
        http.post(
            prefix + "analyze",
            json={**scene(), "task": "private-id", "images": submissions()},
        )
        .raise_for_status()
        .json()
    )
    try:
        yield SimpleNamespace(
            pid=pid,
            store=store,
            request=http,
            prefix=prefix,
            folder=path,
            db=path / "art-review.sqlite",
            result=result,
            batch=result["batch"],
        )
    finally:
        with store.tx() as db:
            db.execute("delete from rights_log where pid=?", (pid,))


def post(d, action, code=200, **fields):
    body = {"batch": d.batch, **fields}
    res = d.request.post(d.prefix + action, json=body)
    assert res.status_code == code, res.text[:160]
    return res.json()


def start(d, code=200, **fields):
    params = {"judges": 2, "cap_fen": 0, "approved": True, **fields}
    return post(d, "panel/start", code, **params)


def sheet(d, number):
    html = post(d, "panel/export", seat=number)["html"]
    assert d.batch not in html and "private-id" not in html
    assert not any(name in html.lower() for name in submissions())
    head = json.loads(re.search(r"const head=(.+);", html)[1])
    material = json.loads(base64.b64decode(re.search('const encoded="(.+)";', html)[1]))
    assert token(material) == head["sheet"]
    assert (
        set(material) == {"images", "brief"}
        and not {"task", "referenceSha256"} & material["brief"].keys()
    )
    assert all(
        b"Owner" not in base64.b64decode(x.split(",")[1]) for x in material["images"]
    )
    slots = {c["preview"]: c["id"] for c in d.result["cards"]}
    return head, [slots[x] for x in material["images"]]


def vote(form, values):
    head, order = form
    ratings = {key: values[orig] for key, orig in zip(SLOTS, order, strict=True)}
    raw = [[ratings[s][k] for k in WEIGHTS] for s in SLOTS]
    check = token([head["schema"], head["seat"], head["ticket"], head["sheet"], raw])
    return {**head, "ratings": ratings, "check": check}


def reveal(d, a, b):
    start(d)
    sheets = [sheet(d, i) for i in [1, 2]]
    assert sheets[0][1] != sheets[1][1]
    for form, r in zip(sheets, (a, b), strict=True):
        res = post(d, "panel/vote", ballot=vote(form, r))
        assert "decision" not in res and "votes" not in res
    return post(d, "panel/finish")["decision"]


@pytest.mark.parametrize(
    "ratings,status",
    [
        (grades(), "winner"),
        (grades(92, 90, 80), "disagreement"),
        (grades(80, 92, 92), "tie"),
        (grades(79, 75, 71), "below_threshold"),
    ],
)
def test_consensus_and_evidence(desk, ratings, status):
    d = desk
    a = grades() if status == "disagreement" else ratings
    dec = reveal(d, a, ratings)
    assert dec["status"] == status
    assert len(dec["votes"]) == 2
    last = d.request.get(d.prefix + "latest").json()
    assert (
        last["last"]["decision"] == dec and last["last"]["panel"]["state"] == "revealed"
    )
    assert bool(last["lastWinner"]) == (status == "winner")
    selected = d.request.get(d.prefix + "selected/" + d.batch)
    assert selected.status_code == (200 if status == "winner" else 422)
    proof = evidence(d.store, d.pid, 1, d.batch)
    assert not proof["independent_acceptance"] and proof["unanimous"] == (
        status == "winner"
    )
    assert (
        proof["manual"]
        and proof["rights_checked"]
        and proof["judges"] == 2
        and proof["cap_fen"] == 0
    )
    assert proof["winner"] == ("C" if status == "winner" else None)
    with d.store.tx() as db:
        assert evidence(d.store, d.pid, 1, d.batch, workspace=db) == proof
    post(d, "panel/export", 422, seat=2)
    post(d, "panel/finish", 422)
    post(d, "panel/vote", 422, ballot={})
    post(d, "select", 422, ratings=grades())


def test_unanimous_requires_conservative_score_too(desk):
    a, b = grades(80, 85, 100), grades(80, 85, 100)
    a["C"]["light"] = 30
    b["C"]["composition"] = 10
    result = reveal(desk, a, b)
    assert all(x["winner"] == "C" for x in result["votes"])
    assert result["winner"] is None and result["status"] == "disagreement"


def test_opening_conditions_and_replay(desk):
    d = desk
    for patch in (
        {"judges": 1},
        {"judges": 6},
        {"approved": 1},
        {"cap_fen": False},
        {"cap_fen": -1},
        {"seat": 2},
    ):
        start(d, 422, **patch)
    post(d, "panel/export", 422, seat=1)
    public = start(d)
    assert public["panel"]["state"] == "collecting"
    start(d, 422)
    post(d, "select", 422, ratings=grades())
    post(d, "panel/finish", 422)
    post(d, "panel/export", 422, seat=True)
    post(d, "panel/export", 422, seat=3)
    f = sheet(d, 1)
    assert f == sheet(d, 1)
    b = vote(f, grades())
    with pytest.raises(ValueError, match="尚未揭晓"):
        evidence(d.store, d.pid, 1, d.batch)
    for patch in [
        {"ticket": "a" * 48},
        {"sheet": "b" * 64},
        {"seat": 2},
        {"check": "c" * 64},
        {"ratings": grades(2, 3, 4)},
        {"extra": 0},
    ]:
        post(d, "panel/vote", 422, ballot={**b, **patch})
    result = post(d, "panel/vote", ballot=b)
    assert result["panel"]["received"] == [1] and "ratings" not in str(result)
    post(d, "panel/vote", 422, ballot=b)
    post(d, "panel/finish", 422)
    post(d, "panel/export", 422, seat=1)
    res = post(d, "panel/vote", ballot=vote(sheet(d, 2), grades()))
    assert res["panel"]["state"] == "ready" and "decision" not in res
    assert post(d, "panel/finish")["decision"]["winner"] == "C"


def test_concurrent_same_seat(desk):
    d = desk
    start(d)
    form = sheet(d, 1)

    def submit(r):
        return d.request.post(
            d.prefix + "panel/vote", json={"batch": d.batch, "ballot": vote(form, r)}
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, [grades(), grades(95, 92, 80)])) == [200, 422]
    assert d.request.get(d.prefix + "latest").json()["last"]["panel"]["received"] == [1]


def test_veto_and_deanonymizing_text_fail_closed(desk):
    d = desk
    for reason in (
        {"prompt": "MiniMax 最好"},
        {"images": {"seedream": submissions()["seedream"]}},
    ):
        result = d.request.post(
            d.prefix + "analyze", json={**scene(), "images": submissions(), **reason}
        ).json()
        start(d, 422, batch=result["batch"])
    post(d, "select", ratings=grades())
    start(d, 422)
    with pytest.raises(ValueError, match="多席位"):
        evidence(d.store, d.pid, 1, d.batch)


def test_cross_batch_and_revocation(desk):
    d = desk
    other = art.analyze(d.folder, {**scene(), "images": submissions()})["batch"]
    start(d)
    start(d, batch=other)
    ticket = vote(sheet(d, 1), grades())
    post(d, "panel/export", batch=other, seat=1)
    post(d, "panel/vote", 422, batch=other, ballot=ticket)
    with d.store.tx() as db:
        db.execute(
            "insert into rights_log(sha,scope,pid) values(?,?,?)",
            (d.result["referenceSha256"], "撤回", d.pid),
        )
    post(d, "panel/vote", 422, ballot=ticket)
    post(d, "panel/export", 422, seat=2)


@pytest.mark.parametrize(
    "change",
    ["original", "panel", "receipt", "rights", "decision", "archive", "bypass"],
)
def test_evidence_rechecks_after_reveal(desk, change):
    d = desk
    reveal(d, grades(), grades())
    if change in ("rights", "archive"):
        with d.store.tx() as db:
            if change == "archive":
                db.execute("insert into desk_archive values(?,1)", (d.pid,))
            else:
                db.execute(
                    "insert into rights_log(sha,scope,pid) values(?,?,?)",
                    (d.result["referenceSha256"], "撤回", d.pid),
                )
    else:
        with sqlite3.connect(d.db) as db:
            db.execute(
                {
                    "original": "update candidates set raw=x'AA'",
                    "bypass": "update reviews set public=json_remove(public,'$.panel')",
                    "panel": "update blind_panels set record='{}'",
                    "receipt": "update candidates set receipt='bad'",
                    "decision": "update reviews set decision='{}'",
                }[change]
            )
    post(d, "panel/resume", 422)
    assert d.request.get(d.prefix + "selected/" + d.batch).status_code == 422
    with pytest.raises(ValueError):
        evidence(d.store, d.pid, 1, d.batch)


def test_locked_connector_quote(desk, gateways):  # noqa: F811
    d = desk
    unequal = art.dispatch(d.folder, approval(d.folder, scene()))
    start(d, 422, batch=unequal["batch"], cap_fen=1)
    for config in gateways["config"].values():
        config["maxCents"] = 2
    gateways["file"].write_text(json.dumps(gateways["config"]))
    second = art.dispatch(d.folder, approval(d.folder, {**scene(), "task": "second"}))
    start(d, 422, batch=second["batch"], cap_fen=3)
    result = start(d, batch=second["batch"], cap_fen=2)
    assert result["panel"]["cap_fen"] == 2 and len(gateways["calls"]) == 6


def test_resume_after_a_new_batch(desk):
    d = desk
    post(d, "panel/resume", 422)
    start(d)
    first, second = sheet(d, 1), sheet(d, 2)
    expected = post(d, "panel/vote", ballot=vote(first, grades()))
    other = art.analyze(d.folder, {**scene(), "images": submissions()})
    assert d.request.get(d.prefix + "latest").json()["last"] == other
    assert post(d, "panel/resume") == expected
    post(d, "panel/vote", ballot=vote(second, grades()))
    final = post(d, "panel/finish")
    assert post(d, "panel/resume") == final
    assert d.request.get(d.prefix + "latest").json()["lastWinner"] == final
