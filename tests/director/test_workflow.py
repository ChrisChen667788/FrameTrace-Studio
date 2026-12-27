"""Project-level workflow with independent inputs, revision conflicts and revocation."""

import hashlib
import sqlite3
import pytest
from fastapi.testclient import TestClient
from frametrace.app import create_app
from frametrace.director import art_bytes
from frametrace.store import Store
from tests.art_review.test_scene import scene, submissions, grades


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    monkeypatch.delenv("FT_ART_CONFIG", raising=False)
    monkeypatch.delenv("FT_ADVISOR_EMBED", raising=False)
    monkeypatch.setattr(Store, "submit", lambda *args, **kw: None)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as c:
        film = c.post(
            "/api/new", data={"kind": "film", "text": "第一镜。\n第二镜。"}
        ).json()
        yield c, "/api/director/" + film["pid"] + "/1", film


@pytest.mark.parametrize("case", ["power", "plant", "bank", "film"])
def test_demos_are_local_and_do_not_leak(desk, case):
    c, prefix, film = desk
    a = c.post(prefix + "/brief", json={"case": case}).json()
    assert a["sample"] and a["state"] == "draft" and not a["sent"]
    assert len(a["units"]) == 2 and a["domains"]
    assert [s["id"] for s in a["steps"]] == [
        {
            "plant": "plant_disc",
            "power": "power_balance",
            "bank": "bank_replay",
            "film": "film_scores",
        }[case]
    ]
    if case == "power":
        assert a["units"][1]["facts"] == ["75 MWh", "25 MWh"]
    mixed = c.post(prefix + "/brief", json={"case": case, "source": "本片"})
    assert 400 <= mixed.status_code < 500
    payload = {
        "task": "制作购电培训课程",
        "source": "热负荷 20 kW。",
        "delivery": "film",
        "audience": "procurement",
        "drafts": {"codex": ["本期热负荷 20 kW。"], "claude": ["热负荷 30 kW。"]},
    }
    b = c.post(prefix + "/brief", json=payload).json()
    assert not b["sample"] and b["source"] == payload["source"]
    assert len(b["units"]) == 1 and b["units"][0]["facts"] == ["20 kW"]
    assert b["comparisons"]["codex"][0]["numberMatch"]
    assert not b["comparisons"]["claude"][0]["numberMatch"]
    payload.update(audience="maintenance")
    assert (
        c.post(prefix + "/brief", json=payload).json()["units"][0]["narration"]
        != b["units"][0]["narration"]
    )


def test_registry_writes_and_plan_obey_policy(desk):
    c, prefix, _ = desk
    settings = c.get(prefix + "/settings").json()
    change = {"revision": settings["revision"], "constraints": ["no_network"]}
    assert c.post(prefix + "/preview", json=change).status_code == 200
    assert c.get(prefix + "/settings").json() == settings
    assert c.put(prefix + "/settings", json=change).is_success
    assert c.put(prefix + "/settings", json=change).status_code == 409
    plan = c.post(prefix + "/plan", json=scene()).json()
    assert not plan["ready"] and not plan["permission"]["allowed"]
    assert c.post(prefix + "/dispatch", json=scene()).status_code >= 400
    assert c.get(prefix + "/latest").json() == {"last": None, "lastWinner": None}


def test_winner_written_once_and_revocation_survives_reopen(desk, tmp_path):
    c, prefix, film = desk
    review = c.post(
        prefix + "/analyze", json={**scene(), "images": submissions()}
    ).json()
    batch = review["batch"]
    assert c.get(prefix + "/selected/" + batch).status_code >= 400
    assert (
        c.post(prefix + "/select", json={"batch": batch, "ratings": grades()}).json()[
            "winner"
        ]
        == "C"
    )
    img = c.get(prefix + "/selected/" + batch)
    assert img.status_code == 200
    sha = hashlib.sha256(img.content).hexdigest()
    payload = {"batch": batch, "shot": "S02"}
    result = c.post(prefix + "/apply", json=payload).json()
    assert result["v"] == 2
    assert result["data"]["shots"][0] == film["data"]["shots"][0]
    assert result["data"]["shots"][1]["asset"] == sha + ".png"
    assert c.post(prefix + "/apply", json=payload).status_code == 409
    assert c.get(prefix[:-1] + "2/latest").json()["last"] is None
    ref = "/api/p/" + film["pid"] + "/ref/" + sha + ".png"
    assert c.get(ref).content == img.content
    h = hashlib.sha256(art_bytes(scene()["reference"])).hexdigest()
    with sqlite3.connect(tmp_path / "workspace.sqlite") as db:
        db.execute(
            "insert into rights_log (sha,scope,pid) values(?,?,?)",
            (h, "撤回", film["pid"]),
        )
    assert c.get(ref).status_code == 403
    with TestClient(create_app(tmp_path)) as new:
        assert new.get(ref).status_code == 403


def test_refuse_missing_provider_and_unavailable_shot(desk):
    c, prefix, _ = desk
    inputs = submissions()
    del inputs["seedream"]
    result = c.post(prefix + "/analyze", json=dict(scene(), images=inputs))
    assert result.status_code >= 400 or result.json()["status"] != "review"
    assert c.post(prefix + "/apply", json={"shot": "S99"}).status_code >= 400


def test_sheet_is_local_reproducible_and_omits_raw_material(desk, monkeypatch):
    c, prefix, _ = desk
    monkeypatch.setenv("FT_ART_CONFIG", "/no-such-file")
    body = scene()
    result = c.post(prefix + "/sheet", json=body).json()
    assert not result["sent"]
    assert c.post(prefix + "/sheet", json=body).json() == result
    assert (
        hashlib.sha256(result["prompt"].encode()).hexdigest() == result["promptSha256"]
    )
    assert result["text"].count(result["prompt"]) == 1
    for name in ("Codex Image", "Seedream", "MiniMax"):
        assert result["text"].count(name) == 1
    assert body["reference"] not in result["text"] and "data:image/" not in str(result)
    assert "0,0,8,8" in result["prompt"]
    other = c.post(prefix + "/sheet", json=dict(body, camera="偏转15°")).json()
    assert (
        other["contract"] != result["contract"]
        and other["promptSha256"] != result["promptSha256"]
    )
    assert c.get(prefix + "/latest").json() == {"last": None, "lastWinner": None}
    assert c.post(prefix + "/sheet", json=dict(body, reference=None)).status_code == 422
