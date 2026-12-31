import json
import sqlite3
from contextlib import closing
from hashlib import sha256

import pytest

from frametrace.review_lab import slots


@pytest.mark.parametrize("n", range(19, 101))
def test_specialist(client, pid, n):
    sample = client.get(f"/api/review/example/{n}").raise_for_status().content
    response = (
        client.post(
            f"/api/review/{pid}/1/{n}",
            content=sample,
            headers={"content-type": "application/json"},
        )
        .raise_for_status()
        .json()
    )
    assert response["input_sha256"] == sha256(sample).hexdigest()
    assert (
        response["number"] == n
        and not response["independent_acceptance"]
        and not response["submission"]
    )
    assert response["result"]["state"] and client.get("/api/p/" + pid).json()["v"] == 1


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b'{"v":0,"v":1}',
        b'{"k":NaN}',
        b'{"k":1e400}',
        b"[]",
        b'{"x":"\\ud800"}',
        b"{",
        b'{"s":' + b"[" * 50 + b"]" * 50 + b"}",
    ],
)
def test_wrong(client, pid, raw):
    assert (
        client.post(
            f"/api/review/{pid}/1/28",
            content=raw,
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )


def test_revoked_in_flight(client, pid, monkeypatch):
    from frametrace import asset_review

    example = asset_review.examples()[29]
    example["library"][0]["verified_sha256"] = example["library"][0]["asset_sha256"] = (
        "71" * 32
    )
    real = asset_review.run

    def race(n, d):
        val = real(n, d)
        with closing(sqlite3.connect(client.workspace / "workspace.sqlite")) as db, db:
            db.execute(
                "insert into rights_log(sha,scope) values(?,'撤回')", ("71" * 32,)
            )
        return val

    monkeypatch.setattr(asset_review, "run", race)
    url = f"/api/review/{pid}/1/29"
    assert "撤回" in client.post(url, json=example).json()["detail"]
    assert "撤回" in client.post(url, json=example).json()["detail"]


def test_local_boundary(client, pid):
    url = f"/api/review/{pid}/1/29"
    assert (
        client.post(url, json={}, headers={"x-frametrace": "remote"}).status_code == 403
    )
    assert client.post(url.replace("/1/", "/2/"), json={}).status_code == 409
    assert client.get("/api/review/example/101").status_code == 422
    with slots, slots:
        assert client.post(url, json={}).status_code == 429
    assert client.post(url, content=json.dumps({})).status_code == 422


@pytest.mark.parametrize(
    "n",
    [
        14,
        31,
        35,
        57,
        58,
        59,
        60,
        61,
        62,
        66,
        70,
        72,
        82,
        93,
        99,
        22,
        23,
        133,
        134,
        136,
        153,
        154,
        155,
        156,
        157,
        158,
        159,
        160,
        182,
        121,
        113,
        115,
        116,
        117,
        118,
        119,
        120,
        129,
        135,
        174,
    ],
)
def test_separate_legacy_operations(client, pid, n):
    url = f"/api/review/{pid}/1/{n}?historical=true"
    fixture = (
        client.get(f"/api/review/example/{n}?historical=true").raise_for_status().json()
    )
    response = client.post(url, json=fixture).raise_for_status().json()
    assert response["historical"] and response["number"] == n
    assert not response["independent_acceptance"] and not response["submission"]
    assert response["result"]["state"] and client.get("/api/p/" + pid).json()["v"] == 1
